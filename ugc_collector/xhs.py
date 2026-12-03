"""小红书 UGC 采集（通过 Chrome 扩展取数桥在已登录小红书页面上下文内执行）。"""
from __future__ import annotations

import json
import random
import time
from typing import Any

from .bridge import acquire_bridge, release_bridge
from .mtop import check_risk_text


def parse_xhs_search_notes(resp_json: dict[str, Any]) -> list[dict[str, Any]]:
    items = ((resp_json.get("data") or {}).get("items")) or []
    notes: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        card = item.get("note_card") or {}
        if not card:
            continue
        interact = card.get("interact_info") or {}
        user = card.get("user") or {}
        notes.append({
            "note_id": str(item.get("id") or ""),
            "xsec_token": str(item.get("xsec_token") or ""),
            "title": card.get("display_title") or "",
            "author": user.get("nickname") or "",
            "liked_count": interact.get("liked_count") or "0",
            "note_type": card.get("type") or "",
        })
    return [n for n in notes if n["note_id"]]


def parse_xhs_comments(resp_json: dict[str, Any], note_title: str = "") -> tuple[list[dict[str, Any]], str, bool]:
    data = resp_json.get("data") or {}
    comments = data.get("comments") or []
    out: list[dict[str, Any]] = []
    for c in comments:
        if not isinstance(c, dict):
            continue
        user = c.get("user_info") or {}
        pics = c.get("pictures") or []
        img_urls = [str(p.get("url_default") or p.get("url") or "") for p in pics if isinstance(p, dict)]
        out.append({
            "review_id": str(c.get("id") or ""),
            "user_nick": user.get("nickname") or "",
            "rate_date": str(c.get("create_time") or ""),
            "sku_info": c.get("ip_location") or note_title,
            "content": c.get("content") or "",
            "append_content": "",
            "append_days": None,
            "image_urls": [u for u in img_urls if u],
            "reply_content": f"点赞:{c.get('like_count', 0)}",
            "raw": c,
        })
    cursor = str(data.get("cursor") or "")
    has_more = bool(data.get("has_more"))
    return [x for x in out if x["review_id"]], cursor, has_more


class BridgeXhsClient:
    def __init__(self, port: int = 47851) -> None:
        self._port = port
        self.bridge = acquire_bridge(port=port)

    def close(self) -> None:
        if self.bridge.last_extension_seen > 0:
            try:
                self.bridge.request("cleanup_tabs", {"platform": "xhs"}, timeout=3.0)
            except Exception:
                pass
        release_bridge(self._port)

    def doctor(self, timeout: float = 35.0) -> dict[str, Any]:
        res = self.bridge.request("xhs_doctor", {}, timeout=timeout)
        if not res.get("ok"):
            raise RuntimeError(res.get("error") or "小红书扩展桥自检失败")
        return res.get("doctor") or {}

    def search_notes(self, keyword: str, page: int = 1, page_size: int = 20, timeout: float = 30.0) -> list[dict[str, Any]]:
        res = self.bridge.request("xhs_search", {"keyword": keyword, "page": page, "page_size": page_size}, timeout=timeout)
        if not res.get("ok"):
            raise RuntimeError(res.get("error") or "小红书搜索失败")
        text = str(res.get("text") or "")
        check_risk_text(text, page_url=str(res.get("page_url") or ""))
        data = res.get("json") or json.loads(text)
        if not data.get("success", True) and data.get("code") not in (0, None):
            raise RuntimeError(f"小红书接口返回异常：{data.get('msg') or data}")
        return parse_xhs_search_notes(data)

    def fetch_note_comments(self, note_id: str, xsec_token: str = "", note_title: str = "", max_pages: int = 2, delay_range: tuple[float, float] = (2.0, 4.0)) -> tuple[list[dict[str, Any]], int]:
        all_comments: list[dict[str, Any]] = []
        cursor = ""
        pages = 0
        for page in range(1, max_pages + 1):
            res = self.bridge.request("xhs_comments", {"note_id": note_id, "cursor": cursor, "xsec_token": xsec_token}, timeout=30.0)
            if not res.get("ok"):
                raise RuntimeError(res.get("error") or "小红书评论抓取失败")
            text = str(res.get("text") or "")
            check_risk_text(text)
            data = res.get("json") or json.loads(text)
            if not data.get("success", True) and data.get("code") not in (0, None):
                raise RuntimeError(f"小红书评论接口返回异常：{data.get('msg') or data}")
            parsed, next_cursor, has_more = parse_xhs_comments(data, note_title=note_title)
            pages += 1
            if not parsed:
                break
            all_comments.extend(parsed)
            if not has_more or not next_cursor or page >= max_pages:
                break
            cursor = next_cursor
            time.sleep(random.uniform(*delay_range))
        return all_comments, pages
