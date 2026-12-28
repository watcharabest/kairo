---
name: kairo-backend-test
description: Runbook for Kairo backend Python 3.12 verification via uv pytest, AST isolation checks, Railway 512MB RSS checks, and Ken Bridge CLI operations. Use when testing backend code, checking engine isolation, or syncing the Master Doc/Telemetry Sheet.
---

# Kairo Backend Testing & Ken Bridge Runbook

## Full Test Suite
```powershell
uv run --directory backend --python-preference only-system python -m pytest
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
```

## Targeted Tests & AST Isolation
```powershell
uv run --directory backend --python-preference only-system python -m pytest tests/test_skill_registry.py -k ast_guardrail
uv run --directory backend --python-preference only-system python -m pytest tests/test_v0101_cash_radar_preview.py
uv run --directory backend --python-preference only-system python -m pytest tests/test_ob07_hooks.py
```

## Hygiene Checks (BOM, Emoji, Engine Diff)
```powershell
git diff --name-only backend/app/engine/
uv run --directory backend --python-preference only-system python ../.agents/hooks/ast_guard.py --repo-root . --check-diff
```

## Ken Bridge CLI
Use `backend/scripts/sync_ken_bridge.py` with `--skip-if-unconfigured` when running in CI or unconfigured environments.

```powershell
# Pull Section 7 Outbox
uv run --directory backend --python-preference only-system python scripts/sync_ken_bridge.py --pull-outbox --skip-if-unconfigured

# Update OB-XX status (auto-runs best-effort IDE_Usage_Stats sync)
uv run --directory backend --python-preference only-system python scripts/sync_ken_bridge.py --set-outbox-status --task OB-07 --status DONE --note "<sha>, summary" --skip-if-unconfigured

# Append Section 6 Sync Log row
uv run --directory backend --python-preference only-system python scripts/sync_ken_bridge.py --mode doc-log --milestone "<title>" --summary "<concise zero-emoji summary>" --skip-if-unconfigured

# Sync local agy-capsule IDE usage stats only
uv run --directory backend --python-preference only-system python scripts/sync_ken_bridge.py --mode ide-usage --dry-run
```

## Environment Constraints
- Always use `uv run --directory backend --python-preference only-system python -m <tool>` (PSF Python 3.12).
- Never run bare `pip` or system Python 3.14.
- Never install `scikit-learn`, `shap`, or `curl_cffi`.
- Zero emojis in tests, logs, scripts, and Sync Log entries.
