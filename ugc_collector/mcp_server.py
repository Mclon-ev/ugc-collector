"""ugc-collector MCP stdio 服务（供 Codex / Antigravity / Claude Code 直接调用）。"""
from __future__ import annotations

import json
import random
import time
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from .douyin import BridgeDouyinClient
from .storage import DEFAULT_DB_PATH, ReviewStore
from .taobao import BridgeTaobaoRateClient
from .xhs import BridgeXhsClient


def _is_risk_error(msg: str) -> bool:
    return any(k in msg for k in ("风控", "验证", "滑块", "登录"))


def build_mcp(db_path: Path = DEFAULT_DB_PATH) -> MCPServer:
    mcp = MCPServer("ugc-collector")

    @mcp.tool()
    def ugc_doctor(platform: str = "taobao") -> str:
        """检查本机 Chrome 扩展取数桥与对应平台（taobao / xhs / douyin）的登录状态。"""
        cls = {"taobao": BridgeTaobaoRateClient, "xhs": BridgeXhsClient, "douyin": BridgeDouyinClient}.get(platform)
        if not cls:
            return json.dumps({"ok": False, "error": f"不支持的平台: {platform}"}, ensure_ascii=False)
        client = cls()
        try:
            return json.dumps({"platform": platform, **client.doctor()}, ensure_ascii=False)
        finally:
            client.close()

    @mcp.tool()
    def ugc_fetch_taobao(
        item_ids: list[str] | None = None,
        keyword: str = "",
        items: int = 10,
        pages: int = 3,
        sort: str = "default",
    ) -> str:
        """抓取淘宝/天猫商品评价并去重存入本地 SQLite（支持指定 item_ids，或按 keyword 搜索前 N 个商品；sort 可选 default / sale-desc / price-asc / price-desc）。"""
        if not item_ids and not keyword.strip():
            return json.dumps({"ok": False, "error": "请提供 item_ids 或 keyword"}, ensure_ascii=False)
        store = ReviewStore(db_path)
        client = BridgeTaobaoRateClient()
        results = []
        try:
            if keyword.strip():
                found = client.search_items(keyword.strip(), sort=sort)[:items]
                for idx, item in enumerate(found):
                    iid, title, shop = item["item_id"], item.get("title", ""), item.get("shop_name", "")
                    store.upsert_product("taobao", iid, item_name=title, shop_name=shop)
                    try:
                        reviews, p = client.fetch_item_reviews(iid, max_pages=pages)
                        saved = store.upsert_reviews("taobao", iid, reviews)
                        store.record_run("taobao", iid, p, saved, "ok")
                        results.append({"item_id": iid, "title": title, "shop_name": shop, "pages": p, "saved": saved})
                    except Exception as exc:
                        if _is_risk_error(str(exc)):
                            raise
                        store.record_run("taobao", iid, 0, 0, "error", str(exc))
                        results.append({"item_id": iid, "title": title, "shop_name": shop, "error": str(exc), "saved": 0})
                    if idx + 1 < len(found):
                        time.sleep(5)
                return json.dumps({"platform": "taobao", "keyword": keyword.strip(), "sort": sort, "results": results}, ensure_ascii=False)

            for iid in item_ids or []:
                sid = str(iid).strip()
                if not sid:
                    continue
                if results:
                    time.sleep(5)
                store.upsert_product("taobao", sid)
                reviews, p = client.fetch_item_reviews(sid, max_pages=pages)
                saved = store.upsert_reviews("taobao", sid, reviews)
                store.record_run("taobao", sid, p, saved, "ok")
                results.append({"item_id": sid, "pages": p, "saved": saved})
            return json.dumps({"platform": "taobao", "results": results}, ensure_ascii=False)
        finally:
            client.close()
            store.close()

    @mcp.tool()
    def ugc_fetch_xhs(keyword: str, notes: int = 5, pages: int = 1) -> str:
        """按关键词抓取小红书笔记及评论并去重存入本地 SQLite。"""
        store = ReviewStore(db_path)
        client = BridgeXhsClient()
        results = []
        try:
            found = client.search_notes(keyword, page=1, page_size=max(notes, 10))[:notes]
            for n in found:
                nid, title = n["note_id"], n["title"]
                store.upsert_product("xhs", nid, item_name=title, shop_name=n.get("author", ""))
                try:
                    comments, p = client.fetch_note_comments(nid, xsec_token=n.get("xsec_token", ""), note_title=title, max_pages=pages)
                    saved = store.upsert_reviews("xhs", nid, comments)
                    store.record_run("xhs", nid, p, saved, "ok")
                    results.append({"note_id": nid, "title": title, "liked": n.get("liked_count"), "saved": saved})
                except Exception as exc:
                    if _is_risk_error(str(exc)):
                        raise
                    store.record_run("xhs", nid, 0, 0, "error", str(exc))
                    results.append({"note_id": nid, "title": title, "error": str(exc), "saved": 0})
            return json.dumps({"platform": "xhs", "keyword": keyword, "notes": results}, ensure_ascii=False)
        finally:
            client.close()
            store.close()

    @mcp.tool()
    def ugc_fetch_douyin(keyword: str, videos: int = 5) -> str:
        """按关键词抓取抖音视频及评论并去重存入本地 SQLite。"""
        store = ReviewStore(db_path)
        client = BridgeDouyinClient()
        results = []
        try:
            found = client.search_videos(keyword)[:videos]
            for idx, v in enumerate(found):
                aid, desc = v["aweme_id"], v["desc"]
                store.upsert_product("douyin", aid, item_name=desc[:100], shop_name=v.get("author", ""))
                try:
                    comments = client.fetch_video_comments(aid, video_desc=desc)
                    saved = store.upsert_reviews("douyin", aid, comments)
                    store.record_run("douyin", aid, 1, saved, "ok")
                    results.append({"aweme_id": aid, "desc": desc[:60], "digg": v.get("digg_count"), "saved": saved})
                except Exception as exc:
                    if _is_risk_error(str(exc)):
                        raise
                    store.record_run("douyin", aid, 0, 0, "error", str(exc))
                    results.append({"aweme_id": aid, "desc": desc[:60], "error": str(exc), "saved": 0})
                if idx + 1 < len(found):
                    time.sleep(random.uniform(2.0, 4.0))
            return json.dumps({"platform": "douyin", "keyword": keyword, "videos": results}, ensure_ascii=False)
        finally:
            client.close()
            store.close()

    @mcp.tool()
    def ugc_summary(platform: str = "all", item_id: str = "") -> str:
        """读取已入库评论的统计摘要和样本（用于生成舆情监测或 VOC 分析报告）。"""
        store = ReviewStore(db_path)
        try:
            return json.dumps(store.summarize(item_id=item_id or None, platform=platform), ensure_ascii=False)
        finally:
            store.close()

    @mcp.tool()
    def ugc_export_excel(out_path: str, platform: str = "all", item_id: str = "") -> str:
        """将已入库评论导出为 Excel（含评论明细与来源汇总双页签）。"""
        store = ReviewStore(db_path)
        try:
            count = store.export_excel(Path(out_path), item_id=item_id or None, platform=platform)
            return json.dumps({"exported": count, "platform": platform, "out_path": out_path}, ensure_ascii=False)
        finally:
            store.close()

    return mcp


def run_mcp(db_path: Path = DEFAULT_DB_PATH) -> None:
    build_mcp(db_path=db_path).run()
