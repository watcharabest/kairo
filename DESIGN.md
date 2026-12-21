# Kairo Design System (`DESIGN.md`)

Single source of truth for Kairo's Luxury Dual-Theme Bento UI across `/desk`, `/monitor`, `/picks`, and `/settings`.
Designed for private-wealth clarity on both iPhone mobile (`390px`) and desktop (`1440px`), guided strictly by `web-design-guidelines` and `emil-design-eng`.

---

## 1. Dual-Theme Surface & Token Architecture

Two calibrated palettes share one semantic CSS custom-property contract (`data-theme="dark"` default Obsidian, `data-theme="light"` Ivory & Champagne Gold). Pre-hydration script in `layout.tsx` reads `localStorage.getItem("kairo_theme_v1")` before first paint to guarantee zero flash.

### Theme 1 — Obsidian (Dark, Default)

| Role | Token | Hex / Value | Usage |
| :--- | :--- | :--- | :--- |
| Canvas Base | `--kairo-canvas` | `#09090B` | Page background, recessed input wells, chart canvas |
| Bento Card | `--kairo-card` | `#111114` | Primary Bento tiles, header bar, modals, ledger frames |
| Secondary Well | `--kairo-elevated` | `#18181B` | Gate cards, metric tiles, pill tracks, table headers |
| Hairline Border | `--kairo-border` | `#27272A` | Structural `1px` dividers (`#3F3F46` on desktop hover) |
| Primary Ink | `--kairo-text-primary` | `#FAFAFA` | Prices, headings, active labels |
| Secondary Ink | `--kairo-text-secondary` | `#A1A1AA` | Descriptions, table headers, secondary controls |
| Muted Ink | `--kairo-text-muted` | `#71717A` | Eyebrows, subtle timestamps, metadata |
| Champagne Gold | `--kairo-gold` | `#C8A45D` | Active nav indicator, Rank #1 accent rail, featured borders, focus rings |
| Positive / Live | `--kairo-positive` | `#10B981` | ACTIVE regime, TP, live market open, profit, PASS |
| Caution / Cash | `--kairo-caution` | `#F59E0B` | CASH regime, Wait gates, time-stop warning, EMA90 line |
| Critical / SL | `--kairo-negative` | `#F43F5E` | Stop-Loss, loss PnL, Kill Switch, REJECT |
| Info / Technical | `--kairo-info` | `#22D3EE` | EMA20 curve, active telemetry highlights |

### Theme 2 — Ivory & Champagne Gold (Light — Private Wealth Editorial)

Avoid harsh `#FFFFFF` canvas and garish `#FFD700` yellow. Built on warm alabaster paper, crisp ivory cards, stone hairlines, deep charcoal ink, and brushed antique gold accents with WCAG AA/AAA contrast.

| Role | Token | Hex / Value | Usage |
| :--- | :--- | :--- | :--- |
| Canvas Base | `--kairo-canvas` | `#F8F6F1` | Warm Alabaster page background |
| Bento Card | `--kairo-card` | `#FFFFFF` | Crisp Ivory elevated Bento cards with soft stone shadow |
| Secondary Well | `--kairo-elevated` | `#F2EFE9` | Soft Parchment inset wells, gate cards, table headers |
| Hairline Border | `--kairo-border` | `#E6E0D4` | Warm stone `1px` dividers (`#CFC6B4` on desktop hover) |
| Primary Ink | `--kairo-text-primary` | `#141311` | Deep Obsidian Charcoal primary ink |
| Secondary Ink | `--kairo-text-secondary` | `#57534E` | Warm Slate labels and descriptions |
| Muted Ink | `--kairo-text-muted` | `#6F6A61` | Accessible quiet metadata |
| Antique Gold | `--kairo-gold` | `#9E762A` | Borders, active nav, Rank #1 bar, focus rings, gold pills (`rgba(181,141,61,0.09)` wash) |
| Institutional Emerald | `--kairo-positive` | `#0F766E` | ACTIVE, profit, TP, PASS |
| Amber-Bronze | `--kairo-caution` | `#B45309` | CASH, Wait gates, caution |
| Muted Crimson | `--kairo-negative` | `#B91C1C` | Stop-Loss, loss PnL, Kill Switch |
| Deep Slate-Cyan | `--kairo-info` | `#0E7490` | EMA20 curve, technical telemetry |

---

## 2. Asymmetric Bento Grid (`/desk` Flagship)

12-column responsive CSS Grid (`lg:grid-cols-12`, stacking cleanly on `390px` mobile):

1. **Row 1 — Regime Hero (`7 cols`) | 2-Gate Matrix (`5 cols`)**:
   - Hero shows `CASH — HOLD USD` or `ACTIVE — BUY MODE` directive, rolling `@number-flow/react` `SPY` price + daily change, and lightweight pure-SVG `SpyTrendSparkline` (60 trading-day Close vs SMA-seeded EMA20 / EMA30 / EMA90 with pointer hover readout).
   - 2-Gate Matrix visualizes centered gauges for Gate 1 (`Close > EMA20`) and Gate 2 (`EMA30 > EMA90`), exact `$ / %` gap to flip `ACTIVE`, Macro Score (`0–18`), `ROC20`, Universe ratio, and Setups count.
2. **Row 2 — Active 1-Slot (`8 cols`) | Budget & Controls (`4 cols`)**:
   - When `OPEN`: live price, Unrealized Net PnL (`$ / % / R`), `PositionTrackBar` (`SL <--- Entry --- Live ---> TP`), 25-day progress rail, and 1-tap `Mark Sold / Close`.
   - When `FLAT`: strategy guardrails (`1 Slot Max`, `-2.0 ATR SL`, `+5.0 ATR TP`, `25 td`), slot budget input (`$184` default), quick preset pills, and 6% max risk cap preview.
3. **Row 3 — Ranked Conviction Board**:
   - Champagne gold left rail highlights Rank `#1`; desktop table + `390px` mobile cards (`min-h-[44px]` primary CTAs).
4. **Row 4 — Closed Desk Ledger**:
   - Aggregate Win Rate and Net PnL pills plus responsive card/table history.

---

## 3. Live Market Stream Policy (Zero Railway Wakeups)

- Server-side Next.js route `/api/market/live-quotes` fetches US quotes directly from Finnhub `/api/v1/quote` using server-only `FINNHUB_API_KEY` (never exposed via `NEXT_PUBLIC_`, sliding-window limited to 45 req/min, 9s quote cache) with graceful fallback to Supabase scan snapshots.
- 60D `SPY` trend series is fetched server-side from Yahoo Finance chart v8 (`1y` daily closes cached 20 min) with SMA-seeded EMA20/EMA30/EMA90 matching `backend/app/engine/rules/ema_pullback.py::compute_ema`.
- Client polling (`10s`) runs strictly when US Eastern session is `PRE_MARKET`, `REGULAR`, or `AFTER_HOURS` (NYSE holiday-aware) AND `document.visibilityState === "visible"`. When `CLOSED`, polling pauses and displays `MARKET CLOSED — LAST SESSION` with truthful last close values.

---

## 4. Typography & Numeric Discipline

- **Sans-serif (`--font-sans`)**: `IBM_Plex_Sans_Thai` for page headings, directives, and copy (`text-balance` on H1).
- **Monospace (`--font-mono`)**: `JetBrains_Mono` for tickers, prices, `%`, `R`, dates, and status badges.
- **`tabular-nums`**: Mandatory on all dynamic or column-aligned numbers.
- **`translate="no"`**: Required on ticker symbols, brand marks, version tags, and engine codes.
- **Ellipses**: Use typographic `…` in loading states and placeholders.

---

## 5. Tactile Motion & Accessibility

- GPU-composited properties only (`transform`, `opacity`); never `transition: all`.
- Explicit transition durations (`150–180ms` controls, `160–180ms` modal enter/exit with `scale(0.95) -> 1`, `500ms` directional quote tick flash).
- Tactile press feedback (`active:scale-[0.97]`) on interactive buttons and desktop hover effects gated behind `@media (hover: hover) and (pointer: fine)`.
- Full `@media (prefers-reduced-motion: reduce)` and `MotionConfig reducedMotion="user"` compliance.
- `focus-visible:ring-2 focus-visible:ring-kairo-gold` on interactive controls; `overscroll-behavior: contain` inside modals; `min-h-[44px]` tap targets on mobile primary actions.

---

## 6. Zero-Emoji Policy

- Strictly zero Unicode emojis anywhere in UI copy, code, charts, logs, LINE alerts, documentation, or commits.
- Use `lucide-react` outline icons or crisp custom inline SVGs (`currentColor`) only.

---

## 7. Operations Floor (`/monitor`) Dual-Theme & Performance Rules (v0.9.3)

- **Ivory & Champagne Gold Architectural Floorplan (`light`)**: Warm ivory drafting floor (`#FAF7F0`), `#EAE2D3` 24px grid, `#F5F0E4` Operations Zone, `#F1E9DA` Governance Suite with brushed antique-gold glass partition (`#9E762A`), crisp white/parchment workstation pads with high-contrast recessed dark displays, and zero hardcoded dark wrapper backgrounds.
- **Living 4-State Telemetry Machine**: `NIGHT_WATCH` (closed US hours), `CASH_DEFENSE` (SPY Gate 2 locked with visible barrier between `02 -> 03`), `LIVE_PATROL` / `SCAN_BURST` (funnel-weighted flow + Committee Bull/Bear debate), and `LIVE_POSITION_GUARD` (`08 RISK & ORDER` live SL-to-TP bar).
- **Battery & Zero-Wakeup Discipline**: `requestAnimationFrame` and callout timers pause automatically on `document.visibilityState === "hidden"`, offscreen via `IntersectionObserver`, and under `prefers-reduced-motion: reduce`. `PATROL REPLAY` runs 100% client-side with zero Railway requests.
