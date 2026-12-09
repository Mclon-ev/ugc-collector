import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from openpyxl import load_workbook

from ugc_collector.bridge import BridgeServer
from ugc_collector.douyin import parse_dy_comments, parse_dy_search_videos
from ugc_collector.mtop import LoginRequiredError, RiskTriggeredError, build_mtop_url, check_risk_text, is_token_error, token_of
from ugc_collector.storage import ReviewStore
from ugc_collector.taobao import BridgeTaobaoRateClient, parse_input_items, parse_rate_list, parse_taobao_search_items
from ugc_collector.xhs import parse_xhs_comments, parse_xhs_search_notes


class CoreTests(unittest.TestCase):
    def test_mtop_signing_and_risk_detection(self):
        self.assertEqual(token_of("abcdef_1700000000000"), "abcdef")
        url = build_mtop_url("mtop.taobao.rate.detaillist.get", "6.0", {"auctionNumId": "123", "pageNo": 1}, "abcdef", timestamp_ms=1700000000000)
        qs = parse_qs(urlparse(url).query)
        self.assertEqual(qs["appKey"][0], "12574478")
        self.assertEqual(qs["t"][0], "1700000000000")
        self.assertTrue(len(qs["sign"][0]) == 32)
        self.assertTrue(is_token_error({"ret": ["FAIL_SYS_TOKEN_EXOIRED::令牌过期"]}))
        with self.assertRaises(RiskTriggeredError):
            check_risk_text("{\"ret\":[\"RGV587_ERROR::SM::哎哟喂,被挤爆啦\"]}")

    def page_client(self, result):
        with patch("ugc_collector.taobao.acquire_bridge") as acquire:
            client = BridgeTaobaoRateClient()
        client.bridge.request.return_value = result
        return client

    def test_taobao_page_hook(self):
        rate = {"id": 1, "rateContent": "款式好", "displayUserNick": "甲"}
        pc = {"rateDetail": {"rateList": [rate]}}
        standard = {"data": {"rateList": [rate]}}
        self.assertEqual(parse_rate_list(standard), parse_rate_list(pc))
        client = self.page_client({"ok": True, "pages_fetched": 2, "raw_pages": [
            json.dumps(pc), {"data": {"feedRateList": [{"id": 2, "feedback": "发货快"}]}}]})
        reviews, pages = client.fetch_item_reviews("123", max_pages=4, delay_range=(1.5, 3))
        client.bridge.request.assert_called_once_with("taobao_page_reviews",
            {"item_id": "123", "max_pages": 4, "delay_ms": 1500}, timeout=88.0)
        self.assertEqual(pages, 2)
        self.assertEqual([r["review_id"] for r in reviews], ["1", "2"])
        self.assertEqual(reviews[0]["user_nick"], "甲")

    def test_taobao_page_dom(self):
        card = {"content": " 做工好 ", "author": "乙", "date": "2026-12-01", "sku": "金色",
                "append_content": "戴着舒服", "images_count": 1, "image_urls": ["pic.jpg"]}
        client = self.page_client({"ok": True, "pages_fetched": 1, "dom_reviews": [card, {"content": " "}]})
        reviews, pages = client.fetch_item_reviews("123", max_pages=1)
        self.assertEqual(pages, 1)
        self.assertEqual(len(reviews), 1)
        rid = reviews[0]["review_id"]
        self.assertTrue(rid)
        self.assertEqual(reviews[0], {"review_id": rid, "content": "做工好", "user_nick": "乙",
            "rate_date": "2026-12-01", "sku_info": "金色", "append_content": "戴着舒服",
            "append_days": None, "image_urls": ["pic.jpg"], "reply_content": "", "raw": card})
        self.assertEqual(client.fetch_item_reviews("123")[0], reviews)
        self.assertNotEqual(client.fetch_item_reviews("124")[0][0]["review_id"], rid)

    def test_taobao_page_merge(self):
        page = {"comments": [{"rateId": "1", "content": "做工 好", "userNick": "原作者"}]}
        client = self.page_client({"ok": True, "pages_fetched": 2, "raw_pages": [page, page],
            "dom_reviews": [{"content": "做工  好"}, {"review_id": "1", "content": "截断"},
                            {"review_id": "2", "content": "独立评价"}]})
        rows, pages = client.fetch_item_reviews("123")
        self.assertEqual(pages, 2)
        self.assertEqual([(r["review_id"], r["user_nick"]) for r in rows], [("1", "原作者"), ("2", "")])

    def test_taobao_page_gates(self):
        url = "https://detail.tmall.com/item.htm?id=123"
        for field in ("error", "text", "raw_pages"):
            for marker, error in (("FAIL_SYS_SESSION_EXPIRED", LoginRequiredError),
                                  ("RGV587", RiskTriggeredError), ("访问受限", RiskTriggeredError)):
                with self.subTest(field=field, marker=marker):
                    payload = {"ret": [marker]}
                    result = {"ok": field != "error", "pages_fetched": 1, "page_url": url,
                              field: [payload] if field == "raw_pages" else json.dumps(payload, ensure_ascii=False)}
                    with self.assertRaises(error) as ctx:
                        self.page_client(result).fetch_item_reviews("123")
                    self.assertIn(url, str(ctx.exception))
        with self.assertRaises(LoginRequiredError):
            self.page_client({"ok": False, "page_url": "https://login.taobao.com/"}).fetch_item_reviews("123")
        with self.assertRaisesRegex(RuntimeError, "商品详情页未就绪"):
            self.page_client({"ok": False, "error": "商品详情页未就绪"}).fetch_item_reviews("123")

    def test_store_dedup_and_excel_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.db"
            out_xlsx = Path(tmp) / "out.xlsx"
            csv_path = Path(tmp) / "items.csv"
            csv_path.write_text("item_id,name\n10001,黄金手链\n", encoding="utf-8")

            items = parse_input_items(csv_path)
            self.assertEqual(items, [{"item_id": "10001", "name": "黄金手链"}])

            sample = parse_rate_list({
                "data": {
                    "rateList": [
                        {
                            "id": "r1",
                            "userNick": "a***b",
                            "feedbackDate": "2026-11-26",
                            "skuValueName": "足金 16cm",
                            "feedback": "质感很好",
                            "appendComment": {"content": "戴了一周不掉色", "intervalDay": 7},
                            "feedPicPathList": ["https://img.example.com/1.jpg"],
                        }
                    ]
                }
            })

            store = ReviewStore(db_path)
            try:
                store.upsert_product("taobao", "10001", item_name="黄金手链")
                store.upsert_reviews("taobao", "10001", sample)
                store.upsert_reviews("taobao", "10001", sample)  # 重复写入应去重
                summary = store.summarize("10001")
                self.assertEqual(summary["total_reviews"], 1)
                self.assertEqual(summary["with_images"], 1)
                self.assertEqual(summary["with_append"], 1)

                exported = store.export_excel(out_xlsx, "10001", platform="all")
                self.assertEqual(exported, 1)
                wb = load_workbook(out_xlsx)
                self.assertEqual(wb.sheetnames, ["评论明细", "来源汇总"])
                self.assertEqual(wb["评论明细"].max_row, 2)
            finally:
                store.close()

    def test_bridge_server_roundtrip(self):
        srv = BridgeServer(port=47859)
        srv.start()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            def worker():
                req = urllib.request.Request(
                    "http://127.0.0.1:47859/next",
                    headers={"Origin": "chrome-extension://test-id"},
                )
                with opener.open(req, timeout=5) as resp:
                    task = json.loads(resp.read().decode("utf-8"))
                post = urllib.request.Request(
                    "http://127.0.0.1:47859/result",
                    data=json.dumps({"id": task["id"], "ok": True, "echo": task["params"]["item_id"]}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Origin": "chrome-extension://test-id"},
                    method="POST",
                )
                with opener.open(post, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)

            t = threading.Thread(target=worker, daemon=True)
            t.start()
            res = srv.request("taobao_rate", {"item_id": "100000000001"}, timeout=5.0)
            self.assertTrue(res["ok"])
            self.assertEqual(res["echo"], "100000000001")
            t.join(timeout=2)
        finally:
            srv.stop()

    def test_shared_bridge_and_platform_queues(self):
        from ugc_collector.bridge import acquire_bridge, release_bridge

        b1 = acquire_bridge(port=47860)
        b2 = acquire_bridge(port=47860)
        self.assertIs(b1, b2)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            def pull_and_reply(platform: str, expected_kind: str):
                req = urllib.request.Request(
                    f"http://127.0.0.1:47860/next?platform={platform}",
                    headers={"Origin": "chrome-extension://test-id"},
                )
                with opener.open(req, timeout=5) as resp:
                    task = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(task["kind"], expected_kind)
                post = urllib.request.Request(
                    "http://127.0.0.1:47860/result",
                    data=json.dumps({"id": task["id"], "ok": True, "platform": platform}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Origin": "chrome-extension://test-id"},
                    method="POST",
                )
                with opener.open(post, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)

            t1 = threading.Thread(target=pull_and_reply, args=("xhs", "xhs_search"), daemon=True)
            t2 = threading.Thread(target=pull_and_reply, args=("douyin", "dy_search"), daemon=True)
            t1.start()
            t2.start()

            results = {}

            def run_req(key, kind):
                results[key] = b1.request(kind, {"keyword": "test"}, timeout=5.0)

            r1 = threading.Thread(target=run_req, args=("xhs", "xhs_search"), daemon=True)
            r2 = threading.Thread(target=run_req, args=("dy", "dy_search"), daemon=True)
            r1.start()
            r2.start()
            r1.join(timeout=5)
            r2.join(timeout=5)
            t1.join(timeout=2)
            t2.join(timeout=2)

            self.assertEqual(results["xhs"]["platform"], "xhs")
            self.assertEqual(results["dy"]["platform"], "douyin")
        finally:
            release_bridge(47860)
            release_bridge(47860)

    def test_risk_text_outputs_verify_url(self):
        from ugc_collector.mtop import RiskTriggeredError, check_risk_text

        with self.assertRaises(RiskTriggeredError) as ctx1:
            check_risk_text('{"ret":["RGV587_ERROR::SM"],"data":{"url":"https://h5api.m.taobao.com/verify/123?a=1\\u0026b=2"}}')
        self.assertIn("https://h5api.m.taobao.com/verify/123?a=1&b=2", str(ctx1.exception))

        with self.assertRaises(RiskTriggeredError) as ctx2:
            check_risk_text('{"msg":"请完成滑块验证"}', page_url="https://www.xiaohongshu.com/search_result?keyword=test")
        self.assertIn("https://www.xiaohongshu.com/search_result?keyword=test", str(ctx2.exception))

    def test_cleanup_tabs_routing(self):
        from ugc_collector.bridge import _platform_of

        self.assertEqual(_platform_of("cleanup_tabs", {"platform": "xhs"}), "xhs")
        self.assertEqual(_platform_of("cleanup_tabs", {"platform": "douyin"}), "douyin")
        self.assertEqual(_platform_of("cleanup_tabs", {"platform": "taobao"}), "taobao")

    def test_xhs_parsers(self):
        notes = parse_xhs_search_notes({
            "data": {
                "items": [{
                    "id": "n1",
                    "xsec_token": "tok1",
                    "note_card": {"display_title": "示例足金转运珠", "type": "normal", "user": {"nickname": "用户A"}, "interact_info": {"liked_count": "88"}},
                }]
            }
        })
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["note_id"], "n1")
        comments, cur, has_more = parse_xhs_comments({
            "data": {
                "cursor": "c2",
                "has_more": True,
                "comments": [{"id": "cm1", "content": "好看", "user_info": {"nickname": "B"}, "like_count": 3, "ip_location": "浙江"}],
            }
        }, note_title="示例足金转运珠")
        self.assertEqual(len(comments), 1)
        self.assertEqual(cur, "c2")
        self.assertTrue(has_more)

    def test_douyin_parsers(self):
        videos = parse_dy_search_videos({
            "data": [{
                "aweme_info": {
                    "aweme_id": "74000001",
                    "desc": "示例转运珠开箱",
                    "author": {"nickname": "博主C"},
                    "statistics": {"digg_count": 320, "comment_count": 15},
                }
            }]
        })
        self.assertEqual(len(videos), 1)
        self.assertEqual(videos[0]["aweme_id"], "74000001")
        comments = parse_dy_comments({
            "comments": [{"cid": "dc1", "text": "克重多少", "user": {"nickname": "用户D"}, "digg_count": 2, "ip_label": "浙江"}]
        }, video_desc="示例转运珠开箱")
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["content"], "克重多少")

    def test_taobao_search_parser_and_mcp_keyword(self):
        from ugc_collector.mcp_server import build_mcp

        parsed = parse_taobao_search_items({
            "data": {
                "items": [
                    {"item_id": "1001", "title": "足金转运珠", "shop_name": "官方旗舰店", "price": "599", "sales": "100+"},
                    {"item_id": "1001", "title": "重复商品应去重"},
                    {"item_id": "bad_id", "title": "非法ID应过滤"},
                    {"item_id": "1002", "title": "黄金手串", "shop_name": "品牌店"},
                ]
            }
        })
        self.assertEqual([x["item_id"] for x in parsed], ["1001", "1002"])
        self.assertEqual(parsed[0]["shop_name"], "官方旗舰店")

        class FakeClient:
            def search_items(self, keyword, sort="default", timeout=35.0):
                self.last_search = (keyword, sort)
                if sort == "invalid":
                    raise ValueError("不支持的排序方式")
                return [
                    {"item_id": "1001", "title": "足金转运珠", "shop_name": "官方旗舰店"},
                    {"item_id": "1002", "title": "黄金手串", "shop_name": "品牌店"},
                ]

            def fetch_item_reviews(self, item_id, max_pages=3):
                if item_id == "1001":
                    raise RuntimeError("商品暂无评价")
                return ([{"review_id": "r1002", "user_nick": "u1", "content": "好看"}], 1)

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "kw.db"
            mcp = build_mcp(db_path=db_path)
            tool_fn = mcp._tool_manager._tools["ugc_fetch_taobao"].fn
            with patch("ugc_collector.mcp_server.BridgeTaobaoRateClient", return_value=FakeClient()), patch("ugc_collector.mcp_server.time.sleep") as sleep:
                res = json.loads(tool_fn(keyword="转运珠", sort="sale-desc"))
                sleep.assert_called_once_with(5)
                sleep.reset_mock()
                tool_fn(item_ids=["1002", "", "1002", ""])
                sleep.assert_called_once_with(5)
            self.assertEqual(res["platform"], "taobao")
            self.assertEqual(res["keyword"], "转运珠")
            self.assertEqual(res["sort"], "sale-desc")
            self.assertEqual(len(res["results"]), 2)
            self.assertEqual(res["results"][0]["saved"], 0)
            self.assertIn("error", res["results"][0])
            self.assertEqual(res["results"][1]["saved"], 1)


if __name__ == "__main__":
    unittest.main()
