# Kairo Workspace Rules

Hard environment, architecture, and design-system rules for **Kairo** (mobile-first US Stocks & Crypto signal monitor with Supabase Realtime and LINE alerts).

---

## 1. Hard Environment Rules (Windows PowerShell 5.1)
- **Shell Syntax**: The workspace shell is Windows PowerShell 5.1. **NEVER** use `&&` or `||` command chaining. Run commands separately or use `;` with explicit `$LASTEXITCODE` checks.
- **Node / Frontend**: **NEVER** invoke `npm` or `npx` directly (blocked by PowerShell `.ps1` execution policy). Always use `npm.cmd` and `npx.cmd`.
- **Python / Backend**: **NEVER** invoke `pip` directly (blocked by Windows Application Control) and **NEVER** use system Python 3.14. Always use `uv` pinned to official PSF-signed **Python 3.12** with `--python-preference only-system` (`uv sync --directory backend --python 3.12 --python-preference only-system`) and run tools as Python modules (`uv run --directory backend --python-preference only-system python -m pytest` / `python -m uvicorn`) because Windows Smart App Control blocks unsigned standalone Python and `.venv/Scripts/*.exe` shims (`os error 4551`).
- **Supabase**: No local `supabase` CLI is installed. Author local SQL migrations under `supabase/migrations/` for review, then apply via the connected `supabase` MCP server when approved.

---

## 2. Kairo Architecture Boundaries
- **Production vs. Offline R&D Isolation**:
  - `backend/app/engine/` is **Production** code (deterministic, tested, deployed).
  - `backend/skills_rd/` is **Offline R&D** (notebooks, experimental scripts, backtesting scratchpads).
  - Production code in `backend/app/` must **NEVER** import from `backend/skills_rd/`.
- **Pragmatic Quant Roadmap (Locked)**:
  - **Phase 1 (Complete)**: End-to-End Skeleton — Rule-based `ema_pullback` + `risk_gate`, Supabase Realtime (`kairo_*`), LINE Flex, mobile-first Next.js 15 terminal.
  - **Phase 2 (Active)**: Real Market Data (`yfinance` US + Binance Public REST Crypto) + Macro Regime Gate (`SPY` / `BTCUSDT` EMA30/90) + Rule-Based Backtester. Still 100% Pure Python rule-based (no ML/LLM yet).
  - **Phase 3**: LLM Catalyst Analysis with structured Bull/Bear JSON + Overnight/Intraday Gap Guardrail.
  - **Phase 4**: ML Meta-Labeling filter (LightGBM) + Skill Registry + Paper Trade Ledger.

---

## 3. Frontend Design System Lock (Adapted from TFA)
- **Stack**: Next.js App Router + React + TypeScript + **pure Tailwind CSS v4** (zero third-party UI or chart kits).
- **Dark-First Terminal Palette**:
  - Canvas: `#09090B` (with subtle `32px` hairline grid)
  - Primary Card Surface: `#111113`
  - Elevated Surface / Tracks: `#18181B`
  - Hairline Borders / Dividers: `#27272A` (`zinc-800`, prefer `divide-y divide-zinc-800/70` over nested box-in-box borders)
  - Semantic Data Colors (data only—zero neon glows/gradients on UI chrome): Positive `#10B981` (`emerald-500`), Negative `#F43F5E` (`rose-500`), Caution `#F59E0B` (`amber-500`).
- **Typography**:
  - UI / Body: `IBM_Plex_Sans_Thai`
  - Monospace / Telemetry: `JetBrains_Mono`
  - Numerals: `tabular-nums` mandatory on all prices, percentages, R:R ratios, probabilities, and timestamps.

---

## 4. Gemini API & Model Governance (Phase 10+)
- **SDK Mandate**: MUST use the official `google-genai` Python SDK (`from google import genai`, `google-genai >= 3.8.0`). Strictly **FORBID** the deprecated `google-generativeai` package (`import google.generativeai`) and deprecated model families (`gemini-2.5-*`, `gemini-2.0-*`, `gemini-1.5-*`).
- **API Pattern**: Prefer structured outputs (`response_schema` / Pydantic models) and Interactions API (`client.interactions.create`) or standard `client.models.generate_content` patterns per the `gemini-api-dev` skill guidelines.
- **2-Tier Model Routing Standard**:
  - **Tier 1 (Worker — High Volume, 1,000 req/day free quota)**: Primary `gemini-3.5-flash-lite` (exact model ID verified via `google-genai` / env override), Fallback `gemini-3.1-flash-lite`. Reserved for Bull/Bear debate, catalyst summarization, and post-mortem reflective memory.
  - **Tier 2 (Final Judge — High Reasoning, 60 req/day free quota)**: Primary `gemini-4-hydrogen` (env-configurable model ID), Fallbacks `gemini-3.8-flash` -> `gemini-3.6-flash`. Enforces per-model caps (`4 RPM` and `18 RPD` per model) and proactively auto-routes to `gemini-3.8-flash` without blocking execution when `gemini-4-hydrogen` approaches burst RPM or daily quota. Strictly reserved for Final Portfolio Judge decisions ONLY after deterministic math and ML gates pass.
- **No Hardcoded Model Strings**: All model IDs must be centrally configured in `backend/app/core/config.py` (with environment variable overrides) so aliases can be swapped without code changes.
- **Zero-Emoji Rule**: Strictly no emojis in UI, code, logs, or documentation.
- **AST Isolation Rule**: `backend/app/engine/` must remain strictly isolated from `backend/skills_rd/` (production engine code must never import from `skills_rd`).

## Shared Outbox Protocol (Ken -> Antigravity)
1. Whenever the user says `"pull outbox"`, `"run outbox"`, or `"sync with Ken"`, read Section 7 of `"Kairo — Master Baseline & Shared State (Ken x Antigravity)"` via Google Drive integration or fallback CLI (`uv run --directory backend --python-preference only-system python scripts/sync_ken_bridge.py --pull-outbox`).
2. Pick the highest-priority task with `Status: READY` (in ID order: `OB-01`, `OB-02`, ...).
3. Set its Status to `IN_PROGRESS` before editing code; upon passing all verification gates, set Status to `DONE` (with commit hash, release tag if applicable, and verification summary) and append a 1-row entry to Section 6 Sync Log.
4. Never modify `backend/app/engine/` when a task specifies `backend/skills_rd/` ONLY (verify 0 bytes diff in `backend/app/engine/`).
