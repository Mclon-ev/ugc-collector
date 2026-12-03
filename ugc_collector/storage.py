"""SQLite 增量去重存储与 Excel 导出。"""
from __future__ import annotations

import json
import sqlite3
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from openpyxl import Workbook

DEFAULT_DB_PATH = Path.home() / ".ugc-collector" / "ugc.db"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS products (
    platform TEXT NOT NULL,
    item_id TEXT NOT NULL,
    item_name TEXT DEFAULT '',
    shop_name TEXT DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (platform, item_id)
);

CREATE TABLE IF NOT EXISTS reviews (
    platform TEXT NOT NULL,
    item_id TEXT NOT NULL,
    review_id TEXT NOT NULL,
    user_nick TEXT DEFAULT '',
    rate_date TEXT DEFAULT '',
    sku_info TEXT DEFAULT '',
    content TEXT DEFAULT '',
    append_content TEXT DEFAULT '',
    append_days INTEGER,
    has_images INTEGER DEFAULT 0,
    image_urls_json TEXT DEFAULT '[]',
    reply_content TEXT DEFAULT '',
    raw_json TEXT DEFAULT '{}',
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (platform, item_id, review_id)
);

CREATE TABLE IF NOT EXISTS crawl_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform TEXT NOT NULL,
    item_id TEXT NOT NULL,
    pages_fetched INTEGER DEFAULT 0,
    reviews_saved INTEGER DEFAULT 0,
    status TEXT NOT NULL,
    message TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class ReviewStore:
    def __init__(self, db_path: Path = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path, timeout=30.0)
        self.conn.row_factory = sqlite3.Row
        if str(self.db_path) != ":memory:":
            self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.executescript(SCHEMA_SQL)

    def close(self) -> None:
        self.conn.close()

    def upsert_product(self, platform: str, item_id: str, item_name: str = "", shop_name: str = "") -> None:
        self.conn.execute(
            """
            INSERT INTO products (platform, item_id, item_name, shop_name, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(platform, item_id) DO UPDATE SET
                item_name = CASE WHEN excluded.item_name != '' THEN excluded.item_name ELSE products.item_name END,
                shop_name = CASE WHEN excluded.shop_name != '' THEN excluded.shop_name ELSE products.shop_name END,
                updated_at = excluded.updated_at
            """,
            (platform, item_id, item_name, shop_name, _now_iso()),
        )
        self.conn.commit()

    def upsert_reviews(self, platform: str, item_id: str, reviews: Iterable[dict[str, Any]]) -> int:
        now = _now_iso()
        rows = []
        for r in reviews:
            imgs = r.get("image_urls") or []
            rows.append((
                platform,
                item_id,
                str(r["review_id"]),
                str(r.get("user_nick") or ""),
                str(r.get("rate_date") or ""),
                str(r.get("sku_info") or ""),
                str(r.get("content") or ""),
                str(r.get("append_content") or ""),
                r.get("append_days"),
                1 if imgs else 0,
                json.dumps(imgs, ensure_ascii=False),
                str(r.get("reply_content") or ""),
                json.dumps(r.get("raw") or {}, ensure_ascii=False),
                now,
            ))
        if not rows:
            return 0
        self.conn.executemany(
            """
            INSERT INTO reviews (
                platform, item_id, review_id, user_nick, rate_date, sku_info,
                content, append_content, append_days, has_images, image_urls_json,
                reply_content, raw_json, fetched_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(platform, item_id, review_id) DO UPDATE SET
                content = excluded.content,
                append_content = excluded.append_content,
                append_days = excluded.append_days,
                has_images = excluded.has_images,
                image_urls_json = excluded.image_urls_json,
                reply_content = excluded.reply_content,
                fetched_at = excluded.fetched_at
            """,
            rows,
        )
        self.conn.commit()
        return len(rows)

    def record_run(self, platform: str, item_id: str, pages: int, saved: int, status: str, message: str = "") -> None:
        self.conn.execute(
            "INSERT INTO crawl_runs (platform, item_id, pages_fetched, reviews_saved, status, message, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (platform, item_id, pages, saved, status, message, _now_iso()),
        )
        self.conn.commit()

    def query_reviews(self, item_id: str | None = None, platform: str = "taobao") -> list[dict[str, Any]]:
        if platform == "all":
            if item_id:
                cur = self.conn.execute(
                    "SELECT r.*, p.item_name FROM reviews r LEFT JOIN products p ON r.platform=p.platform AND r.item_id=p.item_id WHERE r.item_id=? ORDER BY r.platform, r.rate_date DESC",
                    (item_id,),
                )
            else:
                cur = self.conn.execute(
                    "SELECT r.*, p.item_name FROM reviews r LEFT JOIN products p ON r.platform=p.platform AND r.item_id=p.item_id ORDER BY r.platform, r.item_id, r.rate_date DESC"
                )
            return [dict(row) for row in cur.fetchall()]
        if item_id:
            cur = self.conn.execute(
                "SELECT r.*, p.item_name FROM reviews r LEFT JOIN products p ON r.platform=p.platform AND r.item_id=p.item_id WHERE r.platform=? AND r.item_id=? ORDER BY r.rate_date DESC",
                (platform, item_id),
            )
        else:
            cur = self.conn.execute(
                "SELECT r.*, p.item_name FROM reviews r LEFT JOIN products p ON r.platform=p.platform AND r.item_id=p.item_id WHERE r.platform=? ORDER BY r.item_id, r.rate_date DESC",
                (platform,),
            )
        return [dict(row) for row in cur.fetchall()]

    def summarize(self, item_id: str | None = None, platform: str = "taobao") -> dict[str, Any]:
        rows = self.query_reviews(item_id=item_id, platform=platform)
        total = len(rows)
        with_images = sum(1 for r in rows if r["has_images"])
        with_append = sum(1 for r in rows if r["append_content"])
        sku_counts = Counter(r["sku_info"] or "(未标注SKU)" for r in rows).most_common(10)
        return {
            "platform": platform,
            "item_id": item_id or "ALL",
            "total_reviews": total,
            "with_images": with_images,
            "with_append": with_append,
            "top_skus": [{"sku": k, "count": v} for k, v in sku_counts],
            "sample_reviews": [
                {
                    "item_id": r["item_id"],
                    "item_name": r.get("item_name") or "",
                    "rate_date": r["rate_date"],
                    "sku_info": r["sku_info"],
                    "content": r["content"],
                    "append_content": r["append_content"],
                }
                for r in rows[:20]
            ],
        }

    def export_excel(self, out_path: Path, item_id: str | None = None, platform: str = "taobao") -> int:
        rows = self.query_reviews(item_id=item_id, platform=platform)
        wb = Workbook()
        ws = wb.active
        ws.title = "评论明细"
        headers = ["平台", "商品ID", "商品名称", "评论ID", "用户昵称", "评论时间", "SKU属性", "评论内容", "追评内容", "追评天数", "是否有图", "商家回复", "抓取时间"]
        ws.append(headers)
        for r in rows:
            ws.append([
                r["platform"], r["item_id"], r.get("item_name") or "", r["review_id"],
                r["user_nick"], r["rate_date"], r["sku_info"], r["content"],
                r["append_content"], r["append_days"], "是" if r["has_images"] else "否",
                r["reply_content"], r["fetched_at"],
            ])

        ws_sum = wb.create_sheet("来源汇总")
        ws_sum.append(["平台", "商品/内容ID", "标题/名称", "评论数", "晒图数", "追评数"])
        by_key: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for r in rows:
            by_key.setdefault((r["platform"], r["item_id"]), []).append(r)
        for (plat, iid), items in by_key.items():
            ws_sum.append([
                plat,
                iid,
                items[0].get("item_name") or "",
                len(items),
                sum(1 for x in items if x["has_images"]),
                sum(1 for x in items if x["append_content"]),
            ])

        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        wb.save(out_path)
        return len(rows)
