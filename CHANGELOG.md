# Changelog

All notable changes to Kairo are documented in this file.

## [1.2.0] - 2026-12-29

LINE Trade Lifecycle Alerts, Clipboard Actions & Confirm Receipt release (OB-13): closes the Dime! mobile execution loop with 1-tap LINE Clipboard Actions, `/desk` deep-link pre-open, Entry Confirmed receipts, color-coded Exit Trigger Flex cards, and Position Closed receipts while preserving all locked trading math and CASH safety invariants.

### LINE Flex Lifecycle Cards & Fail-Open Dispatch
- Upgraded `build_trade_plan_flex()` in `backend/app/services/line_flex.py` to link directly to `/desk?symbol=<SYM>&action=confirm` ("Open Desk to Confirm") and added native LINE Messaging API Clipboard Action buttons (`type="clipboard"`, `clipboardText=...`) for 1-tap copy of Ticker, Stop-Loss, and Target prices directly into Dime! (zero emojis, dark obsidian `#09090B` styling).
- Added `build_entry_confirmed_flex()`, `build_exit_trigger_flex()`, and `build_position_closed_flex()` in `backend/app/services/line_flex.py` for complete trade lifecycle coverage (Actual Entry, Shares & Notional, `-2.0 ATR` SL / `+5.0 ATR` TP with 1-tap Copy SL / Copy TP buttons, 25td Time-Stop date, color-coded `TP_HIT`/`SL_HIT`/`TIME_STOP_25TD` triggers with estimated PnL/R, and realized PnL + hold days receipt).
- Added fail-open `dispatch_entry_confirmed_line_alert()`, `dispatch_exit_trigger_line_alert()`, and `dispatch_position_closed_line_alert()` in `backend/app/services/line_client.py` with CASH/radar-only BUY alert guard (`skipped_cash_regime`) and `kairo_notification_logs` audit logging.
- Wired automatic fail-open LINE receipt dispatch into `confirm_us_desk_entry()`, `close_us_desk_position()`, and `check_us_desk_exits()` (upgrading exit triggers to Flex cards with idempotent `exit_alert_sent_at` dedupe) in `backend/app/services/us_desk_service.py` and `backend/app/routers/us_desk.py` (`0` bytes diff in `backend/app/engine/`).
- Added idempotent Supabase migration `supabase/migrations/017_kairo_v120_line_lifecycle_logs.sql` supporting US Desk lifecycle audit rows in `kairo_notification_logs`.

### /desk Query-Param Deep Links & Version Alignment
- Added `/desk?symbol=<SYM>&action=confirm` (and `action=close`) deep-link handling in `frontend/src/app/desk/page.tsx` to scroll/highlight the target candidate and pre-open `ConfirmFillModal` only when actionable and 1-slot is free (respecting CASH watchlist-only and 1-slot lock safety).
- Bumped single-source release version to `1.2.0` across backend, frontend, and tests.

## [1.1.1] - 2026-12-28

Polish patch for `v1.1.0` Living Minds (`/office` & `/settings`):
- Added word-boundary reflection snippet truncation (`truncateAtWordBoundary`) for `POST /api/office/chat` deterministic offline/template replies so snippets never cut mid-word.
- Fixed `AgentInspectorDrawer` close (`X`) button clipping by constraining drawer width (`max-w-full overflow-x-hidden`) and adding `min-w-0 flex-1` + truncation on header title/role elements.
- Protected `COFFEE_BAR_RECT` (including `"ESPRESSO BAR"` counter label) and `STATUS_BOARD_RECT` from Lounge speech bubble overlaps in `officeEngine.ts`.
- Updated stale `/settings` Risk Gatekeeper card copy to remove legacy `SHORT` geometry text and align with Spot LONG `2.5R (-2/+5 ATR) · 6% Risk Cap`.
- Refined Gatekeeper fallback thought copy in both `livingMinds.ts` and `run_office_roundtable.py` to report Gate 1 (`Close > EMA20`) and Gate 2 (`EMA30 > EMA90`) states dynamically.
- Bumped single-source release version to `1.1.1`.

## [1.1.0] - 2026-12-28

Kairo v1.1.0 Living Minds release (OB-11): gives `/office` autonomous personas, Mistake Lab reflection memory, organic goal-driven floor movement, a scheduled GitHub Actions roundtable (Flash Lite only, 0 Railway RAM), and an optional on-demand 1:1 persona chat inside `AgentInspectorDrawer` while maintaining strict separation from the locked trading engine.

### Living Minds Schema, Scheduled Roundtable & Free-Tier Routing
- Added idempotent Supabase migration `supabase/migrations/016_kairo_v110_living_minds.sql` creating `kairo_agent_personas` (8 seeded personas), `kairo_agent_reflections` (20 real US Mistake Lab lessons distributed across all 8 agents with importance/recency scoring), and `kairo_office_roundtable` (baseline 8 thoughts + 3 debates), all with RLS read-only SELECT policies and Realtime publication.
- Added `gemini_office_models` and `office_llm_min_interval_sec` in `backend/app/core/config.py` with `resolved_gemini_office_models` strictly enforcing `gemini-3.5-flash-lite` -> `gemini-3.1-flash-lite` (blocking 20-RPD models).
- Added `backend/scripts/run_office_roundtable.py`, `backend/scripts/requirements-roundtable.txt`, and `.github/workflows/kairo-office-roundtable.yml` (20:30 ICT / 22:00 ICT weekday crons + NYSE holiday guard) with >= 4.5s pacing and fail-open deterministic templates.

### Organic /office Floor, Bubble Polish & 1:1 Chat
- Removed rigid dashed conveyor/sequence floor lines in `frontend/src/components/office/officeEngine.ts` and added organic goal-driven movement (`WALKING_TO_BOARD`, `CHECKING_BOARD`, `WALKING_PEER_VISIT`, `DEBATING_PEER`, `WANDERING`) replaying persisted roundtable thoughts and peer debates with 0 live API calls.
- Fixed v1.0.0 speech bubble polish: eliminated 3 identical `STANDBY | FCD 4.50%` bubbles on initial load via deduplication and distinct role bubbles, and kept active bubbles clear of all 8 character sprites with a 3px speaker tick.
- Added `frontend/src/app/api/office/chat/route.ts` (Flash Lite fallback chain, >= 4.5s pacing, graceful offline deterministic persona reply when key is absent) and upgraded `AgentInspectorDrawer.tsx` with Living Mind Profile, Mistake Lab reflections, and 1:1 Persona Chat UI.
- Bumped single-source release version to `1.1.0`.

## [1.0.0] - 2026-12-28

Kairo v1.0.0 production release (OB-09): promotes the verified Wave 5 winner (`HAA_Top2_PosFilter`) as an orthogonal sleeve alongside the locked SPY 2-State + `R5_CALM_PULLBACK_COMPOSITE` engine, adds deterministic clamp-to-cash sizing and an append-only SHA-256 hash-chained audit ledger, upgrades `/desk` Decision Cards with GHA enrichment intelligence, and replaces legacy `/monitor` with `/office`.

### Orthogonal Sleeve, Risk Guardrails & Audit Ledger
- Added `backend/app/services/haa_sleeve.py` implementing the verified Wave 5 winner `HAA_Top2_PosFilter` (`TIP` 13612U canary > 0 -> top 2 of `{SPY, QQQ, GLD, DBC}`, else native KKP Dime! USD FCD `4.50%` p.a., `0.421%` RT friction) as an isolated orthogonal sleeve (zero edits to `backend/app/engine/`, zero imports from `backend/skills_rd/`, zero SGOV, zero Candidate 3/4 promotion).
- Added `backend/app/services/institutional_risk.py` implementing deterministic clamp-to-cash position sizing (`clamp_weights_to_cash`, `size_portfolio_clamp_to_cash`) where capped excess routes strictly to USD FCD cash and is never reallocated into weaker names.
- Added `backend/app/services/audit_ledger.py` implementing canonical SHA-256 hash-chained append-only audit entries (`verify_audit_chain`, `append_audit_event`, `fetch_and_verify_audit_chain`).
- Added idempotent Supabase migration `supabase/migrations/015_kairo_v100_audit_ledger_and_haa.sql` (`kairo_audit_ledger` with immutability trigger + `kairo_haa_sleeve_snapshots`, RLS SELECT policies, Realtime publication).
- Added `GET /api/us-desk/haa-sleeve`, `POST /api/us-desk/haa-sleeve/evaluate`, and `GET /api/ledger/audit-chain`.

### Enriched /desk UI & /office Operational Hub
- Added `frontend/src/components/desk/EnrichmentBadges.tsx` displaying multi-year Time Machine MC odds net of `0.421%` RT fee, SEC EDGAR 8-K / Form 4 catalyst badges, and FCD `4.50%` carry comparison with graceful standby fallback when snapshot rows are absent.
- Added Orthogonal Sleeve `HAA_Top2_PosFilter` Bento card to `/desk` hydrating read-only from `kairo_haa_sleeve_snapshots` (zero passive Railway wakeups).
- Replaced legacy `/monitor` with `/office` and retired `/picks`: clean 3-tab nav (`Desk`, `Office`, `Settings`) in `AppShell.tsx`, redirects `/monitor -> /office` and `/picks -> /desk` in `next.config.ts` / page stubs, and collapsible `OfficeTelemetryDeck.tsx` preserving Scan Funnel, Proximity Radar, Edge Analytics, Raw System Stream, and Mistake Lab below `LivingOfficeCanvas`.
- Fixed live `/office` audit discrepancies: accurate Gate 2 copy (`SPY EMA30 < EMA90 -> HOLD CASH`), unified universe count display across header/board/bubbles, AABB speech-bubble collision avoidance in Lounge & mode transitions, clean numeric `SHIFT COUNTERS`, and standardized Agent 08 naming to `Risk & Coach`.
- Bumped single-source release version to `1.0.0`.

## [0.10.1] - 2026-12-27

CASH Radar Preview (On-Deck Top 5 Watchlist on `/desk`), keeping strict `CASH — HOLD USD` execution safety while exercising the live 722-ticker `U2_EXPANDED_ATR2` pipeline daily.

### CASH Radar Preview & Watchlist Safety
- Added `enable_cash_radar_preview: bool = True` and `us_desk_cash_radar_top_n: int = 5` in `backend/app/core/config.py` (setting `False` restores the 0-download CASH fast-path).
- Updated `rank_and_shield_us_desk_candidates()` in `backend/app/engine/us_conviction_desk.py` and `scan_us_desk_chunked()` / `persist_us_desk_scan()` / `get_us_desk_status()` in `backend/app/services/us_desk_service.py` to persist up to Top 5 qualifying setups as read-only preview rows stamped with `radar_only=True` and `execution_status="BLOCKED_BY_GATE_2"`, keeping actionable `candidates=[]` and `candidates_count=0` during `CASH` regime.
- Hardened `confirm_us_desk_entry()` to reject any `radar_only` / `BLOCKED_BY_GATE_2` candidate server-side so preview rows can never be executed via API.
- Wired `scan_us_desk_chunked()` into the `BEAR`/`CASH` path in `backend/app/routers/jobs.py` while keeping `0` actionable OPERATOR picks, `0` OPERATOR ledger opens, `0` BUY LINE alerts, `enable_shadow_core_entries=False`, and OPERATOR-only `/api/sniper-preflight`.
- Updated `/desk` to render the muted amber `ON DECK — WATCHLIST ONLY (BLOCKED BY GATE 2)` section with `WATCHLIST ONLY · DO NOT BUY (CASH)` badge, `722 · RADAR SCAN` / `<N> ON DECK (CASH)` KPI tiles, and non-actionable `DO NOT BUY (CASH)` pills (no `Confirm Fill` button).
- Bumped single-source release version to `0.10.1`.

## [0.10.0] - 2026-12-27

Production promotion of the Wave 4/4B verified winner (`Exp2B_Only`: `U2_EXPANDED_ATR2`, `OOS PF 4.24`, `+175.04%` return, `MaxDD 18.36%`) with memory-bounded chunked scanning for Railway 512MB containers and candidate-only `09 Earnings Shield`.

### U2_EXPANDED_ATR2 Universe Upgrade & Chunked Scanner
- Added self-contained `U2_EXPANDED_ATR2_US_UNIVERSE` (`722` verified active NYSE/Nasdaq US equities: S&P 500 + Nasdaq 100 + Russell 1000 / MidCap liquid cohort) directly inside `backend/app/engine/universe_data.py` with strict AST isolation from `backend/skills_rd/`. Kept `U1_BASELINE` (`35` leaders) available via `us_desk_universe_mode="U1_BASELINE"` rollback config.
- Enforced exact `Exp2B_Only` pre-signal liquidity and volatility floor via shared `evaluate_us_desk_symbol()` and `rank_and_shield_us_desk_candidates()` helpers in `backend/app/engine/us_conviction_desk.py`: 50-day average dollar volume `>= $5,000,000`, `Close >= $10.00`, and `ATR% (ATR14 / Close) >= 2.0%`.
- Implemented `scan_us_desk_chunked()` in `backend/app/services/us_desk_service.py` with chunked `yfinance` downloads (`us_desk_chunk_size=80`), immediate per-chunk DataFrame discard + `gc.collect()` (Railway 512MB RAM & 300s budget safe), zero-download CASH fast-path (`configured_universe_count=722`), and candidate-only `09 Earnings Shield (K=5 TD)` scoping (`us_desk_earnings_shield_top_n=25`).
- Preserved locked guardrails unchanged: strict 2-State SPY Macro Regime Gate (`Close > EMA20` and `EMA30 > EMA90`), 1-Slot sizing, `R5_CALM_PULLBACK_COMPOSITE` ranker, Pure 3-Exit (`-2 ATR / +5 ATR / 25td`), KKP Dime! USD FCD `4.50%` default CASH carry, `enable_shadow_core_entries=False`, and OPERATOR-only `/api/sniper-preflight`.
- Updated `/desk` UI to display `U2_EXPANDED_ATR2` and the `722` configured universe count (`722 · CASH STANDBY` during CASH regime, `eligible/722` during ACTIVE regime), and bumped single-source release version to `0.10.0`.

## [0.9.5] - 2026-12-27

Quick wins, telemetry hygiene, production polish (Outbox OB-01), and Shared Outbox Bridge integration.

### Desk Telemetry Alignment & CASH Clarity
- Unified `/desk` 60D SPY Trend Sparkline legend (`SpyTrendSparkline.tsx`) with the authoritative `kairo_us_desk_scans` snapshot (`spy_ema20`, `spy_ema30`, `spy_ema90`), eliminating the `$0.30` EMA90 mismatch between the Gate 2 Macro Regime card and the sparkline legend.
- Replaced misleading `0/0` / `0` CASH-regime KPI tiles on `/desk` with explicit `35 · CASH STANDBY` (configured `U1_BASELINE` universe size) and `PAUSED (CASH)` status labels, and populated `configured_universe_count` (`35`) in `jobs.py` / `us_conviction_desk.py` for future CASH scan snapshots.

### Shadow Core Entry Freeze & Operational Hardening
- Added `enable_shadow_core_entries: bool = False` in `backend/app/core/config.py` and gated `SHADOW_CORE` new position opens in `shadow_ledger.py` and `jobs.py` following DEGRADED telemetry (`0W/22L`, `0%` WR, `-14.86R`), while preserving natural settlement for open `SHADOW_CORE` positions and leaving `OPERATOR` and `SHADOW_LAB` untouched.
- Hardened `.github/workflows/kairo-scan.yml` with a Python stdlib NYSE market-holiday guard (skips scheduled holiday runs cleanly with exit code `0`, explicit holiday skip log, and zero Railway wakeups) and raised curl `--max-time` to `300s`.
- Added zero-emoji portfolio-grade `README.md` at repository root and plugged the Shared Outbox Protocol into `WORKSPACE_RULES.md` and `backend/scripts/sync_ken_bridge.py` (`--pull-outbox`, `--set-outbox-status`).
- Aligned single-source release version to `0.9.5` across backend, frontend, and test suites.

## [0.9.4] - 2026-12-21

US Conviction Desk ranker repair (`R5_CALM_PULLBACK_COMPOSITE` with deterministic `(-dist_ema20_atr, symbol)` tie-break), `09 Earnings Shield (K=5 US trading days)` via 1-call Finnhub Bulk + `yfinance` fallback on `U1_BASELINE`, Supabase migration `013_kairo_v094_earnings_shield.sql`, and `/desk` Earnings Shield transparency UI.

### US Conviction Desk Ranker & Earnings Shield
- Replaced `V2_REGIME_VOL_ONLY` + `tie_breaker_score` inside `backend/app/engine/us_conviction_desk.py` with `R5_CALM_PULLBACK_COMPOSITE`: equal-weight daily cross-sectional normalized rank (`0.5 * pct_rank_asc(atr_pct) + 0.5 * pct_rank_asc(dist_ema20_atr)`) with secondary deterministic tie-break `(-dist_ema20_atr, symbol)` (`0.00%` Rank #1 tie rate, `6/6` Wave 3b Hard Promotion Gates, Full PF `1.739`, IS `1.810` / OOS `1.507`, `98.5th` MC percentile, Jackknife Drop-2 PF `1.492`).
- Added `09 Earnings Shield (K=5 US trading days)` (`is_blocked_by_earnings_shield`) applied strictly before ranking across `U1_BASELINE` (35 curated leaders). Same-day BMO announcements are allowed; same-day AMC/UNKNOWN and upcoming `1..5` NYSE trading days are blocked.
- Added `get_bulk_upcoming_earnings()` (1-call Finnhub Bulk `/api/v1/calendar/earnings`, 6h cache) and `backend/app/services/earnings_shield.py` (`fetch_us_desk_earnings_map` with bounded `yfinance` `Ticker.calendar` fallback, `0` LLM calls, `0` extra Railway wakeups).
- Strictly preserved `V0_BASELINE`, `kairo_paper_ledger`, and `SHADOW_CORE` isolation, and enforced `DEFAULT_US_WATCHLIST` (`U1_BASELINE`) in `jobs.py` when scanning the US Conviction Desk.
- Added idempotent migration `supabase/migrations/013_kairo_v094_earnings_shield.sql` adding `ranker_code`, `earnings_shield_enabled`, `earnings_shield_window_td`, `earnings_shield_source`, `earnings_shield_blocked_count`, and `earnings_shield_blocked` to `kairo_us_desk_scans`.
- Added `/desk` `09 EARNINGS SHIELD: ACTIVE (K=5 TD)` status pill and shielded-qualifiers banner with full Ivory & Champagne Gold Light and Obsidian Dark theme parity (zero emojis, zero passive Railway requests).

## [0.9.3] - 2026-12-21

`/monitor` Ivory & Champagne Gold full theme parity, Market Tape EOD delta fix (removing broken dashed sparkline fallback), and Living 4-State Pixel Operations Floor (Agents 01-08).

### Monitor Theme Parity & Market Tape Fix
- Removed hardcoded dark surfaces and dark-mode text utilities across `PixelWarRoom`, `ReplayControlStrip`, `AgentInspectorDrawer`, `ChiefRiskCoachPanel`, `InvestmentCommitteePanel`, `FunnelTelemetryStrip`, `MistakeLabPanel`, `EdgeAnalyticsPanel`, `ProximityRadarPanel`, and `OperationsFloor`.
- Rebuilt the Light Theme Operations Floor as an Ivory & Champagne Gold architectural floorplan (`#FAF7F0` base, `#EBE4D6` grid, champagne-gold glass partition, high-contrast recessed displays, and semantic `kairo-*` cards) while preserving the Obsidian dark theme cleanly.
- Fixed the trailing `.......` dotted SVG artifact in `LiveMarketTape` by removing the single-point `<Sparkline>` fallback and displaying truthful signed EOD/intraday `%` change (or a clean `EOD` badge when delta is unavailable). Added `prevClose` delta fallback inside `/api/market/live-quotes`.

### Living Pixel Operations Floor (Agents 01-08)
- Added deterministic client-side floor state machine (`floorState.ts`): `NIGHT_WATCH`, `CASH_DEFENSE`, `LIVE_PATROL`, `SCAN_BURST`, and `LIVE_POSITION_GUARD` hydrated solely from Supabase + Realtime, NYSE hours, and `/api/market/live-quotes` (zero passive Railway requests).
- Upgraded `PixelWarRoom` with role-specific pixel details, staggered idle cadences, a visual Macro Barrier Gate on conduit `02 -> 03` when SPY Gate 2 is locked, funnel-weighted packet flow, Bull vs. Bear Committee debate sparks, live SL-to-TP guard console bar on `08 RISK & ORDER`, and rotating real-data callouts (zero emojis).
- Converted `usePatrolReplay` to a 100% client-side ~6.8s 8-step funnel replay (zero backend calls).
- Upgraded `AgentInspectorDrawer` with role-specific live views (`01 Scout` funnel/radar, `02 Gatekeeper` SPY 2-Gate breakdown, `07 Committee` recent `kairo_agent_memory` lessons, `08 Risk & Order` 1-slot Conviction Desk guard).
- Enforced battery/performance discipline with `document.visibilityState`, `IntersectionObserver`, and `prefers-reduced-motion` auto-pause.
- Added Section 1 baseline version update support (`--update-baseline-version`) to `backend/scripts/sync_ken_bridge.py` and bumped single-source version to `0.9.3`.

## [0.9.2] - 2026-12-20

Luxury Dual-Theme Bento Redesign (Obsidian Dark + Ivory & Champagne Gold Light), live server-side Finnhub US market quote stream (zero Railway wakeups), 60D SPY Trend Sparkline, and rolling `@number-flow/react` telemetry.

### Live US Market Data Pipeline
- Added server-side Next.js API route `GET /api/market/live-quotes` (`runtime = "nodejs"`, `force-dynamic`, zero Railway calls) backed by server-only `FINNHUB_API_KEY` (9s quote cache, 45 req/min sliding-window limiter) with graceful Supabase scan snapshot fallback.
- Added 60-trading-day `SPY` daily history + SMA-seeded `EMA20`/`EMA30`/`EMA90` series (matching `ema_pullback.py::compute_ema`) fetched server-side from Yahoo Finance chart v8 (`range=2y`, `adjclose`, 20m cache; Finnhub free tier returns 403 on `/stock/candle`).
- Added NYSE holiday-aware `getUsMarketSession()` and visibility-aware `useLiveMarketQuotes` hook (`10s` polling strictly during `PRE_MARKET`/`REGULAR`/`AFTER_HOURS` when tab is visible; paused cleanly when `CLOSED` with truthful `MARKET CLOSED — LAST SESSION` badge).

### Dual-Theme System & Asymmetric Bento `/desk`
- Implemented full Dual-Theme CSS token system (`globals.css`, `ThemeProvider`, pre-hydration zero-flicker script in `layout.tsx`, theme toggle in `AppShell`) supporting **Obsidian Dark** (`#09090B` / `#111114` / `#18181B`, champagne gold `#C8A45D`) and **Ivory & Champagne Gold Light** (`#F8F6F1` / `#FFFFFF` / `#F2EFE9`, `#E6E0D4` stone hairlines, `#141311` charcoal ink, `#9E762A` antique gold).
- Redesigned `/desk` into an asymmetric 12-column Bento cockpit featuring `SpyTrendSparkline` (pure SVG 60D Close vs EMA20/EMA30/EMA90 with pointer hover), centered 2-Gate readiness gauges, `PositionTrackBar` (`SL <--- Entry --- Live ---> TP`), live unrealized PnL (`$ / % / R`), quick slot-budget presets, `@number-flow/react` rolling digits with `500ms` directional tick flashes, and GPU-composited motion (`emil-design-eng` + `web-design-guidelines`).
- Migrated `LiveMarketTape`, `DeskModals`, `/monitor`, `/picks` (including theme-reactive TradingView Lightweight Charts v5 `PickCandleChart`), `/settings`, and shared components to semantic `kairo-*` tokens.
- Updated `DESIGN.md` and bumped unified version to `0.9.2` across backend, frontend, and tests.

## [0.9.1] - 2026-12-20

Live data truthfulness verification, zero-wakeup hardening on `/picks` and `/settings`, US-only UI hygiene on `/monitor`, mobile-first `/desk` and modal UX polish, and single-source version alignment.

### Data Parity, Zero-Wakeup & Hygiene
- Audited live `SPY` (`2026-12-18`) parity across fresh `yfinance`, live Supabase `kairo_us_desk_scans`, and `/desk` (`Close $727.39`, `EMA20 $717.48`, `EMA30 $723.55`, `EMA90 $737.88`, `ROC20 +1.94%`, `Macro Score 5.76 / 18`, `CASH`).
- Removed unintended automatic Railway wakeups on passive mount in `/picks` (`loadPicks`, `loadMacroRegime`) and `/settings` (`checkHealth`), keeping live backend fetches strictly user-initiated.
- Scoped `/monitor` and `/picks` Supabase queries and Realtime log ingestion to US-only, removed `LAB_CRYPTO_MR_4H` and `CRYPTO (BTCUSDT)` residue from `edgeAnalytics.ts` and `kenBrief.ts`, updated `useLiveTelemetry.ts` next-patrol fallback to Mon-Fri `14:47 UTC`, and replaced placeholder `--` quote tape items and red `WS OFFLINE` indicators with truthful Supabase snapshot readouts.
- Introduced single-source backend version `backend/app/core/version.py` (`0.9.1`) shared by `main.py`, `/health`, and `sync_ken_bridge.py`, synced with `frontend/src/lib/version.ts` and `frontend/package.json`.

### Design System & Mobile-First UX Polish
- Aligned global surface palette (`globals.css`, `layout.tsx`, `AmbientBackground.tsx`, `AppShell.tsx`, `CommandBar.tsx`, `RawTerminalAccordion.tsx`) strictly to `DESIGN.md` 3-step dark obsidian (`#09090B` / `#111114` / `#18181B`, `1px #27272A`, zero neon aurora orbs).
- Redesigned `/desk` for 3-second mobile scanning: plain-language `CASH` / `ACTIVE` directive, 2-gate `SPY` readiness strip with exact `$` and `%` gaps, consistent `$X.XX` price formatting across all tiles (`EMA20 $717.48 / EMA30 $723.55`), `Macro Score` bar with threshold tooltip, responsive mobile candidate/ledger cards (zero clipping on `390x844`), US Eastern default dates and `overscroll-contain` mobile polish in `DeskModals.tsx`.
- Fixed accessibility and motion details (`skip link`, `focus-visible` rings, `touch-action: manipulation`, `translate="no"` on tickers, proper `…` ellipses, explicit CSS transition properties instead of `transition-all`).

## [0.8.2] - 2026-12-19

Root-cause execution parity hardening, shared causal candle filtering, CRO correlation/heat enforcement on Shadow Ledger, and SHADOW_LAB pruning.

### Parity, Risk & Data Integrity
- Unified trade candle-window filtering via shared `filter_trade_candles()` in `post_mortem.py` (used by both `settlement.py` and `post_mortem.py`) and removed the pre-entry `candles[-1]` fallback so settlement and post-mortem forensics evaluate the exact same causal bars (eliminating US daily BE-vs-MFE contradictions such as CNC `+0.611R`).
- Restricted `SHADOW_CORE` autonomous opens in both BEAR and BULL scans (`jobs.py`) to strictly `gap_status == "ACTIONABLE"` and filled at `live_price` instead of phantom `trigger_price` (`WAIT_PULLBACK` no longer opens phantom positions).
- Populated `return_series_map` from loaded candles and hydrated `open_position_risks` from open `kairo_paper_ledger` rows in `jobs.py`; enforced `evaluate_portfolio_guard` (heat + correlation cap) and `shadow_core_max_open=6` inside `open_shadow_position()` to prevent simultaneous multi-asset SL clusters.
- Fixed stale `open_shadow_cache` ordering in BULL scans (`jobs.py`) so `settle_shadow_positions()` runs before loading open shadow positions.
- Enforced strict zero-LLM calls for `SHADOW_LAB` in `ReflectiveMemoryService` (`reflective_coach.py`) so Stage-2 Tier-1 Gemini quota is reserved exclusively for `OPERATOR` and `SHADOW_CORE`.
- Pruned negative-expectancy `SHADOW_LAB` sleeves based on 12-month historical replay: restricted `LAB_CRYPTO_MR_4H` to `BULL` regime only and disabled `LAB_NEAR_MISS` on `CRYPTO` (retaining US-only near-miss and `LAB_BEAR_BREAKDOWN`).
- Added permanent cross-stage regression/invariant suite in `backend/tests/test_v082_invariants.py`.

## [0.8.1] - 2026-12-18

Targeted operational reliability fixes, post-mortem taxonomy upgrade, Crypto screener hygiene, Bridge hardening, and `/monitor` radar polish.

### Reliability & Post-Mortem Enrichment
- Fixed silent Stage-2 `LLM_TIER1` post-mortem failure: `post_mortem_llm_timeout_sec` (`8.0s`) violated Google Gemini API's 10s minimum server deadline (`400 INVALID_ARGUMENT`). Raised default to `12.0s`, clamped `GeminiModelRouter` minimum timeout to `10.0s`, and added structured warning logs on Stage-2 failure while preserving fail-open Stage-1 persistence and Tier-1 caps (`<= 10/day`, `<= 3/scan`).
- Shifted `.github/workflows/kairo-scan.yml` cron schedules off top-of-hour GitHub Actions congestion (`47 14 * * 1-5` for US Daily, `23 0,4,8,12,16,20 * * *` for Crypto 4H) and updated the workflow `SCHEDULE_EXPR` routing match.
- Excluded tokenized stock/ETF pairs (e.g., `NVDABUSDT`, `SOXLBUSDT`, `TSLABUSDT`, `AAPLBUSDT`, `SPYBUSDT`, `QQQBUSDT`) in `universe_data.py` while preserving genuine crypto `*BUSDT` pairs (`BNBUSDT`, `ARBUSDT`, `SHIBUSDT`).
- Added `BREAKEVEN_PROTECTED` as the 9th canonical taxonomy category across `post_mortem.py`, `reflective_coach.py`, `mistakeLab.ts`, `MistakeLabPanel.tsx`, and `sync_ken_bridge.py`, and excluded breakeven-protected exits from win/loss/PF denominators in `edgeAnalytics.ts`, `mistakeLab.ts`, and `sync_ken_bridge.py` to prevent skewed win rates and misleading `0.00` PF readouts.
- Hardened `load_service_account_info()` in `backend/scripts/sync_ken_bridge.py` to strip surrounding quotes/whitespace, auto-pad missing Base64 `=` padding, and accept raw JSON fallback.
- Fixed ticker symbol truncation in `ProximityRadarPanel.tsx` (`shrink-0 whitespace-nowrap` + `lg:col-span-6` layout) while strictly adhering to `DESIGN.md`.

## [0.8.0] - 2026-12-16

High-Visibility Quant Lab, Autonomous 3-Tier Shadow Ledger, and 2-Stage Mistake-Learning Engine (Waves 1 & 2).

### Wave 1: Schema, Bug Remediation, Shadow Ledger & Mistake Forensics
- Applied idempotent Migration 011 (`011_kairo_v080_shadow_lab_and_cleanup.sql`): created physically isolated `public.kairo_shadow_ledger` (`SHADOW_CORE`, `SHADOW_LAB`, RLS + Realtime), extended `public.kairo_agent_memory` (`ledger_tier`, `sleeve_code`, `rule_source`, `mfe_r`, `mae_r`, `hold_hours`, `forensics`), removed the `v0.7.2` `kairo_proximity_radar` `EMA_PULLBACK_SHORT` workaround, enabled `LONG`/`SHORT` sides on `kairo_paper_ledger`, and expanded `kairo_trade_picks` status constraints (`committee_rejected`, `cro_rejected`).
- Fixed latent SHORT side persistence in `PaperExecutionAdapter` and `settle_open_paper_trades`, preserved `EMA_PULLBACK_SHORT` in edge analytics, fixed BEAR `scanned: 0` and Gatekeeper double-`REJECT`, and added full deterministic guardrail parity (Funding + Gap + CRO) to Bear Short setups.
- Upgraded `universe_screener.py` with regime-aware BEAR screening (70% downtrend-pullback cohort + 30% leaders) and balanced Proximity Radar ranking across Crypto (up to 3) and US (up to 2) by `distance_atr`.
- Added pure-Python `funnel.py`, `rules/shadow_lab.py` (`LAB_CRYPTO_MR_4H`, `LAB_NEAR_MISS`, `LAB_BEAR_BREAKDOWN`), `post_mortem.py` (MFE/MAE + 8-category failure taxonomy), and `shadow_ledger.py` with Zombie Position Guard and strict concurrency/risk caps (`max_open=8`, `max_new_per_scan=2`, `0.5%` virtual risk, zero extra Railway wakeups).
- Wired 2-stage post-mortem learning in `ReflectiveMemoryService` (Stage 1 deterministic always persists; Stage 2 bounded Tier-1 LLM `<= 10/day`, `<= 3/scan`, `<= 8s` fail-open; Agent #07 Committee restricted to `OPERATOR` and `SHADOW_CORE` lessons).

### Wave 2: High-Visibility Quant Lab UI (`/monitor`)
- Added `[ALL | US | CRYPTO]` War Room market scope toggle and `latestRunsByMarket` hydration in `useLiveTelemetry.ts` + honest `STANDBY (0 IN)` / `E/P/R` agent stage telemetry.
- Added `FunnelTelemetryStrip` directly below the War Room displaying stage pipeline counts, regime distribution pills, drop-off reasons, and an expandable Top Near-Miss Diagnostics table.
- Upgraded `EdgeAnalyticsPanel` with segmented `[OPERATOR | SHADOW CORE | SHADOW LAB]` tabs, virtual equity/open counts, and per-sleeve breakdowns (`EMA_PULLBACK_SHORT`, `LAB_CRYPTO_MR_4H`, `LAB_NEAR_MISS`, `LAB_BEAR_BREAKDOWN`).
- Added `MistakeLabPanel` subscribed directly to `kairo_agent_memory` via Supabase Realtime (zero Railway wakeups) showing the 8-category Failure Taxonomy, Rolling Sleeve Health Matrix (`CALIBRATING` when `n < 10`), and Latest 10 Structured Lessons.
- Updated `ProximityRadarPanel` to display explicit `LONG`/`SHORT` side chips, `distance_atr`, and `miss_reason`.

## [0.3.0] - 2026-12-14

Production milestone completing Phase 8: Finnhub Catalyst awareness, LightGBM native SHAP explainability, TradingView Lightweight Charts v5, full-app mobile/desktop UI polish, and Zero-Wakeup Railway sleep protection.

### Finnhub Catalyst & Live US Quotes
- Integrated Finnhub Free API client with thread-safe TTL caches (45s US quotes, 6h upcoming earnings, 30m company news) and graceful fallback when `FINNHUB_API_KEY` is unconfigured (`316b4b0`).
- Added pure deterministic 5-day Earnings Blackout Guardrail (`backend/app/engine/catalyst.py`) wired into Unit 06 Catalyst to emit `REJECT` telemetry and block new US picks ahead of imminent earnings gaps (`316b4b0`).
- Upgraded `fetch_latest_prices_batch()` to use Finnhub as primary US quote source with automatic `yfinance` fallback while preserving Binance for Crypto (`316b4b0`).
- Enriched `GET /api/picks` with structured `catalyst_context` (earnings countdown, blackout status, and top 3 news headlines) (`316b4b0`).

### LightGBM Native SHAP & Cached Candles API
- Added native LightGBM `pred_contrib=True` SHAP extraction (zero extra dependencies) returning top 5 signed log-odds `feature_contributions` and `shap_base_value` in `calculation_trace["meta"]` and Unit 05 ML Oracle telemetry (`2dc82c4`).
- Added cached `GET /api/market/candles` endpoint (5m TTL for US 1D, 2m TTL for Crypto 4H) with pure EMA20/EMA50 computation formatted for TradingView Lightweight Charts v5 (`2dc82c4`).

### Frontend Charts, Explainability & DESIGN.md Polish
- Added lazy-loaded TradingView Lightweight Charts v5 (`PickCandleChart`) on `/picks` with OHLCV candles, EMA20/EMA50 overlays, and horizontal `TP` / `ENTRY H` / `ENTRY L` / `SL` trade plan price lines (`0e9357a`).
- Added diverging horizontal `ShapDriversChart` inside `/picks` Glass-Box breakdowns and `/monitor` `AgentInspectorDrawer`, plus `[Catalyst & Earnings]` and `[ML Oracle SHAP Drivers]` sections in `Copy Brief for Ken` (`0e9357a`).
- Established `DESIGN.md` at repo root and completed a full-app `390px` mobile / `1440px` desktop UI polish across `/monitor`, `/picks`, `/settings`, and `AppShell` (`9437420`).

### Operations & Railway Sleep Guard
- Added secure server-side Vercel proxy `POST /api/dispatch-patrol` (using server-only `KAIRO_CRON_SECRET`) so `/monitor` `DISPATCH PATROL` authenticates cleanly without exposing `X-Cron-Secret` to the browser.
- Added `GET /api/sniper-preflight` on Vercel (`force-dynamic`, zero new secrets) to check active approved picks and open paper positions before waking Railway.
- Wired the Zero-Wakeup Preflight Guard into `.github/workflows/kairo-sniper-watch.yml` with fail-safe wake fallback and `workflow_dispatch` `force_wake` override.
- Bumped backend and frontend release version to `v0.3.0`.

## [0.2.0] - 2026-12-14

Milestone checkpoint covering Phase 6A, Phase 6B, Phase 6.5, and Phase 7 prior to Phase 8 (Finnhub & TradingView).

### Engine & Alpha Tuning
- Calibrated asset-aware ATR-normalized Market-Open Gap Guardrail for US equities and Crypto (`c671e4d`).
- Pooled multi-ticker LightGBM meta-labeling per market (`US` / `CRYPTO`) with walk-forward probability scoring and tier classification (`HIGH` / `MEDIUM` / `LOW`).
- Fixed Gatekeeper BEAR regime telemetry reporting so macro blocks record accurate agent state and benchmark EMA metrics (`8f02be2`).
- Added deterministic real-time pick evaluation (`INVALIDATED`, `IN_ZONE`, `ABOVE_ZONE`, `BELOW_ZONE`, `UNKNOWN`) with distance-to-entry percentage and strict SL-broken safety guardrails (`8f02be2`).

### Operations & Automation
- Added Paper Ledger auto-settlement engine tracking open positions against live TP/SL triggers and persisting settlement summaries (`daf7bd8`).
- Added 6-agent structured telemetry pipeline (`scout`, `gatekeeper`, `strategist`, `gap_sentinel`, `ml_oracle`, `catalyst`) exposed via `/api/telemetry/live` and `/api/telemetry/replay` (`daf7bd8`).
- Added 15-minute Sniper Watch cron job (`POST /jobs/sniper-watch`) to monitor approved picks, dispatch LINE Flex entry alerts when price enters the planned zone, and mark picks invalidated if stop-loss breaks (`8f02be2`).
- Enriched `GET /api/picks` with batched live market pricing, Sniper Watch timestamps, and 5-stage Glass-Box calculation traces (`8f02be2`).

### Frontend War Room & Picks
- Built 24/7 Living Pixel-Art War Room on `/monitor` with live Binance WebSocket crypto tape, CommandBar, Paper Ledger mini-readout, and Glass-Box Agent Inspector Drawer (`5f1ae75`, `41a3df3`).
- Added instant Supabase hydration on `/monitor` so telemetry renders immediately while the Railway engine wakes (`41a3df3`).
- Added Step-by-Step Patrol Replay Engine and collapsible Raw System Terminal accordion on `/monitor` (`e73542f`).
- Upgraded `/picks` with prominent Live Price readouts, color-coded `live_status` badges, SL-broken safety guardrail locking the Approve button, Sniper Watch status strips, and on-demand `REFRESH LIVE PRICES` (`5d92b8a`).
- Added zero-emoji "Copy Brief for Ken" decision packet utility (`COPY FOR KEN` on `/picks` cards and `COPY BRIEF` in `/monitor` CommandBar) (`5d92b8a`).
- Added monospace `v0.2.0` release indicator in the `AppShell` header and `/health` API response.

### Database Migrations
- `006_kairo_settlement_and_telemetry.sql`: Auto-settlement tracking and structured 6-agent telemetry support.
- `007_kairo_sniper_watch.sql`: Sniper Watch tracking columns (`last_watched_price`, `last_watched_at`, `entry_alert_sent_at`, `invalidated_at`) and expanded pick statuses (`invalidated`, `archived`, `expired`).

## [0.1.0] - 2026-12-12

Initial production milestone covering Phases 1-5: core FastAPI/Next.js architecture, real market data, Macro Regime Gate, rule backtester, AI Catalyst agent, Paper Ledger & Kill Switch, LINE Flex alerts, Glass-Box `/picks` breakdown, and scheduled GitHub Actions scan workflow.
