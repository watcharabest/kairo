# Kairo Agent Rules

Compact always-on invariants for Kairo (US-only Spot LONG Conviction Desk). Keep this file lean (<24KB platform cap); consult progressive skills below for detailed runbooks.

## Active Production Baseline (v1.0.0)
- Universe: `U2_EXPANDED_ATR2` (722 liquid US equities; ADV$ >= $5M, Close >= $10, ATR% >= 2.0%), `U1_BASELINE` rollback available.
- Regime Gate: strict 2-State SPY Macro Gate (`SPY Close > EMA20` and `SPY EMA30 > EMA90`).
- Ranker: `R5_CALM_PULLBACK_COMPOSITE` with `(-dist_ema20_atr, symbol)` tie-break.
- Exits: Pure 3-Exit (`SL = entry - 2.0*ATR14`, `TP = entry + 5.0*ATR14`, `Time-Stop = 25 US trading days`).
- Shield: `09 Earnings Shield (K=5 US trading days)` on shortlisted candidates only.
- Orthogonal Sleeve: `HAA_Top2_PosFilter` (`TIP` 13612U canary > 0 -> top 2 of `{SPY, QQQ, GLD, DBC}`, else native USD FCD 4.50% p.a.) running strictly isolated from locked R5/SPY gate rules.
- Institutional Risk: deterministic clamp-to-cash sizing (`institutional_risk.py`) + append-only SHA-256 hash-chained audit ledger (`audit_ledger.py` / `kairo_audit_ledger`).
- Operational Hub: 3-tab nav (`Desk`, `Office`, `Settings`); `/monitor` redirects to `/office` (with collapsible 5-tab telemetry deck below `LivingOfficeCanvas`) and `/picks` redirects to `/desk`.
- CASH Mode: `enable_cash_radar_preview=True` surfaces Top 5 read-only previews tagged `radar_only=True` / `BLOCKED_BY_GATE_2` with 0 actionable BUY picks and 0 BUY LINE alerts.
- Default CASH carry: KKP Dime! USD FCD 4.50% p.a. (round-trip fee friction: `0.421%`).
- `SHADOW_CORE`: frozen (`enable_shadow_core_entries=False`); open positions settle naturally.
- Crypto crons and pipelines are permanently decommissioned.

## Strict AST Isolation & Engine Lock
- `backend/app/engine/` is locked production code.
- `backend/app/engine/` MUST NEVER import from `backend/skills_rd/`.
- Do NOT modify any file inside `backend/app/engine/` unless a task explicitly authorizes a production promotion.
- Do NOT relax, skip, or gut existing tests.
- Keep offline R&D strictly inside `backend/skills_rd/` (never import `app.engine` in isolated wave scripts).

## Windows PowerShell 5.1 Rules
- Shell is Windows PowerShell 5.1 ONLY. NEVER use `&&`, `||`, or `??`. Use `;` and check `$LASTEXITCODE`.
- NEVER write JSON or UTF-8 files with `Set-Content -Encoding UTF8` (writes BOM). Use `write_file`/`edit_file`, Node `fs.writeFileSync(..., "utf8")`, Python `encoding="utf-8"`, or `[System.IO.File]::WriteAllText($p, $c, (New-Object System.Text.UTF8Encoding($false)))`.
- Node: ALWAYS use `npm.cmd` and `npx.cmd` (never bare `npm` or `npx`).
- Python: ALWAYS use `uv run --directory backend --python-preference only-system python -m <tool>` (PSF Python 3.12). NEVER invoke bare `pip` or system Python 3.14.
- Playwright: ALWAYS pass `--browser msedge`.

## Zero-Emoji & Forbidden Dependencies
- ZERO emojis anywhere in code, SQL, docs, logs, hooks, UI copy, or commit messages.
- Forbidden packages: NEVER install `scikit-learn`, `shap`, or `curl_cffi`.

## Resource Budgets & LLM Governance
- Railway: 512MB RAM limit (`sleepApplication=true`). Target active scan RSS < 250MB. Zero passive Railway wakeups from frontend pages or `/api/sniper-preflight`.
- Vercel Hobby / Supabase Free: read-only frontend hydrates exclusively from Supabase + Realtime + `/api/market/live-quotes`.
- Gemini SDK: official `google-genai` only; centralize model IDs in `backend/app/core/config.py` (no hardcoded model strings).
- Strictly 0 LLM calls on `U2_EXPANDED_ATR2`, CASH Radar Preview, and `SHADOW_LAB`.
- Supabase migrations: author idempotent SQL under `supabase/migrations/` for review before applying.

## Progressive Skills Directory
Load only the skill relevant to the current task:

| Skill | Path | Purpose |
| :--- | :--- | :--- |
| `kairo-backend-test` | `.agents/skills/kairo-backend-test/SKILL.md` | Backend `uv` pytest, AST isolation, RSS checks, and Ken Bridge CLI |
| `kairo-frontend-verify` | `.agents/skills/kairo-frontend-verify/SKILL.md` | Frontend typecheck, build, `playwright-cli --browser msedge`, Dual-Theme QA |
| `kairo-gha-enrichment` | `.agents/skills/kairo-gha-enrichment/SKILL.md` | Public GHA enrichment, OHLCV/macro fallbacks, EDGAR scanner, Time Machine MC |
| `kairo-github-cli` | `.agents/skills/kairo-github-cli/SKILL.md` | CLI-first GitHub operations via `gh` CLI (replacing GitHub MCP) |
| `kairo-mcp-hygiene` | `.agents/skills/kairo-mcp-hygiene/SKILL.md` | Slim MCP configuration and read-only Supabase dev/branch setup |
