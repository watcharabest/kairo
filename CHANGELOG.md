# Changelog

All notable changes to Kairo are documented in this file.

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
