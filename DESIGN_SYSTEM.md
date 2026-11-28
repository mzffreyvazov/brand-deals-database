# Retro Barebone Design System

A lightweight, high-density, zero-bloat UI system inspired by early-web directories, terminal indexes, and classic plain-HTML utilities (e.g., Hacker News, Craigslist, Pinboard).

---

## 1. Core Principles

- **Content over chrome**: No decorative cards, gradients, shadows, blur, or animations. Borders and whitespace do all the structural work.
- **Zero radius**: Every element uses `border-radius: 0` (`* { box-sizing: border-box; border-radius: 0; }`).
- **Information density**: Each row exposes brand, discount, promo code, title, snippet, creator, and action links without requiring modals or clicks to expand.
- **Monospace clarity**: One uniform monospace stack aligns numbers, dates, codes, and tags cleanly.
- **Fast & accessible**: High contrast (`#111111` ink on `#f6f6ef` paper), native form controls, and classic underlined links (`:visited` state preserved).

---

## 2. Color Tokens

| Token | Hex | Usage |
| :--- | :--- | :--- |
| **Paper (Background)** | `#f6f6ef` | Page canvas |
| **Surface (Input / Hover)** | `#ffffff` / `#fffff8` | Search input, focused input |
| **Row Hover / Tag Base** | `#efefe6` / `#efefe7` | Subtle hover highlight, quick-filter chips |
| **Button Fill** | `#e4e4da` | Default button background (inverts to `#111111` on hover) |
| **Ink (Primary Text)** | `#111111` / `#000000` | Headings, body text, 1px borders, brand names |
| **Ink (Secondary)** | `#222222` / `#444444` | Video titles, offer snippets |
| **Muted Text** | `#555555` / `#666666` | Subtitle, status count, creator metadata, muted tags |
| **Rule (Subtle)** | `#c9c9be` / `#b9b9ad` | Section dividers, dashed row separators |
| **Highlight (Deal Tag)** | `#fff3a8` | Extracted discount badge (`1px solid #111111` border) |
| **Inverted (Promo Code)** | `#111111` bg / `#f6f6ef` text | Clickable promo code badge (`#333333` on hover) |
| **Link / Visited** | `#0033aa` / `#551a8b` | Action links (`[deal link]`, `[watch video]`) |

---

## 3. Typography

- **Font Stack**:
  ```css
  font-family: ui-monospace, "Cascadia Mono", "Consolas", "Courier New", monospace;
  ```
- **Scale**:
  - **Page Title (`h1`)**: `18px`, `font-weight: 700`, `text-transform: uppercase`, `letter-spacing: 0.5px`
  - **Body / Inputs / Brand**: `13px`, `line-height: 1.45`
  - **Subtitle / Controls / Snippet / Actions**: `12px`
  - **Tags / Quick Chips / Metadata**: `11px`

---

## 4. Layout & Spacing

- **Container (`.wrap`)**: Centered single column, `max-width: 820px`, `padding: 20px 16px 48px`.
- **Header**: Separated from content by a `2px solid #111111` bottom border.
- **Search & Controls**:
  - `.search-row`: Flex row (`gap: 6px`) pairing a full-width `1px solid #111111` input with a sharp `[ Search ]` button.
  - `.controls`: Inline bar below search containing quick brand filter chips on the left and the `only known discount/code` checkbox toggle on the right, separated by `1px solid #c9c9be`.
- **Results List (`ol.deal-list`)**:
  - Top rule: `1px solid #111111`.
  - Each item (`li.deal-row`): `padding: 10px 4px`, `border-bottom: 1px dashed #b9b9ad`.

---

## 5. Components

### Tags & Badges (`.tag`)
Shared base: `1px solid #111111`, `padding: 1px 6px`, `font-size: 11px`, `line-height: 1.35`.
- **Discount Badge (`.tag-deal`)**: `#fff3a8` background, bold `#111111` text. Used when a concrete discount (e.g., `68% off + 3 extra months`, `4 months free`) is extracted.
- **Promo Code Button (`.tag-code`)**: Inverted `#111111` background with `#f6f6ef` text. Clicking copies the code to the clipboard and temporarily shows `COPIED: <CODE>`.
- **Muted Fallback Tag (`.tag-muted`)**: Transparent background, `#b5b5a8` border, `#666666` text (`offer in link/video`).

### Action Links (`a.action-link`)
- Bracketed text labels (`[deal link]`, `[watch video]`) right-aligned on desktop (`margin-left: auto`) and wrapped cleanly below on viewports `<= 600px`.
- Hover swaps foreground/background to `#ffffff` on `#0033aa` with no underline.

### Deal Row Anatomy
1. **Top line (`.row-top`)**: `brand` + `discount badge` + optional `promo code` + right-aligned `action links`
2. **Title (`.title`)**: Video title
3. **Snippet (`.snippet`, optional)**: Prefixed with `> ` showing the relevant sponsor sentence from the video description
4. **Meta (`.meta`)**: `creator: <channel> (<subs>) | <YYYY-MM-DD>`

---

## 6. Interaction Behavior

- **Live Search**: Debounced (`120ms`) on input, immediate on `Enter` or `Search` click, with `AbortController` to prevent out-of-order stale results.
- **URL Sync**: Updates query parameters (`/?q=...&discounted=true`) via `history.replaceState` so searches are bookmarkable and reload-safe.
- **Responsive Breakpoint (`@media (max-width: 600px)`)**: Action links drop to their own full-width line (`margin-left: 0; width: 100%;`) so badges and links never collide on narrow screens.
