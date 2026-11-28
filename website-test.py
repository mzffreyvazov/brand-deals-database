from collections import defaultdict, deque
import html
import os
import time
import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from db import ensure_db_seeded, get_top_brands, query_deals, save_feedback

app = FastAPI()
ensure_db_seeded()

_FEEDBACK_WINDOW_SECONDS = 600
_FEEDBACK_MAX_REQUESTS = 5
_feedback_hits: dict[str, deque[float]] = defaultdict(deque)


class FeedbackPayload(BaseModel):
    kind: str = "brand_request"
    target: str
    note: str = ""


def format_subscribers(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n // 1_000}K"
    return str(n)


@app.get("/health")
def health_check():
    return {"ok": True}


@app.get("/api/search")
def search_deals(q: str = Query(default=""), discounted: bool = Query(default=False)):
    matches, total = query_deals(q, only_discounted=discounted, limit=60)
    for d in matches:
        d["subs_label"] = format_subscribers(d["subscribers"])
    return {"deals": matches, "total": total}


def _check_feedback_rate_limit(client_ip: str) -> None:
    now = time.monotonic()
    hits = _feedback_hits[client_ip]
    while hits and now - hits[0] > _FEEDBACK_WINDOW_SECONDS:
        hits.popleft()
    if len(hits) >= _FEEDBACK_MAX_REQUESTS:
        raise HTTPException(
            status_code=429,
            detail="Too many submissions. Please try again in a few minutes.",
        )
    hits.append(now)


@app.post("/api/feedback")
def submit_feedback(payload: FeedbackPayload, request: Request):
    forwarded = request.headers.get("x-forwarded-for", "")
    client_ip = (forwarded.split(",")[0].strip() if forwarded else None) or (
        request.client.host if request.client else "unknown"
    )
    _check_feedback_rate_limit(client_ip)

    target = payload.target.strip()
    if not target:
        raise HTTPException(status_code=400, detail="Please enter a brand, creator, or deal link.")
    allowed_kinds = {"brand_request", "broken_deal", "other"}
    kind = payload.kind if payload.kind in allowed_kinds else "other"
    feedback_id = save_feedback(kind=kind, target=target, note=payload.note)
    return {"ok": True, "id": feedback_id}


def render_deal_row(d: dict) -> str:
    subs_label = format_subscribers(d["subscribers"])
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
        f'<div class="meta">creator: {html.escape(d["channel_title"])} ({html.escape(subs_label)} subs) | {html.escape(d["published_at"])}</div>'
        f'</li>'
    )


@app.get("/", response_class=HTMLResponse)
def index(q: str = Query(default=""), discounted: bool = Query(default=False)):
    matches, total = query_deals(q, only_discounted=discounted, limit=60)
    initial_rows = [render_deal_row(d) for d in matches]

    status_text = (
        f'{total} match(es) for "{html.escape(q)}"'
        if q.strip()
        else f"showing {len(matches)} of {total} indexed deals"
    )
    checked_attr = "checked" if discounted else ""

    quick_brands = get_top_brands(limit=8) or [
        "nordvpn.com", "surfshark.com", "incogni.com", "saily.com",
        "ground.news", "hostinger.com", "squarespace.com", "brilliant.org",
    ]
    quick_links = " ".join(
        f'<button type="button" class="quick-btn" data-q="{html.escape(b)}">{html.escape(b)}</button>'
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
    input[type="text"], select {{
      border: 1px solid #111111;
      background: #ffffff;
      color: #111111;
      font-family: inherit;
      font-size: 13px;
      padding: 7px 9px;
      outline: none;
    }}
    input[type="text"] {{
      flex: 1;
    }}
    input[type="text"]:focus, select:focus {{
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
    .quick-btn:hover, .quick-btn.active {{
      border-color: #111111;
      background: #111111;
      color: #f6f6ef;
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
    footer {{
      margin-top: 24px;
      padding-top: 12px;
      border-top: 1px solid #111111;
      font-size: 12px;
    }}
    summary {{
      cursor: pointer;
      font-weight: 700;
      color: #111111;
    }}
    .feedback-form {{
      margin-top: 10px;
      padding: 10px;
      border: 1px solid #111111;
      background: #efefe6;
      display: flex;
      flex-direction: column;
      gap: 6px;
    }}
    .feedback-row {{
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
    }}
    .feedback-msg {{
      font-size: 12px;
      color: #333333;
      min-height: 16px;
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
      <p class="subtitle">lookup for active youtube creator promo links &amp; discounts</p>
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

    <footer>
      <details>
        <summary>[+ suggest a brand or report an expired deal]</summary>
        <form class="feedback-form" id="feedbackForm">
          <div class="feedback-row">
            <select id="fbKind" aria-label="Feedback type">
              <option value="brand_request">suggest brand / creator</option>
              <option value="broken_deal">report expired / broken deal</option>
              <option value="other">other feedback</option>
            </select>
            <input type="text" id="fbTarget" placeholder="brand domain or video url (e.g. expressvpn.com)" required />
          </div>
          <div class="feedback-row">
            <input type="text" id="fbNote" placeholder="optional note (e.g. promo code or details)" />
            <button type="submit" class="btn">Submit</button>
          </div>
          <div class="feedback-msg" id="fbMsg"></div>
        </form>
      </details>
    </footer>
  </div>

  <script>
    const input = document.getElementById("q");
    const btn = document.getElementById("searchBtn");
    const discountedEl = document.getElementById("discountedOnly");
    const statusEl = document.getElementById("status");
    const resultsEl = document.getElementById("results");
    const fbForm = document.getElementById("feedbackForm");
    const fbKind = document.getElementById("fbKind");
    const fbTarget = document.getElementById("fbTarget");
    const fbNote = document.getElementById("fbNote");
    const fbMsg = document.getElementById("fbMsg");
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

    function updateActiveQuickBtn() {{
      const cur = input.value.trim().toLowerCase();
      document.querySelectorAll(".quick-btn").forEach(function(b) {{
        const target = (b.dataset.q || "").toLowerCase();
        const isAll = target === "" && cur === "" && !discountedEl.checked;
        const isMatch = target !== "" && cur === target;
        b.classList.toggle("active", isAll || isMatch);
      }});
    }}

    async function runSearch() {{
      const q = input.value.trim();
      const discounted = discountedEl.checked;
      updateActiveQuickBtn();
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
        const val = b.dataset.q || "";
        input.value = val;
        if (val === "") {{
          discountedEl.checked = false;
        }}
        runSearch();
      }});
    }});

    updateActiveQuickBtn();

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

    fbForm.addEventListener("submit", async function(e) {{
      e.preventDefault();
      fbMsg.textContent = "saving...";
      try {{
        const res = await fetch("/api/feedback", {{
          method: "POST",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify({{
            kind: fbKind.value,
            target: fbTarget.value,
            note: fbNote.value,
          }}),
        }});
        const data = await res.json();
        if (!res.ok) {{
          fbMsg.textContent = "error: " + (data.detail || "could not save");
          return;
        }}
        fbMsg.textContent = "saved (#" + data.id + "). thank you!";
        fbTarget.value = "";
        fbNote.value = "";
      }} catch (err) {{
        fbMsg.textContent = "error saving feedback.";
      }}
    }});
  </script>
</body>
</html>
"""


if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    reload_enabled = os.getenv("DEV_RELOAD", "0") == "1"
    uvicorn.run("website-test:app", host=host, port=port, reload=reload_enabled)
