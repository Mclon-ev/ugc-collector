"""ugc-collector CLI 入口。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .douyin import BridgeDouyinClient
from .storage import DEFAULT_DB_PATH, ReviewStore
from .taobao import TAOBAO_SORT_OPTIONS, BridgeTaobaoRateClient, TaobaoRateClient, parse_input_items
from .xhs import BridgeXhsClient


def _make_client(via: str):
    if via == "bridge":
        return BridgeTaobaoRateClient()
    if via == "direct":
        return TaobaoRateClient()
    try:
        return TaobaoRateClient()
    except Exception:
        return BridgeTaobaoRateClient()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ugc", description="轻量级商品评论与 UGC 采集工具")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="SQLite 数据库路径")
    parser.add_argument("--via", choices=("auto", "bridge", "direct"), default="auto", help="取数通道（默认 auto：读不到本地 Cookie 自动切扩展桥）")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor", help="检查本机 Chrome 淘宝登录状态")

    p_fetch = sub.add_parser("fetch", help="抓取指定商品、清单或关键词搜索的商品评论")
    p_fetch.add_argument("--item-id", help="单个商品 ID")
    p_fetch.add_argument("--name", default="", help="单个商品名称（可选）")
    p_fetch.add_argument("--input", type=Path, help="批量清单文件（CSV 或 Excel，含 item_id 列）")
    p_fetch.add_argument("--keyword", help="按关键词搜索淘宝商品并抓取评论")
    p_fetch.add_argument("--items", type=int, default=10, help="关键词搜索最多抓取几个商品的评论（默认 10）")
    p_fetch.add_argument("--sort", choices=TAOBAO_SORT_OPTIONS, default="default", help="关键词搜索排序方式（默认 default）")
    p_fetch.add_argument("--pages", type=int, default=None, help="每个商品最多抓取页数（指定商品默认 5，关键词搜索默认 3）")

    p_exp = sub.add_parser("export", help="导出已采集评论为 Excel")
    p_exp.add_argument("--item-id", help="只导出指定商品/内容 ID（不填则全部导出）")
    p_exp.add_argument("--platform", default="all", help="平台（all / taobao / xhs / douyin，默认 all）")
    p_exp.add_argument("--out", type=Path, required=True, help="输出 Excel 路径")

    p_sum = sub.add_parser("summary", help="输出评论汇总 JSON（供 AI 分析）")
    p_sum.add_argument("--item-id", help="指定商品/内容 ID（不填则汇总全部）")
    p_sum.add_argument("--platform", default="all", help="平台（all / taobao / xhs / douyin，默认 all）")

    sub.add_parser("mcp", help="启动 MCP stdio 服务（供 Codex / Antigravity / Claude Code 调用）")

    sub.add_parser("xhs-doctor", help="检查 Chrome 小红书标签页与登录态")

    p_xhs = sub.add_parser("xhs-fetch", help="按关键词搜索小红书笔记并抓取评论")
    p_xhs.add_argument("--keyword", required=True, help="搜索关键词（如 示例品牌 关键词）")
    p_xhs.add_argument("--notes", type=int, default=3, help="最多抓取几篇笔记的评论（默认 3）")
    p_xhs.add_argument("--pages", type=int, default=2, help="每篇笔记最多抓取几页评论（默认 2）")

    sub.add_parser("dy-doctor", help="检查 Chrome 抖音标签页与注入状态")

    p_dy = sub.add_parser("dy-fetch", help="按关键词搜索抖音视频并抓取评论")
    p_dy.add_argument("--keyword", required=True, help="搜索关键词（如 示例品牌 关键词）")
    p_dy.add_argument("--videos", type=int, default=3, help="最多抓取几个视频的评论（默认 3）")

    args = parser.parse_args(argv)

    if args.cmd == "mcp":
        from .mcp_server import run_mcp
        run_mcp(db_path=args.db)
        return 0

    if args.cmd == "doctor":
        client = None
        try:
            client = _make_client(args.via)
            print(json.dumps(client.doctor(), ensure_ascii=False, indent=2))
            return 0
        except Exception as exc:
            print(json.dumps({"ready": False, "error": str(exc)}, ensure_ascii=False, indent=2))
            return 1
        finally:
            if client and hasattr(client, "close"):
                client.close()

    if args.cmd == "xhs-doctor":
        client = BridgeXhsClient()
        try:
            print(json.dumps(client.doctor(), ensure_ascii=False, indent=2))
            return 0
        except Exception as exc:
            print(json.dumps({"ready": False, "error": str(exc)}, ensure_ascii=False, indent=2))
            return 1
        finally:
            client.close()

    if args.cmd == "dy-doctor":
        client = BridgeDouyinClient()
        try:
            print(json.dumps(client.doctor(), ensure_ascii=False, indent=2))
            return 0
        except Exception as exc:
            print(json.dumps({"ready": False, "error": str(exc)}, ensure_ascii=False, indent=2))
            return 1
        finally:
            client.close()

    store = ReviewStore(args.db)
    client = None
    try:
        if args.cmd == "fetch":
            max_pages = args.pages if args.pages is not None else (3 if args.keyword else 5)
            import time
            if args.keyword:
                if args.via == "direct":
                    print("关键词搜索需通过 Chrome 扩展取数桥执行，请勿使用 --via direct。", file=sys.stderr)
                    return 2
                client = BridgeTaobaoRateClient()
                found = client.search_items(args.keyword, sort=args.sort)[:args.items]
                results = []
                for idx, item in enumerate(found):
                    iid, title, shop = item["item_id"], item.get("title", ""), item.get("shop_name", "")
                    store.upsert_product("taobao", iid, item_name=title, shop_name=shop)
                    try:
                        reviews, pages = client.fetch_item_reviews(iid, max_pages=max_pages)
                        saved = store.upsert_reviews("taobao", iid, reviews)
                        store.record_run("taobao", iid, pages, saved, "ok")
                        results.append({"item_id": iid, "title": title, "shop_name": shop, "pages": pages, "saved": saved})
                    except Exception as exc:
                        if any(k in str(exc) for k in ("风控", "验证", "滑块", "登录")):
                            raise
                        store.record_run("taobao", iid, 0, 0, "error", str(exc))
                        results.append({"item_id": iid, "title": title, "shop_name": shop, "error": str(exc), "saved": 0})
                    if idx + 1 < len(found):
                        time.sleep(5)
                print(json.dumps({"keyword": args.keyword, "sort": args.sort, "items": results}, ensure_ascii=False, indent=2))
                return 0

            targets = parse_input_items(args.input) if args.input else ([{"item_id": args.item_id, "name": args.name}] if args.item_id else [])
            if not targets:
                print("请提供 --item-id、--input 清单文件或 --keyword 关键词。", file=sys.stderr)
                return 2
            client = _make_client(args.via)
            for idx, t in enumerate(targets):
                if idx:
                    time.sleep(5)
                iid, name = t["item_id"], t.get("name", "")
                store.upsert_product("taobao", iid, item_name=name)
                reviews, pages = client.fetch_item_reviews(iid, max_pages=max_pages)
                saved = store.upsert_reviews("taobao", iid, reviews)
                store.record_run("taobao", iid, pages, saved, "ok")
                print(json.dumps({"item_id": iid, "pages": pages, "saved": saved}, ensure_ascii=False))
            return 0

        if args.cmd == "export":
            count = store.export_excel(args.out, item_id=args.item_id, platform=args.platform)
            print(json.dumps({"exported": count, "platform": args.platform, "out": str(args.out)}, ensure_ascii=False))
            return 0

        if args.cmd == "summary":
            print(json.dumps(store.summarize(item_id=args.item_id, platform=args.platform), ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "xhs-fetch":
            client = BridgeXhsClient()
            notes = client.search_notes(args.keyword, page=1, page_size=max(args.notes, 10))[:args.notes]
            results = []
            for n in notes:
                nid, title = n["note_id"], n["title"]
                store.upsert_product("xhs", nid, item_name=title, shop_name=n.get("author", ""))
                try:
                    comments, pages = client.fetch_note_comments(nid, xsec_token=n.get("xsec_token", ""), note_title=title, max_pages=args.pages)
                    saved = store.upsert_reviews("xhs", nid, comments)
                    store.record_run("xhs", nid, pages, saved, "ok")
                    results.append({"note_id": nid, "title": title, "liked": n.get("liked_count"), "pages": pages, "saved": saved})
                except Exception as exc:
                    if any(k in str(exc) for k in ("风控", "验证", "滑块", "登录")):
                        raise
                    store.record_run("xhs", nid, 0, 0, "error", str(exc))
                    results.append({"note_id": nid, "title": title, "error": str(exc), "saved": 0})
            print(json.dumps({"keyword": args.keyword, "notes": results}, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "dy-fetch":
            import time, random
            client = BridgeDouyinClient()
            videos = client.search_videos(args.keyword)[:args.videos]
            results = []
            for idx, v in enumerate(videos):
                aid, desc = v["aweme_id"], v["desc"]
                store.upsert_product("douyin", aid, item_name=desc[:100], shop_name=v.get("author", ""))
                try:
                    comments = client.fetch_video_comments(aid, video_desc=desc)
                    saved = store.upsert_reviews("douyin", aid, comments)
                    store.record_run("douyin", aid, 1, saved, "ok")
                    results.append({"aweme_id": aid, "desc": desc[:60], "digg": v.get("digg_count"), "saved": saved})
                except Exception as exc:
                    if any(k in str(exc) for k in ("风控", "验证", "滑块", "登录")):
                        raise
                    store.record_run("douyin", aid, 0, 0, "error", str(exc))
                    results.append({"aweme_id": aid, "desc": desc[:60], "error": str(exc), "saved": 0})
                if idx + 1 < len(videos):
                    time.sleep(random.uniform(2.0, 4.0))
            print(json.dumps({"keyword": args.keyword, "videos": results}, ensure_ascii=False, indent=2))
            return 0
    finally:
        if client and hasattr(client, "close"):
            client.close()
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
