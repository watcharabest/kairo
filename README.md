# Kairo

Kairo is a mobile-first US equities swing conviction desk, deterministic signal engine, and automated telemetry platform built on Next.js, FastAPI, Supabase Realtime, and LINE Messaging alerts.

---

## Architecture Overview

Kairo separates production signal execution, live user-facing telemetry, and offline quantitative research into strictly isolated boundaries:

1. **US Spot LONG Conviction Desk (`U1_US_TREND_CONT` on `U2_EXPANDED_ATR2`)**:
   - **Universe (v0.10.0)**: `U2_EXPANDED_ATR2` (`722` verified active NYSE/Nasdaq US equities: S&P 500 + Nasdaq 100 + Russell 1000 / MidCap liquid cohort) defined self-contained in `backend/app/engine/universe_data.py`, with exact liquidity/volatility floor (`50d ADV$ >= $5,000,000`, `Close >= $10.00`, `ATR% >= 2.0%`). Rollback to `U1_BASELINE` (`35` leaders) is supported via `us_desk_universe_mode="U1_BASELINE"`.
   - **Chunked 512MB RAM Scanner (v0.10.0)**: `scan_us_desk_chunked()` streams `yfinance` downloads in bounded chunks (`us_desk_chunk_size=80`), discarding non-qualifying raw OHLCV bars and calling `gc.collect()` per chunk to stay well under Railway's 512MB container limit and 300s scan budget. CASH regime fast-paths immediately with zero downloads while reporting `universe_count=722`.
   - **2-Gate SPY Macro Regime**: Entries require both Gate 1 (`SPY Close > EMA20`) and Gate 2 (`SPY EMA30 > EMA90`). When either gate fails, the desk enters `CASH` standby (hold USD in Dime! FCD `4.50%` default).
   - **Ranker (v0.9.4)**: `R5_CALM_PULLBACK_COMPOSITE` equal-weight daily cross-sectional normalized rank (`0.5 * pct_rank_asc(atr_pct) + 0.5 * pct_rank_asc(dist_ema20_atr)`) with deterministic `(-dist_ema20_atr, symbol)` tie-break (`0.00%` Rank #1 tie rate, `6/6` Wave 3b promotion gates; Wave 4/4B `Exp2B_Only` OOS PF `4.24`, `+175.04%` return, `MaxDD 18.36%`).
   - **09 Earnings Shield (v0.9.4 / v0.10.0)**: Strictly causal `K=5` NYSE trading-day earnings blackout applied strictly to the top shortlisted qualifying candidates (`us_desk_earnings_shield_top_n=25`, never all 722 tickers) via 1-call Finnhub Bulk `/api/v1/calendar/earnings` with bounded `yfinance` fallback (`0` LLM calls). Same-day BMO announcements are allowed; same-day AMC/UNKNOWN and upcoming `1..5` NYSE trading days are shielded.
   - **Position Sizing & Pure 3-Exit (`BE_OFF`)**: Strict 1-slot concurrency enforced by a partial unique database index (`kairo_us_desk_positions`), `CAP_RISK_6PCT` risk cap, Stop-Loss at `entry - 2.0 * ATR14`, Take-Profit at `entry + 5.0 * ATR14` (`2.5R`), and a `25` NYSE trading-day Time-Stop with idempotent LINE exit alerts.

2. **Protected Baseline Pipeline & Isolated Shadow Ledger**:
   - **OPERATOR (`kairo_paper_ledger`)**: Protected `V0_BASELINE` US pipeline with manual operator approval, 15-minute Sniper Watch, and Kill-Switch isolation.
   - **SHADOW_CORE / SHADOW_LAB (`kairo_shadow_ledger`)**: Physically separated shadow telemetry table with Zombie Position Guard and 2-Stage Mistake Forensics (`kairo_agent_memory`, 9 canonical Failure Taxonomy categories). As of v0.9.5, `SHADOW_CORE` new entries are config-gated off (`enable_shadow_core_entries=False`) while open positions continue settling naturally.
   - **Strict AST Isolation**: Production code under `backend/app/engine/` must never import from offline R&D scripts under `backend/skills_rd/`.

3. **Zero-Wakeup Production Stack**:
   - **Frontend**: Vercel — Next.js 15.3 (App Router), React 19, TypeScript, pure Tailwind CSS v4, `motion` v15, `@number-flow/react`, and dual Luxury themes (Obsidian Dark + Ivory & Champagne Gold Light). Primary route `/` redirects to `/desk`, alongside `/monitor`, `/picks`, and `/settings`.
   - **Live Market Quotes Proxy**: Next.js server route `GET /api/market/live-quotes` proxies Finnhub quotes (9s TTL cache, 45 req/min limiter) and Yahoo Finance 60D SPY trend series with Supabase snapshot fallback. All read-only pages hydrate exclusively from Supabase + Realtime + `/api/market/live-quotes` with zero passive Railway wakeups.
   - **Backend**: Railway — FastAPI (`backend/app/main.py`) managed by `uv` on Python 3.12 with single-source versioning (`backend/app/core/version.py`). Sleeps cleanly when idle.
   - **Database**: Supabase PostgreSQL + Realtime with idempotent SQL migrations `001` through `013` under `supabase/migrations/`.
   - **Scheduled Automation (GitHub Actions)**:
     - `kairo-scan.yml`: Weekday US scan (`47 14 * * 1-5` UTC) with NYSE holiday guard (skips closed market holidays cleanly with exit code `0` and zero Railway wakeups).
     - `kairo-sniper-watch.yml`: US market-hours 15-minute exit monitor (`*/15 13-21 * * 1-5` UTC) fronted by Vercel `GET /api/sniper-preflight` so Railway only wakes when an active position or approved pick exists.
     - `kairo-ken-bridge.yml`: Option B telemetry bridge (`backend/scripts/sync_ken_bridge.py`) syncing Supabase quant metrics to Google Sheets and Master Baseline state/outbox to Google Docs with zero Railway calls.

---

## Repository Layout

```text
Kairo/
  .github/workflows/        Scheduled scan, Sniper Watch, and telemetry bridge workflows
  backend/
    app/
      core/                 Config (pydantic-settings), Supabase client, single-source version.py
      engine/               Pure deterministic production engine (strictly isolated from skills_rd)
      routers/              FastAPI endpoints (/health, /api/cron/scan, /jobs, /api/us-desk, ...)
      services/             Market data, Finnhub client, Earnings Shield, Shadow Ledger, LINE client
    scripts/                Option B bridge CLI (sync_ken_bridge.py)
    skills_rd/              Offline R&D harnesses and ablation experiments (never imported by app/)
    tests/                  Pytest unit, invariant, and bridge test suites
  frontend/
    src/
      app/                  Next.js App Router pages (/desk, /monitor, /picks, /settings) and API proxies
      components/           Dual-theme UI components (SpyTrendSparkline, PositionTrackBar, PixelWarRoom)
      hooks/                Supabase Realtime telemetry and visibility-aware live quote hooks
      lib/                  Pure desk math, Supabase client, theme and version modules
  supabase/migrations/      Idempotent PostgreSQL schema migrations (001-013)
  CHANGELOG.md              Release history
  DESIGN.md                 Visual design system specification
  WORKSPACE_RULES.md        Machine, shell, architecture, and Outbox bridge guardrails
```

---

## Local Development & Verification

All commands below follow Windows PowerShell 5.1 guardrails (`npm.cmd`/`npx.cmd`, `uv` pinned to system Python 3.12, and no `&&`/`||` chaining).

### Backend (FastAPI + Pytest)

```powershell
uv sync --directory backend --python 3.12 --python-preference only-system
uv run --directory backend --python-preference only-system python -m pytest
uv run --directory backend --python-preference only-system python -m uvicorn app.main:app --reload --port 8000
```

### Frontend (Next.js + TypeScript + Build)

```powershell
Set-Location frontend
npm.cmd install
npx.cmd tsc --noEmit
npm.cmd run build
npm.cmd run dev
```

### Shared Bridge & Outbox CLI

```powershell
uv run --directory backend --python-preference only-system python scripts/sync_ken_bridge.py --pull-outbox
uv run --directory backend --python-preference only-system python scripts/sync_ken_bridge.py --mode telemetry --dry-run
```

### Browser Verification

Playwright verification runs against Microsoft Edge (`--browser msedge`) to validate `/desk` telemetry alignment, dual-theme rendering, and zero passive Railway network requests.
