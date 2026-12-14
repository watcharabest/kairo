# Changelog

All notable changes to Kairo are documented in this file.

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
