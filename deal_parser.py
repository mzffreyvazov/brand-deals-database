import re
from typing import Optional
from urllib.parse import urlparse

URL_RE = re.compile(r"https?://[^\s<>\"')\]}]+", re.IGNORECASE)

STOP_CODES = {
    "AT", "TO", "FOR", "AND", "THE", "OFF", "GET", "HERE", "LINK", "FREE",
    "WITH", "THIS", "THAT", "YOUR", "FROM", "SAVE", "DEAL", "CODE", "USE",
    "HTTP", "HTTPS", "COM", "ORG", "NET", "YOU", "ALL", "NOW", "NEW", "OFFER",
    "TRIAL", "PLAN", "PLANS", "ANNUAL", "MONTH", "MONTHS", "YEAR", "YEARS",
    "DISCOUNT", "PROMO", "COUPON", "CLICK", "BELOW", "DESCRIPTION",
}

NON_SPONSOR_DOMAINS = {
    "youtube.com", "youtu.be", "twitter.com", "x.com", "instagram.com",
    "tiktok.com", "facebook.com", "fb.com", "twitch.tv", "discord.gg",
    "discord.com", "patreon.com", "ko-fi.com", "buymeacoffee.com",
    "linkedin.com", "reddit.com", "github.com", "spotify.com",
    "music.apple.com", "podcasts.apple.com", "open.spotify.com",
    "amzn.to", "amazon.com", "bit.ly", "linktr.ee", "beacons.ai",
    "t.me", "wa.me", "en.wikipedia.org", "wikipedia.org",
}

SPONSOR_SIGNAL_RE = re.compile(
    r"(?:sponsor(?:ed)?|promo\s*code|coupon|discount|%\s*off|months?\s+(?:free|extra)|"
    r"extra\s+months?|free\s+trial|rabatt|descuento|réduction|use\s+code|with\s+code|"
    r"special\s+offer|exclusive\s+(?:deal|offer))",
    re.IGNORECASE,
)

PROMO_CODE_RE = re.compile(
    r"(?:promo\s*code|coupon\s*code|discount\s*code|offer\s*code|referral\s*code|"
    r"use\s+code|with\s+code|enter\s+code|code)\s*[:=\-]?\s*[\"'\[\(]?([A-Za-z0-9][A-Za-z0-9_-]{2,24})[\"'\)\]]?",
    re.IGNORECASE,
)

PERCENT_PLUS_MONTHS_RE = re.compile(
    r"(?:up\s+to\s+)?\d{1,2}%\s*(?:off|discount|rabatt|descuento|réduction|sconto|korting)"
    r"(?:\s*(?:\+|plus|and|&)\s*\d+\s*(?:extra|additional|bonus|free)?\s*(?:months?|mos?|weeks?|days?)"
    r"(?:\s*(?:free|extra|additional|bonus))?)?",
    re.IGNORECASE,
)

PERCENT_GENERIC_RE = re.compile(
    r"(?:get|save|enjoy|take|receive|grab|up\s+to)?\s*\d{1,2}%\s*"
    r"(?:off\b|discount\b|rabatt\b|auf\b|de\s+descuento\b|descuento\b|de\s+réduction\b|réduction\b|sconto\b|korting\b|छूट)",
    re.IGNORECASE,
)

SAVE_PERCENT_RE = re.compile(
    r"(?:save|discount\s+of|rabatt\s+von)\s+(?:up\s+to\s+)?\d{1,2}%",
    re.IGNORECASE,
)

EXTRA_TIME_RE = re.compile(
    r"\b\d+\s*(?:extra|additional|bonus)\s*(?:months?|mos?|weeks?|days?)(?:\s*(?:free|for\s+free))?"
    r"|\b\d+\s*(?:months?|mos?|weeks?|days?)\s*(?:free|for\s+free|extra|additional|bonus|gratis|kostenlos|gratuits?|offerts?)"
    r"|\b\d+\s*(?:Gratismonate|monate\s+(?:gratis|kostenlos)|meses\s+gratis|mois\s+(?:gratuits?|offerts?))",
    re.IGNORECASE,
)

CURRENCY_OFF_RE = re.compile(
    r"(?:up\s+to\s+|get\s+|save\s+)?[$€£]\s*\d+(?:[.,]\d+)?\s*(?:off|credit|bonus|back|discount)\b"
    r"|[$€£]\s*1\s*/\s*month(?:\s+for\s+\d+\s+months?)?",
    re.IGNORECASE,
)

FREE_TRIAL_RE = re.compile(
    r"\b\d+[-\s]+(?:day|month|week)\s+free\s+trial\b"
    r"|\bfree\s+\d+[-\s]+(?:day|month|week)\s+trial\b"
    r"|\bfree\s+trial\b",
    re.IGNORECASE,
)

FIRST_MONTH_FREE_RE = re.compile(
    r"\bfirst\s+(?:\d+\s+)?(?:month|months|week|weeks|audiobook|book)\s+free\b"
    r"|\bfree\s+(?:audiobook|e-?sim|data)\b",
    re.IGNORECASE,
)


def extract_video_id(video_url: str) -> str:
    if "v=" in video_url:
        return video_url.split("v=", 1)[1].split("&", 1)[0]
    return video_url.rstrip("/").rsplit("/", 1)[-1]


def _normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def normalize_domain(url: str) -> str:
    host = urlparse(url).netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def _collect_line_block(lines: list[str], anchor: int, max_before: int = 2, max_after: int = 3) -> str:
    start = anchor
    while start > 0 and anchor - start < max_before and lines[start - 1].strip():
        start -= 1

    end = anchor
    while end + 1 < len(lines) and end - anchor < max_after and lines[end + 1].strip():
        end += 1

    block_lines = [line.strip() for line in lines[start : end + 1] if line.strip()]
    block = " ".join(block_lines)

    # If the anchor line is just a bare URL, check up to 2 lines above across a blank line
    if len(block_lines) == 1 and URL_RE.fullmatch(block_lines[0]) and start > 0:
        prev = start - 1
        while prev >= 0 and not lines[prev].strip() and start - prev <= 2:
            prev -= 1
        if prev >= 0 and lines[prev].strip():
            block = lines[prev].strip() + " " + block

    return block


def _find_sponsor_block(description: str, brand_stem: str) -> str:
    """Return the local paragraph/lines around the brand mention in a description."""
    if not description:
        return ""

    domain = brand_stem.rstrip("/").lower()
    brand_name = domain.split(".")[0]
    lines = description.splitlines()

    # First pass: strict match on full domain (prevents "ground" matching "cremation ground")
    for idx, line in enumerate(lines):
        if domain in line.lower():
            return _collect_line_block(lines, idx)

    # Second pass: brand name only if accompanied by sponsor/discount/URL signal
    if len(brand_name) >= 4:
        brand_word_re = re.compile(r"\b" + re.escape(brand_name) + r"\b", re.IGNORECASE)
        for idx, line in enumerate(lines):
            if brand_word_re.search(line):
                candidate = _collect_line_block(lines, idx)
                if SPONSOR_SIGNAL_RE.search(candidate) or URL_RE.search(candidate):
                    return candidate

    return ""


def _extract_sponsor_url(block: str, brand_stem: str) -> str:
    domain = brand_stem.rstrip("/").lower()
    for match in URL_RE.finditer(block):
        url = match.group(0).rstrip(".,;:!?)\"'")
        if domain in url.lower():
            return url

    bare_re = re.compile(
        r"(?:https?://)?(?:www\.)?" + re.escape(domain) + r"/[^\s<>\"')\]}]+",
        re.IGNORECASE,
    )
    m = bare_re.search(block)
    if m:
        url = m.group(0).rstrip(".,;:!?)\"'")
        if not url.lower().startswith("http"):
            url = "https://" + url
        return url
    return ""


def _extract_promo_code(block: str) -> str:
    for m in PROMO_CODE_RE.finditer(block):
        candidate = m.group(1).strip()
        if candidate.upper() in STOP_CODES or len(candidate) < 3:
            continue
        if candidate.islower() and len(candidate) < 5:
            continue
        return candidate
    return ""


def _extract_discount_phrases(block: str) -> str:
    text_no_urls = URL_RE.sub(" ", block)
    found: list[str] = []

    def add_match(val: str):
        cleaned = _normalize_whitespace(val).strip(".,;:!?-+")
        if not cleaned:
            return
        low = cleaned.lower()
        for idx, existing in enumerate(found):
            if low in existing.lower():
                return
            if existing.lower() in low:
                found[idx] = cleaned
                return
        found.append(cleaned)

    for pattern in (
        PERCENT_PLUS_MONTHS_RE,
        PERCENT_GENERIC_RE,
        SAVE_PERCENT_RE,
        EXTRA_TIME_RE,
        CURRENCY_OFF_RE,
        FIRST_MONTH_FREE_RE,
        FREE_TRIAL_RE,
    ):
        for m in pattern.finditer(text_no_urls):
            add_match(m.group(0))

    if not found:
        return ""
    return " + ".join(found[:2])


def _clean_snippet(block: str) -> str:
    snippet = re.sub(r"\?[^\s]+", "", block)
    snippet = _normalize_whitespace(snippet)
    if len(snippet) > 260:
        snippet = snippet[:257].rstrip() + "..."
    return snippet


def extract_deal_details(description: str, brand_stem: str) -> dict[str, Optional[str]]:
    """
    Extract sponsor_url, discount, promo_code, and offer_snippet from a YouTube
    video description anchored around brand_stem.
    """
    block = _find_sponsor_block(description, brand_stem)
    if not block:
        return {
            "sponsor_url": "",
            "discount": "",
            "promo_code": "",
            "offer_snippet": "",
        }

    return {
        "sponsor_url": _extract_sponsor_url(block, brand_stem),
        "discount": _extract_discount_phrases(block),
        "promo_code": _extract_promo_code(block),
        "offer_snippet": _clean_snippet(block),
    }


def discover_sponsor_deals_in_description(
    description: str,
    known_domains: Optional[set[str]] = None,
) -> list[dict[str, str]]:
    """
    Scan a full video description to discover ANY brand sponsor deals (both known
    seed domains and newly discovered sponsor domains) based on sponsor/discount signals.
    """
    if not description:
        return []

    known = {d.rstrip("/").lower() for d in (known_domains or set())}
    lines = description.splitlines()
    discovered: list[dict[str, str]] = []
    seen_domains: set[str] = set()

    for idx, line in enumerate(lines):
        for match in URL_RE.finditer(line):
            url = match.group(0).rstrip(".,;:!?)\"'")
            domain = normalize_domain(url)
            if not domain or "." not in domain or domain in seen_domains:
                continue
            if any(domain == ns or domain.endswith("." + ns) for ns in NON_SPONSOR_DOMAINS):
                continue

            block = _collect_line_block(lines, idx)
            discount = _extract_discount_phrases(block)
            promo_code = _extract_promo_code(block)
            has_sponsor_signal = bool(SPONSOR_SIGNAL_RE.search(block))

            # Accept if it is a known sponsor domain OR has explicit sponsor/discount/code signals
            if domain in known or discount or promo_code or has_sponsor_signal:
                seen_domains.add(domain)
                discovered.append({
                    "brand_domain": domain,
                    "sponsor_url": url,
                    "discount": discount,
                    "promo_code": promo_code,
                    "offer_snippet": _clean_snippet(block),
                })

    return discovered
