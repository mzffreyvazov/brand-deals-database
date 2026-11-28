import html
import json
from pathlib import Path
import uvicorn
from fastapi import FastAPI, Query
from fastapi.responses import HTMLResponse

BASE_DIR = Path(__file__).resolve().parent
CHANNELS_FILE = BASE_DIR / "discovered_sponsor_channels.json"

app = FastAPI()


def format_subscribers(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n // 1_000}K"
    return str(n)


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
                "subs_label": format_subscribers(subscribers),
                "discount": item.get("discount", ""),
                "promo_code": item.get("promo_code", ""),
                "sponsor_url": item.get("sponsor_url", ""),
                "offer_snippet": item.get("offer_snippet", ""),
            })

    deals.sort(key=lambda x: (x["published_at"], x["subscribers"]), reverse=True)
    print(f"[*] Loaded {len(deals)} deals directly from {CHANNELS_FILE.name}")
    return deals


DEALS = load_deals_from_json()


def filter_deals(q: str, only_discounted: bool = False) -> list[dict]:
    term = q.strip().lower()
    results = DEALS
    if only_discounted:
        results = [d for d in results if d["discount"] or d["promo_code"]]
    if not term:
        return results
    return [
        d for d in results
        if term in d["brand"].lower()
        or term in d["channel_title"].lower()
        or term in d["video_title"].lower()
        or term in d["discount"].lower()
        or term in d["promo_code"].lower()
        or term in d["offer_snippet"].lower()
    ]


@app.get("/api/search")
def search_deals(q: str = Query(default=""), discounted: bool = Query(default=False)):
    matches = filter_deals(q, only_discounted=discounted)
    return {"deals": matches[:60], "total": len(matches)}


def render_deal_row(d: dict) -> str:
    discount_badge = (
        f'<span class="tag tag-deal">{html.escape(d["discount"])}</span>'
        if d["discount"]
        else '<span class="tag tag-muted">offer in link/video</span>'
    )
    code_badge = (
        f'<button type="button" class="tag tag-code" data-code="{html.escape(d["promo_code"])}" '
        f'title="Click to copy promo code">CODE: {html.escape(d["promo_code"])}</button>'
        if d["promo_code"]
        else ""
    )
    snippet_html = (
        f'<div class="snippet">&gt; {html.escape(d["offer_snippet"])}</div>'
        if d["offer_snippet"]
        else ""
    )
    deal_link_html = (
        f'<a class="action-link" href="{html.escape(d["sponsor_url"])}" target="_blank" rel="noopener">[deal link]</a> '
        if d["sponsor_url"]
        else ""
    )
    return (
        f'<li class="deal-row">'
        f'<div class="row-top">'
        f'<span class="brand">{html.escape(d["brand"])}</span> '
        f'{discount_badge}'
        f'{code_badge}'
        f'<span class="actions">{deal_link_html}'
        f'<a class="action-link" href="{html.escape(d["video_url"])}" target="_blank" rel="noopener">[watch video]</a></span>'
        f'</div>'
        f'<div class="title">{html.escape(d["video_title"])}</div>'
        f'{snippet_html}'
        f'<div class="meta">creator: {html.escape(d["channel_title"])} ({html.escape(d["subs_label"])} subs) | {html.escape(d["published_at"])}</div>'
        f'</li>'
    )


@app.get("/", response_class=HTMLResponse)
def index(q: str = Query(default=""), discounted: bool = Query(default=False)):
    matches = filter_deals(q, only_discounted=discounted)
    initial_rows = [render_deal_row(d) for d in matches[:60]]

    status_text = (
        f'{len(matches)} match(es) for "{html.escape(q)}"'
        if q.strip()
        else f"showing {min(60, len(matches))} of {len(matches)} indexed deals"
    )
    checked_attr = "checked" if discounted else ""

    quick_brands = [
        "nordvpn", "surfshark", "incogni", "saily",
        "ground.news", "hostinger", "squarespace", "brilliant",
    ]
    quick_links = " ".join(
        f'<button type="button" class="quick-btn" data-q="{b}">{b}</button>'
        for b in quick_brands
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>CREATOR DEALS // INDEX</title>
  <style>
    * {{ box-sizing: border-box; border-radius: 0; }}
    body {{
      margin: 0;
      padding: 20px 16px 48px;
      background: #f6f6ef;
      color: #111111;
      font-family: ui-monospace, "Cascadia Mono", "Consolas", "Courier New", monospace;
      font-size: 13px;
      line-height: 1.45;
    }}
    .wrap {{
      max-width: 820px;
      margin: 0 auto;
    }}
    header {{
      border-bottom: 2px solid #111111;
      padding-bottom: 10px;
      margin-bottom: 14px;
    }}
    h1 {{
      margin: 0 0 2px 0;
      font-size: 18px;
      font-weight: 700;
      letter-spacing: 0.5px;
      text-transform: uppercase;
    }}
    .subtitle {{
      margin: 0;
      color: #555555;
      font-size: 12px;
    }}
    .search-row {{
      display: flex;
      gap: 6px;
      margin-bottom: 8px;
    }}
    input[type="text"] {{
      flex: 1;
      border: 1px solid #111111;
      background: #ffffff;
      color: #111111;
      font-family: inherit;
      font-size: 13px;
      padding: 7px 9px;
      outline: none;
    }}
    input[type="text"]:focus {{
      background: #fffff8;
      outline: 1px solid #111111;
    }}
    button.btn {{
      border: 1px solid #111111;
      background: #e4e4da;
      color: #111111;
      font-family: inherit;
      font-size: 13px;
      font-weight: 700;
      padding: 7px 14px;
      cursor: pointer;
    }}
    button.btn:hover {{
      background: #111111;
      color: #f6f6ef;
    }}
    .controls {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin-bottom: 12px;
      padding-bottom: 10px;
      border-bottom: 1px solid #c9c9be;
      font-size: 12px;
    }}
    .quick-list {{
      display: flex;
      flex-wrap: wrap;
      gap: 4px;
      align-items: center;
    }}
    .quick-label {{
      color: #555555;
      margin-right: 2px;
    }}
    .quick-btn {{
      border: 1px solid #b5b5a8;
      background: #efefe7;
      color: #111111;
      font-family: inherit;
      font-size: 11px;
      padding: 2px 6px;
      cursor: pointer;
    }}
    .quick-btn:hover {{
      border-color: #111111;
      background: #ffffff;
    }}
    .filter-toggle {{
      display: inline-flex;
      align-items: center;
      gap: 5px;
      cursor: pointer;
      color: #222222;
      user-select: none;
    }}
    .status {{
      color: #555555;
      font-size: 12px;
      margin-bottom: 10px;
    }}
    ol.deal-list {{
      list-style: none;
      margin: 0;
      padding: 0;
      border-top: 1px solid #111111;
    }}
    li.deal-row {{
      padding: 10px 4px;
      border-bottom: 1px dashed #b9b9ad;
    }}
    li.deal-row:hover {{
      background: #efefe6;
    }}
    .row-top {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px;
      margin-bottom: 3px;
    }}
    .brand {{
      font-weight: 700;
      font-size: 13px;
      color: #000000;
    }}
    .tag {{
      display: inline-block;
      font-family: inherit;
      font-size: 11px;
      padding: 1px 6px;
      border: 1px solid #111111;
      line-height: 1.35;
    }}
    .tag-deal {{
      background: #fff3a8;
      color: #111111;
      font-weight: 700;
    }}
    .tag-code {{
      background: #111111;
      color: #f6f6ef;
      font-weight: 700;
      cursor: pointer;
    }}
    .tag-code:hover {{
      background: #333333;
    }}
    .tag-muted {{
      background: transparent;
      border-color: #b5b5a8;
      color: #666666;
    }}
    .actions {{
      margin-left: auto;
      white-space: nowrap;
      font-size: 12px;
    }}
    a.action-link {{
      color: #0033aa;
      text-decoration: underline;
    }}
    a.action-link:visited {{
      color: #551a8b;
    }}
    a.action-link:hover {{
      background: #0033aa;
      color: #ffffff;
      text-decoration: none;
    }}
    .title {{
      color: #222222;
      margin-bottom: 2px;
    }}
    .snippet {{
      color: #444444;
      font-size: 12px;
      margin-bottom: 2px;
      word-break: break-word;
    }}
    .meta {{
      color: #666666;
      font-size: 11px;
    }}
    .empty {{
      padding: 18px 0;
      color: #555555;
    }}
    @media (max-width: 600px) {{
      .actions {{
        margin-left: 0;
        width: 100%;
      }}
    }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <h1>Creator Deals Index</h1>
      <p class="subtitle">barebone lookup for active youtube creator promo links &amp; discounts</p>
    </header>

    <div class="search-row">
      <input type="text" id="q" value="{html.escape(q)}" placeholder="search brand, creator, code, or discount (e.g. nordvpn, 50%)" autofocus />
      <button type="button" class="btn" id="searchBtn">Search</button>
    </div>

    <div class="controls">
      <div class="quick-list">
        <span class="quick-label">tags:</span>
        {quick_links}
        <button type="button" class="quick-btn" data-q="">[all]</button>
      </div>
      <label class="filter-toggle">
        <input type="checkbox" id="discountedOnly" {checked_attr} />
        only known discount/code
      </label>
    </div>

    <div class="status" id="status">{status_text}</div>
    <ol class="deal-list" id="results">{"".join(initial_rows)}</ol>
  </div>

  <script>
    const input = document.getElementById("q");
    const btn = document.getElementById("searchBtn");
    const discountedEl = document.getElementById("discountedOnly");
    const statusEl = document.getElementById("status");
    const resultsEl = document.getElementById("results");
    let activeController = null;
    let debounceTimer = null;

    function buildRow(d) {{
      const li = document.createElement("li");
      li.className = "deal-row";

      const top = document.createElement("div");
      top.className = "row-top";

      const brand = document.createElement("span");
      brand.className = "brand";
      brand.textContent = d.brand;
      top.appendChild(brand);

      const dealTag = document.createElement("span");
      if (d.discount) {{
        dealTag.className = "tag tag-deal";
        dealTag.textContent = d.discount;
      }} else {{
        dealTag.className = "tag tag-muted";
        dealTag.textContent = "offer in link/video";
      }}
      top.appendChild(dealTag);

      if (d.promo_code) {{
        const codeBtn = document.createElement("button");
        codeBtn.type = "button";
        codeBtn.className = "tag tag-code";
        codeBtn.dataset.code = d.promo_code;
        codeBtn.title = "Click to copy promo code";
        codeBtn.textContent = "CODE: " + d.promo_code;
        top.appendChild(codeBtn);
      }}

      const actions = document.createElement("span");
      actions.className = "actions";
      if (d.sponsor_url) {{
        const dealLink = document.createElement("a");
        dealLink.className = "action-link";
        dealLink.href = d.sponsor_url;
        dealLink.target = "_blank";
        dealLink.rel = "noopener";
        dealLink.textContent = "[deal link]";
        actions.appendChild(dealLink);
        actions.appendChild(document.createTextNode(" "));
      }}
      const vidLink = document.createElement("a");
      vidLink.className = "action-link";
      vidLink.href = d.video_url;
      vidLink.target = "_blank";
      vidLink.rel = "noopener";
      vidLink.textContent = "[watch video]";
      actions.appendChild(vidLink);
      top.appendChild(actions);

      const title = document.createElement("div");
      title.className = "title";
      title.textContent = d.video_title;

      li.appendChild(top);
      li.appendChild(title);

      if (d.offer_snippet) {{
        const snip = document.createElement("div");
        snip.className = "snippet";
        snip.textContent = "> " + d.offer_snippet;
        li.appendChild(snip);
      }}

      const meta = document.createElement("div");
      meta.className = "meta";
      meta.textContent = "creator: " + d.channel_title + " (" + d.subs_label + " subs) | " + d.published_at;
      li.appendChild(meta);

      return li;
    }}

    async function runSearch() {{
      const q = input.value.trim();
      const discounted = discountedEl.checked;
      if (activeController) activeController.abort();
      activeController = new AbortController();

      const params = new URLSearchParams();
      if (q) params.set("q", q);
      if (discounted) params.set("discounted", "true");
      const queryStr = params.toString();
      history.replaceState(null, "", queryStr ? "/?" + queryStr : "/");

      try {{
        const res = await fetch("/api/search?" + queryStr, {{ signal: activeController.signal }});
        const data = await res.json();

        statusEl.textContent = q
          ? data.total + ' match(es) for "' + q + '"'
          : "showing " + data.deals.length + " of " + data.total + " indexed deals";

        resultsEl.innerHTML = "";
        if (data.deals.length === 0) {{
          const empty = document.createElement("li");
          empty.className = "empty";
          empty.textContent = "no matching deals found.";
          resultsEl.appendChild(empty);
          return;
        }}
        data.deals.forEach(function(d) {{
          resultsEl.appendChild(buildRow(d));
        }});
      }} catch (err) {{
        if (err.name !== "AbortError") console.error(err);
      }}
    }}

    function scheduleSearch() {{
      clearTimeout(debounceTimer);
      debounceTimer = setTimeout(runSearch, 120);
    }}

    btn.addEventListener("click", runSearch);
    discountedEl.addEventListener("change", runSearch);
    input.addEventListener("input", scheduleSearch);
    input.addEventListener("keydown", function(e) {{
      if (e.key === "Enter") {{
        clearTimeout(debounceTimer);
        runSearch();
      }}
    }});

    document.querySelectorAll(".quick-btn").forEach(function(b) {{
      b.addEventListener("click", function() {{
        input.value = b.dataset.q;
        runSearch();
      }});
    }});

    resultsEl.addEventListener("click", function(e) {{
      const codeBtn = e.target.closest(".tag-code");
      if (!codeBtn || !codeBtn.dataset.code) return;
      const code = codeBtn.dataset.code;
      navigator.clipboard.writeText(code).then(function() {{
        const orig = codeBtn.textContent;
        codeBtn.textContent = "COPIED: " + code;
        setTimeout(function() {{ codeBtn.textContent = orig; }}, 1200);
      }});
    }});
  </script>
</body>
</html>
"""


if __name__ == "__main__":
    uvicorn.run("website-test:app", host="127.0.0.1", port=8000, reload=True)
