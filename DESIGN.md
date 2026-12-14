# Kairo Design System (`DESIGN.md`)

Single source of truth for Kairo's Dark Terminal UI across `/monitor`, `/picks`, and `/settings`.
Designed for 24/7 autonomous quantitative operations on both iPhone mobile (`390px`) and desktop (`1440px`).

---

## 1. Surface Ladder

Strict 3-step dark obsidian hierarchy separated by crisp `1px` hairlines (`#27272A`). Never use heavy drop shadows or glossy glassmorphism to create depth.

| Layer | Token | Hex | Usage |
| :--- | :--- | :--- | :--- |
| Canvas Base | `--kairo-canvas` | `#09090B` | Page background, recessed chart canvas, terminal code blocks, live price inset wells |
| Elevated Panel | `--kairo-card` | `#111114` | Primary cards, CommandBar, PixelWarRoom frame, AgentInspectorDrawer, Settings sections |
| Recessed Well | `--kairo-elevated` | `#18181B` | Secondary buttons, filter tracks, stat tiles, inactive pill backgrounds, hover fills |
| Hairline Border | `--kairo-border` | `#27272A` | Structural dividers, 1px card frames, grid separators (`#3F3F46` on active hover) |

---

## 2. Semantic Signal Palette

Color is reserved strictly for operational meaning. Neutral chrome stays zinc (`#FAFAFA`, `#A1A1AA`, `#71717A`).

| Signal | Token | Hex | Meaning |
| :--- | :--- | :--- | :--- |
| Positive / Live | `--kairo-positive` | `#10B981` | PASS, BULL regime, Take-Profit (TP), IN_ZONE, WS LIVE, positive SHAP contribution, Risk OK |
| Info / Technical | `--kairo-info` | `#22D3EE` | EMA20 overlay, Next Patrol countdown, active selection, cached indicator, Entry High |
| Caution / Patrol | `--kairo-caution` | `#F59E0B` | EMA50 overlay, WAIT_PULLBACK, upcoming earnings (>5d), Entry Low, Replay mode, Syncing |
| Critical / Block | `--kairo-negative` | `#F43F5E` | REJECT, BEAR regime, Stop-Loss (SL), INVALIDATED, EARNINGS BLACKOUT (<=5d), Kill Switch, negative SHAP |

---

## 3. Typography & Numeric Discipline

- **Sans-serif (`--font-sans`)**: Page titles, card section labels, descriptions, and readable prose.
- **Monospace (`--font-mono`)**: ALL tickers, prices, percentages, R:R ratios, countdown timers, UTC/BKK clocks, formulas, SHAP scores, timestamps, and status badges.
- **Tabular Numerals (`tabular-nums` / `font-variant-numeric: tabular-nums`)**: Mandatory on every dynamic or aligned numeric readout so live WebSocket ticks and countdowns never jitter horizontally.
- **Hierarchy**:
  - Page H1: `18px` (`text-lg`), `font-semibold`, `tracking-tight`, `#FAFAFA`
  - Section Label: `10px`, `font-mono`, `font-semibold`, `uppercase`, `tracking-[0.12em]`, `#71717A` or `#A1A1AA`
  - Primary Metric: `14px` (`text-sm`), `font-mono`, `font-bold`, `tabular-nums`

---

## 4. Zero-Emoji Policy

- **Strictly forbidden**: Zero Unicode emojis anywhere in UI components, charts, badges, buttons, tooltips, logs, LINE alerts, or Ken Brief clipboard packets.
- **Icons**: Use crisp custom inline SVG icons (`1.4-1.75` stroke width, `currentColor`) or `lucide-react` outline icons only.

---

## 5. Motion Restraint

- Fast, mechanical state transitions (`150ms` color/border transitions, `active:translate-y-px` tactile button press).
- Live WebSocket tick flashes (`kairo-tick-up` / `kairo-tick-down`, `650ms`) and status heartbeat (`kairo-heartbeat`) only on live operational indicators.
- Respect `@media (prefers-reduced-motion: reduce)` globally by disabling non-essential animations.

---

## 6. Mobile (`390px`) & Desktop (`1440px`) Layout Rules

- **Zero Horizontal Overflow**: `overflow-x: hidden` on document root; every flex/grid child uses `min-w-0` and `truncate` / `break-words` where needed.
- **Touch Targets**: All primary action buttons (Approve, Reject, Copy Brief, Chart Toggle, Dispatch Patrol, Patrol Replay, Kill Switch, Bottom Nav tabs) must have a minimum `40px` (`min-h-[40px]`) tap height on mobile.
- **Safe Area**: Mobile bottom navigation bar respects `env(safe-area-inset-bottom)` and `<main>` reserves `pb-24` clearance on mobile.
- **2-Second Scan Rule (`/picks`)**: Ticker, Live Price, Live Status badge, and Distance to Entry are anchored at the top of every card before secondary metadata.
- **Lazy Charts**: TradingView Lightweight Charts v5 (`PickCandleChart`) expands on demand via the `CHART` toggle (`220px` height on mobile, `260px` on desktop) to avoid spamming candle requests on initial load.
