"""抖音 UGC 采集（通过 Chrome 扩展取数桥在已登录抖音网页上下文中捕获真实响应）。"""
from __future__ import annotations

import json
import random
import time
from typing import Any

from .bridge import acquire_bridge, release_bridge
from .mtop import check_risk_text


def parse_dy_search_videos(resp_json: dict[str, Any]) -> list[dict[str, Any]]:
    raw_list = resp_json.get("data") or resp_json.get("aweme_list") or []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in raw_list:
        if not isinstance(entry, dict):
            continue
        info = entry.get("aweme_info") or entry
        if not isinstance(info, dict):
            continue
        aid = str(info.get("aweme_id") or "")
        if not aid or aid in seen:
            continue
        seen.add(aid)
        author = info.get("author") or {}
        stats = info.get("statistics") or {}
        out.append({
            "aweme_id": aid,
            "desc": str(info.get("desc") or "").strip(),
            "author": str(author.get("nickname") or ""),
            "digg_count": stats.get("digg_count", 0),
            "comment_count": stats.get("comment_count", 0),
        })
    return out


def parse_dy_comments(resp_json: dict[str, Any], video_desc: str = "") -> list[dict[str, Any]]:
    comments = resp_json.get("comments") or []
    out: list[dict[str, Any]] = []
    for c in comments:
        if not isinstance(c, dict):
            continue
        cid = str(c.get("cid") or "")
        if not cid:
            continue
        user = c.get("user") or {}
        out.append({
            "review_id": cid,
            "user_nick": str(user.get("nickname") or ""),
            "rate_date": str(c.get("create_time") or ""),
            "sku_info": str(c.get("ip_label") or video_desc[:30]),
            "content": str(c.get("text") or ""),
            "append_content": "",
            "append_days": None,
            "image_urls": [],
            "reply_content": f"点赞:{c.get('digg_count', 0)}",
            "raw": c,
        })
    return out


class BridgeDouyinClient:
    def __init__(self, port: int = 47851) -> None:
        self._port = port
        self.bridge = acquire_bridge(port=port)

    def close(self) -> None:
        if self.bridge.last_extension_seen > 0:
            try:
                self.bridge.request("cleanup_tabs", {"platform": "douyin"}, timeout=3.0)
            except Exception:
                pass
        release_bridge(self._port)

    def doctor(self, timeout: float = 35.0) -> dict[str, Any]:
        res = self.bridge.request("dy_doctor", {}, timeout=timeout)
        if not res.get("ok"):
            raise RuntimeError(res.get("error") or "抖音扩展桥自检失败")
        return res.get("doctor") or {}

    def search_videos(self, keyword: str, timeout: float = 35.0) -> list[dict[str, Any]]:
        res = self.bridge.request("dy_search", {"keyword": keyword}, timeout=timeout)
        if not res.get("ok"):
            raise RuntimeError(res.get("error") or "抖音搜索失败")
        text = str(res.get("text") or "")
        if text:
            check_risk_text(text, page_url=str(res.get("page_url") or ""))
        data = res.get("json") or json.loads(text)
        return parse_dy_search_videos(data)

    def fetch_video_comments(self, aweme_id: str, video_desc: str = "", timeout: float = 35.0) -> list[dict[str, Any]]:
        res = self.bridge.request("dy_comments", {"aweme_id": str(aweme_id)}, timeout=timeout)
        if not res.get("ok"):
            raise RuntimeError(res.get("error") or "抖音评论抓取失败")
        text = str(res.get("text") or "")
        if text:
            check_risk_text(text, page_url=str(res.get("page_url") or ""))
        data = res.get("json") or json.loads(text)
        return parse_dy_comments(data, video_desc=video_desc)
