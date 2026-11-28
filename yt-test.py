import argparse
import json
import os
import time
from datetime import datetime, timedelta, timezone
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from db import (
    DEFAULT_CHANNELS_FILE,
    DEFAULT_DB_PATH,
    get_connection,
    init_db,
    prune_old_deals,
    sync_from_json,
    upsert_channel,
    upsert_deal,
)
from deal_parser import (
    discover_sponsor_deals_in_description,
    extract_deal_details,
    extract_video_id,
)

# Set YOUTUBE_API_KEY in your environment or .env file
API_KEY = os.getenv("YOUTUBE_API_KEY", "")

# Seed list of brands that heavily use YouTube creator referral links
SPONSOR_DOMAINS = [
    "nordvpn.com/",
    "brilliant.org/",
    "saily.com/",
    "incogni.com/",
    "surfshark.com/",
    "hostinger.com/",
    "deleteme.com/",
    "ground.news/",
    "betterhelp.com/",
    "skillshare.com/",
    "audible.com/",
    "factor75.com/",
    "hellofresh.com/",
    "aura.com/",
    "babbel.com/",
    "notion.so/",
    "elevenlabs.io/",
    "squarespace.com/",
    "shopify.com/",
    "rayconglobal.com/",
    # Games, Hobbies & Media
    "chess.com/",
    "displate.com/",
    "kiwico.com/",
    "nebula.tv/",
    "curiositystream.com/",
    "crunchyroll.com/",
    # Food & Nutrition
    "drinkag1.com/",
    "seed.com/",
    # Finance, Travel & Languages
    "rocketmoney.com/",
    "airalo.com/",
    "holafly.com/",
    "italki.com/",
]

KNOWN_DOMAIN_SET = {d.rstrip("/").lower() for d in SPONSOR_DOMAINS}
TARGET_CHANNEL_COUNT = 500
MIN_SUBSCRIBERS = 15_000  # Filter out tiny channels unlikely to have active 40%+ codes
LOOKBACK_DAYS = 90        # Only videos uploaded in the last 90 days


def get_youtube_client(api_key: str):
    if not api_key:
        raise ValueError("Set YOUTUBE_API_KEY in environment variables or a .env file first.")
    return build("youtube", "v3", developerKey=api_key)


def search_sponsored_videos(youtube, query: str, published_after: str, max_pages: int = 2) -> dict:
    """
    Searches recent videos matching an exact sponsor URL stem and returns
    a mapping of {channel_id: [matched_sample_video_urls]}.
    Uses 1 call from the daily 100-call search.list bucket per page.
    """
    discovered = {}
    page_token = None

    for _ in range(max_pages):
        try:
            response = youtube.search().list(
                part="snippet",
                q=f'"{query}"',
                type="video",
                order="date",
                publishedAfter=published_after,
                maxResults=50,
                pageToken=page_token,
            ).execute()
        except HttpError as e:
            print(f"[!] API error on query '{query}': {e}")
            break

        for item in response.get("items", []):
            snippet = item["snippet"]
            channel_id = snippet["channelId"]
            video_id = item["id"]["videoId"]
            video_url = f"https://www.youtube.com/watch?v={video_id}"

            discovered.setdefault(channel_id, []).append({
                "brand_stem": query,
                "video_url": video_url,
                "video_title": snippet["title"],
                "published_at": snippet["publishedAt"],
            })

        page_token = response.get("nextPageToken")
        if not page_token:
            break

    return discovered


def enrich_channels(youtube, channel_ids: list[str]) -> list[dict]:
    """
    Batch-fetches subscriber count, uploads playlist ID, and country
    for up to 50 channels per API call (costs 1 unit per 50 channels).
    """
    enriched = []

    for i in range(0, len(channel_ids), 50):
        batch = channel_ids[i : i + 50]
        try:
            response = youtube.channels().list(
                part="snippet,statistics,contentDetails",
                id=",".join(batch),
                maxResults=50,
            ).execute()
        except HttpError as e:
            print(f"[!] Error enriching batch {i}: {e}")
            continue

        for item in response.get("items", []):
            stats = item.get("statistics", {})
            snippet = item.get("snippet", {})
            content = item.get("contentDetails", {})

            if stats.get("hiddenSubscriberCount", False):
                continue

            sub_count = int(stats.get("subscriberCount", 0))
            if sub_count < MIN_SUBSCRIBERS:
                continue

            enriched.append({
                "channel_id": item["id"],
                "title": snippet.get("title"),
                "custom_url": snippet.get("customUrl"),
                "country": snippet.get("country", "UNKNOWN"),
                "subscribers": sub_count,
                "video_count": int(stats.get("videoCount", 0)),
                "uploads_playlist_id": content.get("relatedPlaylists", {}).get("uploads"),
            })

    return enriched


def fetch_video_descriptions(youtube, video_ids: list[str]) -> dict[str, str]:
    """
    Batch-fetches full video descriptions for up to 50 videos per API call
    (costs 1 quota unit per 50 videos).
    """
    descriptions: dict[str, str] = {}
    unique_ids = list(dict.fromkeys(vid for vid in video_ids if vid))

    for i in range(0, len(unique_ids), 50):
        batch = unique_ids[i : i + 50]
        try:
            response = youtube.videos().list(
                part="snippet",
                id=",".join(batch),
                maxResults=50,
            ).execute()
        except HttpError as e:
            print(f"[!] Error fetching video descriptions batch {i}: {e}")
            continue

        for item in response.get("items", []):
            descriptions[item["id"]] = item.get("snippet", {}).get("description", "")

    return descriptions


def enrich_sponsorship_offers(youtube, channels: list[dict], force: bool = False) -> int:
    """
    Fetches full descriptions for sponsorship videos and parses discount,
    promo_code, sponsor_url, and offer_snippet onto each sample_sponsorship item.
    """
    pending_ids: list[str] = []
    for ch in channels:
        for item in ch.get("sample_sponsorships", []):
            if force or not item.get("description_fetched"):
                vid = extract_video_id(item.get("video_url", ""))
                if vid:
                    pending_ids.append(vid)

    if not pending_ids:
        return 0

    print(f"Fetching full descriptions for {len(set(pending_ids))} videos...")
    descriptions = fetch_video_descriptions(youtube, pending_ids)

    updated = 0
    for ch in channels:
        for item in ch.get("sample_sponsorships", []):
            vid = extract_video_id(item.get("video_url", ""))
            if vid not in descriptions:
                continue
            details = extract_deal_details(descriptions[vid], item.get("brand_stem", ""))
            item.update(details)
            item["description_fetched"] = True
            updated += 1

    return updated


def poll_channel_uploads(youtube, max_channels: int = 150, videos_per_channel: int = 10) -> tuple[int, int]:
    """
    Daily update job: polls tracked creators' uploads_playlist_id (1 unit/channel),
    fetches descriptions in batches of 50 (1 unit/50 videos), and discovers both
    known and new sponsor brands from recent uploads.
    """
    init_db(DEFAULT_DB_PATH)
    conn = get_connection(DEFAULT_DB_PATH)
    cutoff_iso = (datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    try:
        channels = conn.execute(
            """
            SELECT channel_id, title, subscribers, uploads_playlist_id
            FROM channels
            WHERE COALESCE(uploads_playlist_id, '') != ''
            ORDER BY last_polled_at ASC, subscribers DESC
            LIMIT ?
            """,
            (max_channels,),
        ).fetchall()

        if not channels:
            print("[!] No tracked channels with uploads_playlist_id in deals.db.")
            return 0, 0

        candidate_videos: list[dict] = []
        for ch in channels:
            try:
                resp = youtube.playlistItems().list(
                    part="snippet,contentDetails",
                    playlistId=ch["uploads_playlist_id"],
                    maxResults=videos_per_channel,
                ).execute()
            except HttpError as e:
                print(f"[!] Playlist poll error for {ch['title']}: {e}")
                continue

            conn.execute(
                "UPDATE channels SET last_polled_at = ? WHERE channel_id = ?",
                (now_iso, ch["channel_id"]),
            )

            for item in resp.get("items", []):
                snippet = item.get("snippet", {})
                vid = item.get("contentDetails", {}).get("videoId") or snippet.get("resourceId", {}).get("videoId")
                pub = snippet.get("publishedAt", "")
                if not vid or (pub and pub < cutoff_iso):
                    continue
                candidate_videos.append({
                    "channel_id": ch["channel_id"],
                    "channel_title": ch["title"],
                    "subscribers": ch["subscribers"],
                    "video_id": vid,
                    "video_title": snippet.get("title", ""),
                    "published_at": pub,
                })

        conn.commit()
        if not candidate_videos:
            return len(channels), 0

        descriptions = fetch_video_descriptions(youtube, [v["video_id"] for v in candidate_videos])
        upserted = 0
        for v in candidate_videos:
            desc = descriptions.get(v["video_id"], "")
            if not desc:
                continue
            found_deals = discover_sponsor_deals_in_description(desc, KNOWN_DOMAIN_SET)
            for deal in found_deals:
                source = "seed" if deal["brand_domain"] in KNOWN_DOMAIN_SET else "uploads_crawl"
                upsert_deal(
                    conn,
                    {
                        **deal,
                        "channel_title": v["channel_title"],
                        "channel_id": v["channel_id"],
                        "subscribers": v["subscribers"],
                        "video_id": v["video_id"],
                        "video_title": v["video_title"],
                        "published_at": v["published_at"],
                        "last_seen_at": now_iso,
                        "source": source,
                    },
                )
                upserted += 1

        conn.commit()
        return len(channels), upserted
    finally:
        conn.close()


def _normalize_brand_query(brand: str) -> str:
    cleaned = brand.strip().lower()
    if "." in cleaned and not cleaned.endswith("/"):
        return cleaned + "/"
    return cleaned


def discover_brands_incremental(youtube, brand_inputs: list[str], max_pages: int = 2) -> tuple[int, int]:
    """
    Searches YouTube only for the given brand names/domains, enriches any
    channels not yet in deals.db, extracts discounts via videos.list, and
    upserts new deals into deals.db without wiping or re-crawling existing data.
    """
    init_db(DEFAULT_DB_PATH)
    conn = get_connection(DEFAULT_DB_PATH)
    published_after = (
        datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    try:
        existing_channels = {
            r["channel_id"]: dict(r)
            for r in conn.execute(
                "SELECT channel_id, title, custom_url, country, subscribers, uploads_playlist_id FROM channels"
            ).fetchall()
        }

        raw_channels: dict[str, list[dict]] = {}
        queries = [_normalize_brand_query(b) for b in brand_inputs if b.strip()]
        if not queries:
            return 0, 0

        for q_str in queries:
            matches = search_sponsored_videos(youtube, q_str, published_after, max_pages=max_pages)
            for cid, videos in matches.items():
                raw_channels.setdefault(cid, []).extend(videos)
            print(f"  Searched '{q_str:<22}' -> Matched channels so far: {len(raw_channels)}")
            time.sleep(0.2)

        missing_cids = [cid for cid in raw_channels if cid not in existing_channels]
        if missing_cids:
            print(f"Enriching {len(missing_cids)} new channels via channels.list...")
            for ch in enrich_channels(youtube, missing_cids):
                upsert_channel(conn, ch)
                existing_channels[ch["channel_id"]] = ch

        qualified_videos: list[tuple[dict, dict]] = []
        for cid, videos in raw_channels.items():
            ch = existing_channels.get(cid)
            if not ch:
                continue
            for v in videos:
                qualified_videos.append((ch, v))

        vid_ids = [extract_video_id(v["video_url"]) for _, v in qualified_videos]
        descriptions = fetch_video_descriptions(youtube, vid_ids) if vid_ids else {}

        upserted = 0
        for ch, v in qualified_videos:
            vid = extract_video_id(v["video_url"])
            desc = descriptions.get(vid, "")
            brand_stem = v["brand_stem"]
            brand_domain = brand_stem.rstrip("/").lower()

            details = extract_deal_details(desc, brand_stem)
            # Filter out false-positive fuzzy matches when full description lacks the brand/offer
            if desc and not details["offer_snippet"]:
                continue

            # If a plain brand name (without '.') was given and a sponsor URL was extracted,
            # prefer the actual domain from the sponsor URL when available.
            sponsor_url = details.get("sponsor_url") or ""
            if "." not in brand_domain and sponsor_url:
                from deal_parser import normalize_domain
                parsed_dom = normalize_domain(sponsor_url)
                if parsed_dom:
                    brand_domain = parsed_dom

            upsert_deal(
                conn,
                {
                    "brand_domain": brand_domain,
                    "sponsor_url": sponsor_url or v["video_url"],
                    "promo_code": details.get("promo_code") or "",
                    "offer_snippet": details.get("offer_snippet") or "",
                    "discount": details.get("discount") or "",
                    "channel_title": ch["title"],
                    "channel_id": ch["channel_id"],
                    "subscribers": ch.get("subscribers") or 0,
                    "video_id": vid,
                    "video_title": v["video_title"],
                    "published_at": v["published_at"],
                    "last_seen_at": now_iso,
                    "source": "seed",
                },
            )
            upserted += 1

        conn.commit()
        return len(queries), upserted
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description="Discover & maintain YouTube creator sponsor deals.")
    parser.add_argument(
        "--sync-json",
        action="store_true",
        help="Sync discovered_sponsor_channels.json into deals.db locally (no API calls).",
    )
    parser.add_argument(
        "--enrich",
        action="store_true",
        help="Enrich existing discovered_sponsor_channels.json via videos.list and sync deals.db.",
    )
    parser.add_argument(
        "--daily",
        action="store_true",
        help="Poll tracked creator upload playlists for new deals and prune expired ones.",
    )
    parser.add_argument(
        "--add-brands",
        nargs="+",
        metavar="BRAND",
        help="Incrementally search & upsert new brand domains/names into deals.db (e.g. --add-brands chess.com ridge.com).",
    )
    parser.add_argument(
        "--new-only",
        action="store_true",
        help="Only search domains from SPONSOR_DOMAINS that do not yet exist in deals.db.",
    )
    parser.add_argument(
        "--max-channels",
        type=int,
        default=150,
        help="Max channels to poll in --daily mode (default: 150).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-fetch descriptions even if already marked description_fetched.",
    )
    args = parser.parse_args()

    if args.sync_json:
        imported = sync_from_json(DEFAULT_CHANNELS_FILE, DEFAULT_DB_PATH)
        pruned = prune_old_deals(LOOKBACK_DAYS, DEFAULT_DB_PATH)
        print(f"Synced {imported} deals from '{DEFAULT_CHANNELS_FILE.name}' into '{DEFAULT_DB_PATH.name}' (pruned {pruned} expired).")
        return

    youtube = get_youtube_client(API_KEY)

    if args.add_brands:
        b_count, upserted = discover_brands_incremental(youtube, args.add_brands)
        pruned = prune_old_deals(LOOKBACK_DAYS, DEFAULT_DB_PATH)
        print(f"Incremental brand update done: searched {b_count} brand(s), upserted {upserted} deals, pruned {pruned} expired.")
        return

    if args.new_only:
        init_db(DEFAULT_DB_PATH)
        conn = get_connection(DEFAULT_DB_PATH)
        try:
            existing_brands = {
                r["brand_domain"].lower()
                for r in conn.execute("SELECT DISTINCT brand_domain FROM deals").fetchall()
            }
        finally:
            conn.close()
        missing = [d for d in SPONSOR_DOMAINS if d.rstrip("/").lower() not in existing_brands]
        if not missing:
            print("All SPONSOR_DOMAINS already have deals in deals.db. Nothing to fetch.")
            return
        b_count, upserted = discover_brands_incremental(youtube, missing)
        pruned = prune_old_deals(LOOKBACK_DAYS, DEFAULT_DB_PATH)
        print(f"New-only discovery done: searched {b_count} missing brand(s), upserted {upserted} deals, pruned {pruned} expired.")
        return

    if args.daily:
        polled, found = poll_channel_uploads(youtube, max_channels=args.max_channels)
        pruned = prune_old_deals(LOOKBACK_DAYS, DEFAULT_DB_PATH)
        print(f"Daily crawl done: polled {polled} channels, upserted {found} deals, pruned {pruned} expired deals.")
        return

    if args.enrich:
        with open(DEFAULT_CHANNELS_FILE, "r", encoding="utf-8") as f:
            channels = json.load(f)
        updated = enrich_sponsorship_offers(youtube, channels, force=args.force)
        with open(DEFAULT_CHANNELS_FILE, "w", encoding="utf-8") as f:
            json.dump(channels, f, indent=2, ensure_ascii=False)
        imported = sync_from_json(DEFAULT_CHANNELS_FILE, DEFAULT_DB_PATH)
        pruned = prune_old_deals(LOOKBACK_DAYS, DEFAULT_DB_PATH)
        print(f"Enriched {updated} entries, synced {imported} deals to '{DEFAULT_DB_PATH.name}', pruned {pruned} expired.")
        return

    published_after = (
        datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")

    raw_channels = {}

    print(f"Starting discovery across {len(SPONSOR_DOMAINS)} sponsor domains...")
    for domain in SPONSOR_DOMAINS:
        matches = search_sponsored_videos(youtube, domain, published_after, max_pages=2)
        for cid, videos in matches.items():
            raw_channels.setdefault(cid, []).extend(videos)

        print(f"  Searched '{domain:<18}' -> Total unique raw channels: {len(raw_channels)}")

        if len(raw_channels) >= int(TARGET_CHANNEL_COUNT * 1.4):
            print("Collected sufficient raw candidates, moving to enrichment...")
            break

        time.sleep(0.2)

    print(f"\nEnriching {len(raw_channels)} unique channels via channels.list...")
    qualified_channels = enrich_channels(youtube, list(raw_channels.keys()))

    for ch in qualified_channels:
        ch["sample_sponsorships"] = raw_channels[ch["channel_id"]]

    qualified_channels.sort(key=lambda x: x["subscribers"], reverse=True)
    final_channels = qualified_channels[:TARGET_CHANNEL_COUNT]

    enrich_sponsorship_offers(youtube, final_channels)

    with open(DEFAULT_CHANNELS_FILE, "w", encoding="utf-8") as f:
        json.dump(final_channels, f, indent=2, ensure_ascii=False)

    imported = sync_from_json(DEFAULT_CHANNELS_FILE, DEFAULT_DB_PATH)
    pruned = prune_old_deals(LOOKBACK_DAYS, DEFAULT_DB_PATH)
    print(f"\nDone! Saved {len(final_channels)} channels, synced {imported} deals to '{DEFAULT_DB_PATH.name}' (pruned {pruned} expired).")


if __name__ == "__main__":
    main()
