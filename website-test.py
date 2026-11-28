import html
import json
from pathlib import Path
import uvicorn
from fastapi import FastAPI, Query
from fastapi.responses import HTMLResponse

BASE_DIR = Path(__file__).resolve().parent
CHANNELS_FILE = BASE_DIR / "discovered_sponsor_channels.json"

app = FastAPI()


def load_deals_from_json() -> list[dict]:
    if not CHANNELS_FILE.exists():
        print(f"[!] File not found: {CHANNELS_FILE}")
        return []

    with open(CHANNELS_FILE, "r", encoding="utf-8") as f:
        channels = json.load(f)

    deals = []
    seen_videos = set()

    for ch in channels:
        channel_title = ch.get("title", "Unknown Creator")
        subscribers = ch.get("subscribers", 0)

        for item in ch.get("sample_sponsorships", []):
            video_url = item.get("video_url", "")
            brand = item.get("brand_stem", "").rstrip("/")
            if not video_url or (brand, video_url) in seen_videos:
                continue

            seen_videos.add((brand, video_url))
            deals.append({
                "brand": brand,
                "video_url": video_url,
                "video_title": item.get("video_title", ""),
                "published_at": item.get("published_at", "")[:10],
                "channel_title": channel_title,
                "subscribers": subscribers,
            })

    deals.sort(key=lambda x: (x["published_at"], x["subscribers"]), reverse=True)
    print(f"[*] Loaded {len(deals)} deals directly from {CHANNELS_FILE.name}")
    return deals


DEALS = load_deals_from_json()


def filter_deals(q: str) -> list[dict]:
    term = q.strip().lower()
    if not term:
        return DEALS
    return [
        d for d in DEALS
        if term in d["brand"].lower()
        or term in d["channel_title"].lower()
        or term in d["video_title"].lower()
    ]


@app.get("/api/search")
def search_deals(q: str = Query(default="")):
    matches = filter_deals(q)
    return {"deals": matches[:60], "total": len(matches)}


@app.get("/", response_class=HTMLResponse)
def index(q: str = Query(default="")):
    matches = filter_deals(q)
    initial_cards = []

    for d in matches[:60]:
        initial_cards.append(
            f'<div class="deal-card">'
            f'<div>'
            f'<div class="brand">{html.escape(d["brand"])}</div>'
            f'<div class="title">{html.escape(d["video_title"])}</div>'
            f'<div class="meta">Creator: {html.escape(d["channel_title"])} · {html.escape(d["published_at"])}</div>'
            f'</div>'
            f'<a class="cta" href="{html.escape(d["video_url"])}" target="_blank" rel="noopener">Open Video ↗</a>'
            f'</div>'
        )

    status_text = (
        f'Found {len(matches)} creator video(s) for "{html.escape(q)}"'
        if q.strip()
        else f"Showing latest {min(60, len(matches))} of {len(matches)} indexed deals"
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Creator Discounts</title>
  <style>
    :root {{ --accent: #199ebf; --bg: #0f172a; --card: #1e293b; --text: #f8fafc; --muted: #94a3b8; --border: #334155; }}
    * {{ box-sizing: border-box; font-family: system-ui, -apple-system, sans-serif; }}
    body {{ margin: 0; background: var(--bg); color: var(--text); padding: 40px 20px; }}
    .container {{ max-width: 780px; margin: 0 auto; }}
    h1 {{ margin: 0 0 8px 0; font-size: 1.8rem; }}
    p.subtitle {{ margin: 0 0 24px 0; color: var(--muted); }}
    .search-box {{ display: flex; gap: 10px; margin-bottom: 20px; }}
    input {{ flex: 1; background: var(--card); border: 1px solid var(--border); color: var(--text); padding: 14px 16px; border-radius: 8px; font-size: 1rem; outline: none; }}
    input:focus {{ border-color: var(--accent); }}
    button {{ background: var(--accent); color: #fff; border: none; padding: 0 22px; border-radius: 8px; font-size: 1rem; font-weight: 600; cursor: pointer; }}
    .status {{ color: var(--muted); font-size: 0.9rem; margin-bottom: 16px; }}
    .deal-card {{ background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 16px 18px; margin-bottom: 12px; display: flex; justify-content: space-between; align-items: center; gap: 16px; }}
    .brand {{ font-weight: 700; font-size: 1.05rem; color: #38bdf8; margin-bottom: 4px; }}
    .title {{ color: #e2e8f0; font-size: 0.92rem; margin-bottom: 6px; }}
    .meta {{ color: var(--muted); font-size: 0.82rem; }}
    .cta {{ background: var(--accent); color: #fff; text-decoration: none; padding: 10px 14px; border-radius: 6px; font-weight: 600; font-size: 0.9rem; white-space: nowrap; }}
    .cta:hover {{ opacity: 0.9; }}
  </style>
</head>
<body>
  <div class="container">
    <h1>Find Creator Discounts</h1>
    <p class="subtitle">Search any service to see YouTube creators with active partner videos.</p>

    <div class="search-box">
      <input type="text" id="q" value="{html.escape(q)}" placeholder="Type a service (e.g. nordvpn, brilliant, saily, hostinger)..." autofocus />
      <button type="button" id="searchBtn">Search</button>
    </div>

    <div class="status" id="status">{status_text}</div>
    <div id="results">{"".join(initial_cards)}</div>
  </div>

  <script>
    const input = document.getElementById("q");
    const btn = document.getElementById("searchBtn");
    const statusEl = document.getElementById("status");
    const resultsEl = document.getElementById("results");

    async function runSearch() {{
      const q = input.value.trim();
      const res = await fetch("/api/search?q=" + encodeURIComponent(q));
      const data = await res.json();

      statusEl.textContent = q
        ? "Found " + data.total + ' creator video(s) for "' + q + '"'
        : "Showing latest " + data.deals.length + " of " + data.total + " indexed deals";

      resultsEl.innerHTML = "";
      data.deals.forEach(function(d) {{
        const card = document.createElement("div");
        card.className = "deal-card";

        const left = document.createElement("div");
        const brand = document.createElement("div");
        brand.className = "brand";
        brand.textContent = d.brand;

        const title = document.createElement("div");
        title.className = "title";
        title.textContent = d.video_title;

        const meta = document.createElement("div");
        meta.className = "meta";
        meta.textContent = "Creator: " + d.channel_title + " · " + d.published_at;

        left.appendChild(brand);
        left.appendChild(title);
        left.appendChild(meta);

        const link = document.createElement("a");
        link.className = "cta";
        link.href = d.video_url;
        link.target = "_blank";
        link.rel = "noopener";
        link.textContent = "Open Video ↗";

        card.appendChild(left);
        card.appendChild(link);
        resultsEl.appendChild(card);
      }});
    }}

    btn.addEventListener("click", runSearch);
    input.addEventListener("input", runSearch);
    input.addEventListener("keydown", function(e) {{
      if (e.key === "Enter") runSearch();
    }});
  </script>
</body>
</html>
"""


if __name__ == "__main__":
    uvicorn.run("website-test:app", host="127.0.0.1", port=8000, reload=True)