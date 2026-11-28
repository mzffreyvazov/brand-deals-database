import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from deal_parser import extract_deal_details, extract_video_id

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = Path(os.getenv("DB_PATH", str(BASE_DIR / "deals.db")))
DEFAULT_CHANNELS_FILE = BASE_DIR / "discovered_sponsor_channels.json"


def get_connection(db_path: Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def init_db(db_path: Path = DEFAULT_DB_PATH) -> None:
    conn = get_connection(db_path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS channels (
                channel_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                custom_url TEXT,
                country TEXT,
                subscribers INTEGER DEFAULT 0,
                uploads_playlist_id TEXT,
                last_polled_at TEXT
            );

            CREATE TABLE IF NOT EXISTS deals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                brand_domain TEXT NOT NULL,
                sponsor_url TEXT NOT NULL,
                promo_code TEXT,
                offer_snippet TEXT,
                discount TEXT,
                channel_title TEXT NOT NULL,
                channel_id TEXT NOT NULL,
                subscribers INTEGER DEFAULT 0,
                video_id TEXT NOT NULL,
                video_title TEXT NOT NULL,
                published_at TEXT NOT NULL,
                last_seen_at TEXT,
                source TEXT DEFAULT 'seed',
                UNIQUE(video_id, sponsor_url)
            );

            CREATE TABLE IF NOT EXISTS feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                target TEXT NOT NULL,
                note TEXT,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_deals_published ON deals(published_at DESC, subscribers DESC);
            CREATE INDEX IF NOT EXISTS idx_deals_brand ON deals(brand_domain);
            """
        )
        existing_cols = {
            row["name"] for row in conn.execute("PRAGMA table_info(deals)").fetchall()
        }
        for col, ddl in (
            ("discount", "ALTER TABLE deals ADD COLUMN discount TEXT"),
            ("last_seen_at", "ALTER TABLE deals ADD COLUMN last_seen_at TEXT"),
            ("source", "ALTER TABLE deals ADD COLUMN source TEXT DEFAULT 'seed'"),
        ):
            if col not in existing_cols:
                conn.execute(ddl)
        conn.commit()
    finally:
        conn.close()


def upsert_channel(conn: sqlite3.Connection, ch: dict, polled_at: Optional[str] = None) -> None:
    conn.execute(
        """
        INSERT INTO channels (
            channel_id, title, custom_url, country, subscribers, uploads_playlist_id, last_polled_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(channel_id) DO UPDATE SET
            title = excluded.title,
            custom_url = COALESCE(excluded.custom_url, channels.custom_url),
            country = COALESCE(excluded.country, channels.country),
            subscribers = CASE
                WHEN excluded.subscribers > 0 THEN excluded.subscribers
                ELSE channels.subscribers
            END,
            uploads_playlist_id = COALESCE(excluded.uploads_playlist_id, channels.uploads_playlist_id),
            last_polled_at = COALESCE(excluded.last_polled_at, channels.last_polled_at)
        """,
        (
            ch.get("channel_id", ""),
            ch.get("title", "Unknown Creator"),
            ch.get("custom_url"),
            ch.get("country"),
            int(ch.get("subscribers") or 0),
            ch.get("uploads_playlist_id"),
            polled_at,
        ),
    )


def upsert_deal(conn: sqlite3.Connection, deal: dict) -> None:
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute(
        """
        INSERT INTO deals (
            brand_domain, sponsor_url, promo_code, offer_snippet, discount,
            channel_title, channel_id, subscribers, video_id, video_title,
            published_at, last_seen_at, source
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(video_id, sponsor_url) DO UPDATE SET
            promo_code = COALESCE(NULLIF(excluded.promo_code, ''), deals.promo_code),
            offer_snippet = COALESCE(NULLIF(excluded.offer_snippet, ''), deals.offer_snippet),
            discount = COALESCE(NULLIF(excluded.discount, ''), deals.discount),
            subscribers = excluded.subscribers,
            last_seen_at = excluded.last_seen_at,
            source = COALESCE(excluded.source, deals.source)
        """,
        (
            deal["brand_domain"].rstrip("/").lower(),
            deal["sponsor_url"],
            deal.get("promo_code") or None,
            deal.get("offer_snippet") or None,
            deal.get("discount") or None,
            deal["channel_title"],
            deal["channel_id"],
            int(deal.get("subscribers") or 0),
            deal["video_id"],
            deal["video_title"],
            deal["published_at"],
            deal.get("last_seen_at") or now_iso,
            deal.get("source") or "seed",
        ),
    )


def sync_from_json(
    channels_file: Path = DEFAULT_CHANNELS_FILE,
    db_path: Path = DEFAULT_DB_PATH,
) -> int:
    """Import/refresh channels and deals from discovered_sponsor_channels.json."""
    init_db(db_path)
    if not channels_file.exists():
        return 0

    with open(channels_file, "r", encoding="utf-8") as f:
        channels = json.load(f)

    conn = get_connection(db_path)
    count = 0
    try:
        for ch in channels:
            upsert_channel(conn, ch)
            for item in ch.get("sample_sponsorships", []):
                brand = item.get("brand_stem", "").rstrip("/").lower()
                snippet = item.get("offer_snippet") or ""
                sponsor_url = item.get("sponsor_url") or ""

                # Skip obvious false-positive search hits (e.g. "News Ground" for ground.news)
                if snippet and brand and brand not in snippet.lower() and brand not in sponsor_url.lower():
                    continue

                discount = item.get("discount") or ""
                promo_code = item.get("promo_code") or ""
                if snippet and not discount:
                    reparsed = extract_deal_details(snippet, brand)
                    discount = reparsed.get("discount") or ""
                    promo_code = promo_code or (reparsed.get("promo_code") or "")
                    sponsor_url = sponsor_url or (reparsed.get("sponsor_url") or "")

                vid = extract_video_id(item.get("video_url", ""))
                if not vid:
                    continue

                upsert_deal(
                    conn,
                    {
                        "brand_domain": brand,
                        "sponsor_url": sponsor_url or item.get("video_url", ""),
                        "promo_code": promo_code,
                        "offer_snippet": snippet,
                        "discount": discount,
                        "channel_title": ch.get("title", "Unknown Creator"),
                        "channel_id": ch.get("channel_id", ""),
                        "subscribers": ch.get("subscribers", 0),
                        "video_id": vid,
                        "video_title": item.get("video_title", ""),
                        "published_at": item.get("published_at", ""),
                        "source": "seed",
                    },
                )
                count += 1
        conn.commit()
    finally:
        conn.close()
    return count


def prune_old_deals(max_age_days: int = 90, db_path: Path = DEFAULT_DB_PATH) -> int:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).strftime("%Y-%m-%d")
    conn = get_connection(db_path)
    try:
        cur = conn.execute("DELETE FROM deals WHERE substr(published_at, 1, 10) < ?", (cutoff,))
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()


def ensure_db_seeded(
    db_path: Path = DEFAULT_DB_PATH,
    channels_file: Path = DEFAULT_CHANNELS_FILE,
) -> None:
    init_db(db_path)
    conn = get_connection(db_path)
    try:
        total = conn.execute("SELECT COUNT(*) FROM deals").fetchone()[0]
    finally:
        conn.close()
    if total == 0 and channels_file.exists():
        sync_from_json(channels_file, db_path)


def query_deals(
    q: str = "",
    only_discounted: bool = False,
    limit: int = 60,
    db_path: Path = DEFAULT_DB_PATH,
) -> tuple[list[dict], int]:
    conn = get_connection(db_path)
    try:
        where_clauses = []
        params: list = []

        if only_discounted:
            where_clauses.append("(COALESCE(discount, '') != '' OR COALESCE(promo_code, '') != '')")

        term = q.strip().lower()
        if term:
            like = f"%{term}%"
            where_clauses.append(
                "("
                "LOWER(brand_domain) LIKE ? OR "
                "LOWER(channel_title) LIKE ? OR "
                "LOWER(video_title) LIKE ? OR "
                "LOWER(COALESCE(discount, '')) LIKE ? OR "
                "LOWER(COALESCE(promo_code, '')) LIKE ? OR "
                "LOWER(COALESCE(offer_snippet, '')) LIKE ?"
                ")"
            )
            params.extend([like, like, like, like, like, like])

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        total = conn.execute(
            f"SELECT COUNT(*) FROM deals {where_sql}",
            params,
        ).fetchone()[0]

        rows = conn.execute(
            f"""
            SELECT brand_domain, sponsor_url, promo_code, offer_snippet, discount,
                   channel_title, subscribers, video_id, video_title, published_at, source
            FROM deals
            {where_sql}
            ORDER BY substr(published_at, 1, 10) DESC, subscribers DESC
            LIMIT ?
            """,
            (*params, limit),
        ).fetchall()

        results = []
        for r in rows:
            video_url = f"https://www.youtube.com/watch?v={r['video_id']}"
            sponsor_url = r["sponsor_url"] if r["sponsor_url"] != video_url else ""
            results.append({
                "brand": r["brand_domain"],
                "video_url": video_url,
                "video_title": r["video_title"],
                "published_at": (r["published_at"] or "")[:10],
                "channel_title": r["channel_title"],
                "subscribers": r["subscribers"] or 0,
                "discount": r["discount"] or "",
                "promo_code": r["promo_code"] or "",
                "sponsor_url": sponsor_url,
                "offer_snippet": r["offer_snippet"] or "",
                "source": r["source"] or "seed",
            })
        return results, total
    finally:
        conn.close()


def get_top_brands(limit: int = 8, db_path: Path = DEFAULT_DB_PATH) -> list[str]:
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT brand_domain, COUNT(*) AS cnt
            FROM deals
            GROUP BY brand_domain
            ORDER BY cnt DESC, brand_domain ASC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [r["brand_domain"] for r in rows]
    finally:
        conn.close()


def save_feedback(
    kind: str,
    target: str,
    note: str = "",
    db_path: Path = DEFAULT_DB_PATH,
) -> int:
    init_db(db_path)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn = get_connection(db_path)
    try:
        cur = conn.execute(
            "INSERT INTO feedback (kind, target, note, created_at) VALUES (?, ?, ?, ?)",
            (kind.strip()[:32], target.strip()[:200], note.strip()[:500], now_iso),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()
