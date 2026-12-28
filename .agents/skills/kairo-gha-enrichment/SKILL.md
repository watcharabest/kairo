---
name: kairo-gha-enrichment
description: Runbook for Kairo's free public GitHub Actions enrichment pipeline covering ordered OHLCV/macro fallbacks, SEC EDGAR 8-K/Form 4 catalyst scanning, 10,000-replay Time Machine Monte Carlo net of 0.421% RT friction, and Supabase upsert. Use when running, debugging, or extending GHA enrichment.
---

# Kairo GHA Enrichment Pipeline Runbook

## Architecture (Zero Railway RSS Impact)
- Runs exclusively on public GitHub Actions (`ubuntu-latest`, 7GB+ RAM, unlimited free minutes) via `.github/workflows/kairo-enrichment.yml`.
- Orchestrator: `backend/scripts/run_gha_enrichment.py`.
- Modules under `backend/scripts/enrichment/`:
  - `data_fallback.py`: OHLCV fallback chain (`yfinance` -> `stooq` -> `openbb_cboe`) and macro fallback (`^VIX`/`^VIX3M` yfinance -> CBOE, plus FRED CSV `DGS10`, `DFF`, `VIXCLS`).
  - `edgar_scanner.py`: Free SEC EDGAR 8-K and Form 4 catalyst scanner via `edgartools` using strict causal `acceptance_datetime` (never `TRANS_DATE`).
  - `time_machine_mc.py`: Vectorized NumPy moving-block bootstrap (`10,000` replays, `25` US trading days, `SL -2 ATR` / `TP +5 ATR`, exact `0.421%` Dime! RT fee, `4.50%` FCD hurdle comparison).
- Target table: `public.kairo_enrichment_snapshots` (`supabase/migrations/014_kairo_enrichment_snapshots.sql`).

## Local Dry Run
```powershell
uv run --directory backend --python-preference only-system python scripts/run_gha_enrichment.py --symbols NVDA,MSFT --replays 10000 --dry-run
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
```

## Required Environment Variables (GitHub Actions / Live Upsert)
- `SUPABASE_URL`: Supabase project URL.
- `SUPABASE_SERVICE_ROLE_KEY`: service_role JWT (enforced non-anon guard).
- `EDGAR_IDENTITY`: SEC-compliant User-Agent string (`"Name email@example.com"`).

## Schedule & Holiday Safety
- Scheduled cron: `15 15 * * 1-5` UTC (runs after `kairo-scan.yml` at `14:47 UTC`).
- Skips NYSE weekends and holidays cleanly with exit code 0 on scheduled triggers.

## Verification
```powershell
uv run --directory backend --python-preference only-system python -m pytest tests/test_ob07_gha_enrichment.py
```

## Guardrails
- Keep `edgartools` in `backend/pyproject.toml` `[project.optional-dependencies].enrichment` and `backend/scripts/requirements-enrichment.txt`, NOT in Railway core dependencies.
- Zero imports from `backend/skills_rd/`. Zero modifications to `backend/app/engine/`. Zero emojis.
