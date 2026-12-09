"""淘宝/天猫商品评论采集（基于本机 Chrome 登录态 + MTOP H5 网关）。"""
from __future__ import annotations

import csv
import hashlib
import json
import random
import time
from pathlib import Path
from typing import Any

import browser_cookie3
from curl_cffi import requests
from openpyxl import load_workbook

from .bridge import acquire_bridge, release_bridge
from .mtop import (
    LoginRequiredError,
    RiskTriggeredError,
    build_mtop_url,
    check_risk_text,
    extract_h5_cookies,
    is_session_expired,
    is_token_error,
    token_of,
)

RATE_API = "mtop.taobao.rate.detaillist.get"
RATE_VERSION = "6.0"
TAOBAO_SORT_OPTIONS = ("default", "sale-desc", "price-asc", "price-desc")


def parse_taobao_search_items(resp_json: dict[str, Any]) -> list[dict[str, Any]]:
    data = resp_json.get("data") or {}
    raw_items = data.get("items") or resp_json.get("items") or []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        iid = str(item.get("item_id") or item.get("nid") or "").strip()
        if not iid or not iid.isdigit() or iid in seen:
            continue
        seen.add(iid)
        out.append({
            "item_id": iid,
            "title": str(item.get("title") or "").strip(),
            "shop_name": str(item.get("shop_name") or item.get("nick") or "").strip(),
            "price": str(item.get("price") or "").strip(),
            "sales": str(item.get("sales") or "").strip(),
            "item_url": str(item.get("item_url") or f"https://item.taobao.com/item.htm?id={iid}").strip(),
        })
    return out


def load_taobao_cookies() -> dict[str, str]:
    jar = browser_cookie3.chrome(domain_name=".taobao.com")
    cookies: dict[str, str] = {}
    for c in jar:
        cookies[c.name] = c.value
    try:
        tmall_jar = browser_cookie3.chrome(domain_name=".tmall.com")
        for c in tmall_jar:
            cookies.setdefault(c.name, c.value)
    except Exception:
        pass
    return cookies


def parse_input_items(path: Path) -> list[dict[str, str]]:
    """从 CSV 或 Excel 读取商品清单（至少包含 item_id 列，可选 name/item_name 列）。"""
    path = Path(path)
    items: list[dict[str, str]] = []
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        wb = load_workbook(path, read_only=True, data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return []
        headers = [str(h or "").strip().lower() for h in rows[0]]
        id_idx = headers.index("item_id") if "item_id" in headers else 0
        name_idx = next((i for i, h in enumerate(headers) if h in ("name", "item_name", "商品名称")), None)
        for row in rows[1:]:
            if not row or row[id_idx] is None:
                continue
            iid = str(row[id_idx]).strip()
            if iid:
                items.append({"item_id": iid, "name": str(row[name_idx] or "").strip() if name_idx is not None else ""})
        return items

    with path.open("r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            iid = str(row.get("item_id") or "").strip()
            if iid:
                items.append({"item_id": iid, "name": str(row.get("name") or row.get("item_name") or "").strip()})
    return items


def parse_rate_list(resp_json: dict[str, Any]) -> list[dict[str, Any]]:
    data = resp_json.get("data") or {}
    rate_list = []
    for container in (data, data.get("rateDetail"), resp_json.get("rateDetail"), resp_json):
        if isinstance(container, dict):
            rate_list = container.get("rateList") or container.get("comments") or container.get("feedRateList") or []
            if rate_list:
                break
    out: list[dict[str, Any]] = []
    for r in rate_list:
        if not isinstance(r, dict):
            continue
        append_obj = r.get("appendComment") if isinstance(r.get("appendComment"), dict) else {}
        pics = r.get("feedPicPathList") or r.get("pics") or []
        img_urls = [p if isinstance(p, str) else str(p.get("url") or "") for p in pics if p]
        out.append({
            "review_id": str(r.get("id") or r.get("rateId") or ""),
            "user_nick": r.get("userNick") or r.get("displayUserNick") or "",
            "rate_date": r.get("feedbackDate") or r.get("rateDate") or "",
            "sku_info": r.get("skuValueName") or r.get("auctionSku") or "",
            "content": r.get("feedback") or r.get("rateContent") or r.get("content") or "",
            "append_content": append_obj.get("content") or "",
            "append_days": append_obj.get("intervalDay"),
            "image_urls": [u for u in img_urls if u],
            "reply_content": r.get("reply") or "",
            "raw": r,
        })
    return [x for x in out if x["review_id"]]


def parse_dom_reviews(dom_reviews: list[dict[str, Any]], item_id: str) -> list[dict[str, Any]]:
    reviews = []
    for row in dom_reviews:
        content = (row.get("content") or "").strip()
        if not content:
            continue
        key = json.dumps([str(item_id), " ".join(content.split())], ensure_ascii=False)
        reviews.append({
            "review_id": str(row.get("review_id") or "dom-" + hashlib.sha256(key.encode()).hexdigest()),
            "user_nick": row.get("author") or "",
            "rate_date": row.get("date") or "",
            "sku_info": row.get("sku") or "",
            "content": content,
            "append_content": row.get("append_content") or "",
            "append_days": None,
            "image_urls": row.get("image_urls") or [],
            "reply_content": "",
            "raw": row,
        })
    return reviews


def _check_page_gate(value: Any, page_url: str) -> None:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    if ((isinstance(value, dict) and is_session_expired(value)) or "SESSION_EXPIRED" in text.upper()
            or "请先登录" in text or any(host in text for host in ("login.taobao.com", "login.tmall.com"))):
        raise LoginRequiredError(f"请在 Chrome 中重新登录淘宝：{page_url}")
    check_risk_text(text, page_url=page_url)
    if "访问受限" in text or "punish" in text:
        raise RiskTriggeredError(f"淘宝页面触发风控验证：{page_url}")


class TaobaoRateClient:
    def __init__(self, cookies: dict[str, str] | None = None) -> None:
        self.cookies = cookies if cookies is not None else load_taobao_cookies()
        self.session = requests.Session(impersonate="chrome")
        for k, v in self.cookies.items():
            self.session.cookies.set(k, v, domain=".taobao.com")

    def doctor(self) -> dict[str, Any]:
        has_tk = "_m_h5_tk" in self.cookies
        has_login = any(k in self.cookies for k in ("_tb_token_", "cookie2", "unb", "lgc"))
        return {
            "chrome_cookies_count": len(self.cookies),
            "has_h5_tk": has_tk,
            "has_login_cookie": has_login,
            "ready": has_tk and has_login,
        }

    def fetch_page(self, item_id: str, page_no: int = 1, page_size: int = 20) -> dict[str, Any]:
        payload = {"auctionNumId": str(item_id), "pageNo": page_no, "pageSize": page_size, "rateType": "", "orderType": "sort_weight"}
        for attempt in range(2):
            token = token_of(self.cookies.get("_m_h5_tk"))
            url = build_mtop_url(RATE_API, RATE_VERSION, payload, token)
            resp = self.session.get(
                url,
                headers={"Referer": f"https://item.taobao.com/item.htm?id={item_id}"},
                timeout=20,
            )
            new_tk = extract_h5_cookies(resp.headers)
            if new_tk:
                self.cookies.update(new_tk)
                for k, v in new_tk.items():
                    self.session.cookies.set(k, v, domain=".taobao.com")
            check_risk_text(resp.text)
            data = resp.json()
            if is_session_expired(data):
                raise LoginRequiredError("淘宝登录状态已过期，请在 Chrome 中重新登录。")
            if is_token_error(data) and attempt == 0:
                continue
            return data
        raise RuntimeError("MTOP 令牌刷新后仍请求失败。")

    def fetch_item_reviews(self, item_id: str, max_pages: int = 5, delay_range: tuple[float, float] = (2.0, 4.0)) -> tuple[list[dict[str, Any]], int]:
        all_reviews: list[dict[str, Any]] = []
        pages_fetched = 0
        for page in range(1, max_pages + 1):
            resp_json = self.fetch_page(item_id, page_no=page)
            parsed = parse_rate_list(resp_json)
            pages_fetched += 1
            if not parsed:
                break
            all_reviews.extend(parsed)
            if page < max_pages:
                time.sleep(random.uniform(*delay_range))
        return all_reviews, pages_fetched


class BridgeTaobaoRateClient:
    """通过 Chrome 扩展取数桥在浏览器上下文中抓淘宝评论（无需直接读 Chrome Cookie 数据库）。"""

    def __init__(self, port: int = 47851) -> None:
        self._port = port
        self.bridge = acquire_bridge(port=port)

    def close(self) -> None:
        if self.bridge.last_extension_seen > 0:
            try:
                self.bridge.request("cleanup_tabs", {"platform": "taobao"}, timeout=3.0)
            except Exception:
                pass
        release_bridge(self._port)

    def doctor(self, timeout: float = 35.0) -> dict[str, Any]:
        res = self.bridge.request("taobao_doctor", {}, timeout=timeout)
        if not res.get("ok"):
            raise RuntimeError(res.get("error") or "扩展桥自检失败")
        return res.get("doctor") or {}

    def search_items(self, keyword: str, sort: str = "default", timeout: float = 35.0) -> list[dict[str, Any]]:
        if sort not in TAOBAO_SORT_OPTIONS:
            raise ValueError(f"不支持的排序方式: {sort}（可选：{', '.join(TAOBAO_SORT_OPTIONS)}）")
        res = self.bridge.request("taobao_search", {"keyword": keyword, "sort": sort}, timeout=timeout)
        if not res.get("ok"):
            err = str(res.get("error") or "淘宝关键词搜索失败")
            check_risk_text(err, page_url=str(res.get("page_url") or ""))
            raise RuntimeError(err)
        text = str(res.get("text") or "")
        if text:
            check_risk_text(text, page_url=str(res.get("page_url") or ""))
        data = res.get("json") or (json.loads(text) if text else {})
        return parse_taobao_search_items(data)

    def fetch_page(self, item_id: str, page_no: int = 1, page_size: int = 20, timeout: float = 30.0) -> dict[str, Any]:
        res = self.bridge.request(
            "taobao_rate",
            {"item_id": str(item_id), "page_no": page_no, "page_size": page_size},
            timeout=timeout,
        )
        if not res.get("ok"):
            raise RuntimeError(res.get("error") or "扩展桥取数失败")
        text = str(res.get("text") or "")
        check_risk_text(text, page_url=str(res.get("page_url") or f"https://detail.tmall.com/item.htm?id={item_id}"))
        data = res.get("json") or json.loads(text)
        if is_session_expired(data):
            raise LoginRequiredError("淘宝登录状态已过期，请在 Chrome 中重新登录。")
        return data

    def fetch_item_reviews(self, item_id: str, max_pages: int = 5, delay_range: tuple[float, float] = (2.0, 4.0)) -> tuple[list[dict[str, Any]], int]:
        res = self.bridge.request(
            "taobao_page_reviews",
            {"item_id": str(item_id), "max_pages": max_pages, "delay_ms": int(delay_range[0] * 1000)},
            timeout=max(60.0, max_pages * 22.0),
        )
        page_url = str(res.get("page_url") or f"https://detail.tmall.com/item.htm?id={item_id}")
        for value in (page_url, res.get("error", ""), res.get("text", "")):
            _check_page_gate(value, page_url)
        rows = []
        for raw in res.get("raw_pages") or []:
            _check_page_gate(raw, page_url)
            page = json.loads(raw) if isinstance(raw, str) else raw
            rows.extend(parse_rate_list(page))
        if not res.get("ok"):
            raise RuntimeError(res.get("error") or "淘宝商品详情页采集失败")
        rows.extend(parse_dom_reviews(res.get("dom_reviews") or [], item_id))
        seen_ids, seen_content = set(), set()
        reviews = []
        for row in rows:
            rid = row["review_id"]
            content = " ".join(row["content"].split())
            if rid not in seen_ids and (not content or content not in seen_content):
                reviews.append(row)
            seen_ids.add(rid)
            seen_content.add(content)
        return reviews, res["pages_fetched"]
