import re
from typing import Optional

URL_RE = re.compile(r"https?://[^\s<>\"')\]}]+", re.IGNORECASE)

STOP_CODES = {
    "AT", "TO", "FOR", "AND", "THE", "OFF", "GET", "HERE", "LINK", "FREE",
    "WITH", "THIS", "THAT", "YOUR", "FROM", "SAVE", "DEAL", "CODE", "USE",
    "HTTP", "HTTPS", "COM", "ORG", "NET", "YOU", "ALL", "NOW", "NEW", "OFFER",
    "TRIAL", "PLAN", "PLANS", "ANNUAL", "MONTH", "MONTHS", "YEAR", "YEARS",
    "DISCOUNT", "PROMO", "COUPON", "CLICK", "BELOW", "DESCRIPTION",
}

PROMO_CODE_RE = re.compile(
    r"(?:promo\s*code|coupon\s*code|discount\s*code|offer\s*code|referral\s*code|"
    r"use\s+code|with\s+code|enter\s+code|code)\s*[:=\-]?\s*[\"'\[\(]?([A-Za-z0-9][A-Za-z0-9_-]{2,24})[\"'\)\]]?",
    re.IGNORECASE,
)

# Patterns ordered by specificity for discount offers
PERCENT_PLUS_MONTHS_RE = re.compile(
    r"(?:up\s+to\s+)?\d{1,2}%\s*(?:off|discount|rabatt|descuento|réduction|sconto|korting)"
    r"(?:\s*(?:\+|plus|and|&)\s*\d+\s*(?:extra|additional|bonus|free)?\s*(?:months?|mos?|weeks?|days?)(?:\s*(?:free|extra))?)?",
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
    r"|\b\d+\s*(?:months?|mos?|weeks?|days?)\s*(?:free|for\s+free|gratis|kostenlos|gratuits?|offerts?)"
    r"|\b\d+\s*(?:Gratismonate|monate\s+(?:gratis|kostenlos)|meses\s+gratis|mois\s+(?:gratuits?|offerts?))",
    re.IGNORECASE,
)

CURRENCY_OFF_RE = re.compile(
    r"(?:up\s+to\s+|get\s+|save\s+)?[$€£]\s*\d+(?:[.,]\d+)?\s*(?:off|credit|bonus|back|discount)\b"
    r"|\b[$€£]\s*1\s*/\s*month(?:\s+for\s+\d+\s+months?)?",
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


def _find_sponsor_block(description: str, brand_stem: str) -> str:
    """Return the local paragraph/lines around the brand mention in a description."""
    if not description:
        return ""

    domain = brand_stem.rstrip("/").lower()
    brand_name = domain.split(".")[0]
    lines = description.splitlines()

    matched_indices = []
    for idx, line in enumerate(lines):
        low = line.lower()
        if domain in low or (len(brand_name) >= 4 and brand_name in low):
            matched_indices.append(idx)

    if not matched_indices:
        return ""

    # Prefer a line that actually contains the full domain or URL
    anchor = matched_indices[0]
    for idx in matched_indices:
        if domain in lines[idx].lower():
            anchor = idx
            break

    # Collect contiguous block around anchor (up to 2 lines before, 2 lines after, stopping at blank lines)
    start = anchor
    while start > 0 and anchor - start < 2 and lines[start - 1].strip():
        start -= 1

    end = anchor
    while end + 1 < len(lines) and end - anchor < 2 and lines[end + 1].strip():
        end += 1

    # If the anchor line itself only had the URL, check one line above even across a blank line
    block_lines = [l.strip() for l in lines[start : end + 1] if l.strip()]
    block = " ".join(block_lines)
    if len(block_lines) == 1 and URL_RE.fullmatch(block_lines[0]) and start > 0:
        prev = start - 1
        while prev >= 0 and not lines[prev].strip() and start - prev <= 2:
            prev -= 1
        if prev >= 0 and lines[prev].strip():
            block = lines[prev].strip() + " " + block

    return block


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
        if candidate.upper() in STOP_CODES:
            continue
        if len(candidate) < 3:
            continue
        # Avoid matching ordinary lowercase English words unless explicitly uppercase/mixed with digits
        if candidate.islower() and len(candidate) < 5:
            continue
        return candidate
    return ""


def _extract_discount_phrases(block: str) -> str:
    # Strip URLs first so path slugs like /4monthsfree or tracking params don't pollute regexes,
    # unless nothing else matches.
    text_no_urls = URL_RE.sub(" ", block)
    found: list[str] = []

    def add_match(val: str):
        cleaned = _normalize_whitespace(val).strip(".,;:!?-+")
        if not cleaned:
            return
        low = cleaned.lower()
        for existing in found:
            if low in existing.lower() or existing.lower() in low:
                if len(cleaned) > len(existing):
                    found[found.index(existing)] = cleaned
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

    # Keep at most 2 concise clauses joined cleanly
    return " + ".join(found[:2])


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

    sponsor_url = _extract_sponsor_url(block, brand_stem)
    promo_code = _extract_promo_code(block)
    discount = _extract_discount_phrases(block)

    # Create a readable snippet without huge UTM query strings
    snippet = re.sub(r"\?[^\s]+", "", block)
    snippet = _normalize_whitespace(snippet)
    if len(snippet) > 220:
        snippet = snippet[:217].rstrip() + "..."

    return {
        "sponsor_url": sponsor_url,
        "discount": discount,
        "promo_code": promo_code,
        "offer_snippet": snippet,
    }
