import os
import json
import time
from datetime import datetime, timedelta, timezone
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# Set your API key in environment variables or paste it here for quick testing
API_KEY = os.getenv("YOUTUBE_API_KEY", "AIzaSyDzSSncZDTpJHjm0f8ALBI3Y6dyO85LgQY")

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
]

TARGET_CHANNEL_COUNT = 500
MIN_SUBSCRIBERS = 15_000  # Filter out tiny channels unlikely to have active 40%+ codes
LOOKBACK_DAYS = 90        # Only videos uploaded in the last 90 days


def get_youtube_client(api_key: str):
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
                q=f'"{query}"',  # Exact phrase match for the domain stem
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

            # Skip channels with hidden subscriber counts or below threshold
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


def main():
    if API_KEY == "YOUR_YOUTUBE_API_KEY_HERE":
        raise ValueError("Set your YOUTUBE_API_KEY first.")

    youtube = get_youtube_client(API_KEY)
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

        # Stop early once we have enough raw candidates to comfortably hit 500 after filtering
        if len(raw_channels) >= int(TARGET_CHANNEL_COUNT * 1.4):
            print("Collected sufficient raw candidates, moving to enrichment...")
            break

        time.sleep(0.2)

    print(f"\nEnriching {len(raw_channels)} unique channels via channels.list...")
    qualified_channels = enrich_channels(youtube, list(raw_channels.keys()))

    # Attach sample matched sponsored videos to each qualified channel
    for ch in qualified_channels:
        ch["sample_sponsorships"] = raw_channels[ch["channel_id"]]

    # Sort by subscriber count descending and keep top 500
    qualified_channels.sort(key=lambda x: x["subscribers"], reverse=True)
    final_channels = qualified_channels[:TARGET_CHANNEL_COUNT]

    output_file = "discovered_sponsor_channels.json"
    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(final_channels, f, indent=2, ensure_ascii=False)

    print(f"\nDone! Saved {len(final_channels)} qualified channels to '{output_file}'.")


if __name__ == "__main__":
    main()