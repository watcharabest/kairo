---
name: kairo-mcp-hygiene
description: Runbook for Kairo's CLI-first slim MCP configuration (60-90% token savings), replacing GitHub MCP and Playwright MCP with native CLIs and restricting Supabase MCP to read-only database/docs on a dev branch ref. Use when auditing or applying MCP settings.
---

# Kairo Slim MCP Hygiene Runbook

## Token-Savings Architecture
- **GitHub MCP**: Removed. Use native `gh` CLI + `.agents/skills/kairo-github-cli/SKILL.md`.
- **Playwright MCP**: Removed. Use `playwright-cli --browser msedge` + `.agents/skills/kairo-frontend-verify/SKILL.md`.
- **Supabase MCP**: Restricted strictly to `read_only=true` and `features=database,docs`, pointed ONLY at a dev/branch project ref (never production `azqzbuwbmvmlxgnphwsx`).

## Dry-Run & Apply Script
Use `.agents/scripts/apply-slim-mcp.ps1` (Windows PowerShell 5.1 safe, writes UTF-8 without BOM):

```powershell
# Preview changes without modifying global config
powershell -ExecutionPolicy Bypass -File .agents/scripts/apply-slim-mcp.ps1 -DryRun

# Apply to global Antigravity MCP config using a dedicated dev/branch ref
powershell -ExecutionPolicy Bypass -File .agents/scripts/apply-slim-mcp.ps1 -DevProjectRef "<your-dev-branch-ref>" -DryRun:$false
```

The script refuses to apply when `-DevProjectRef` is empty or matches production ref `azqzbuwbmvmlxgnphwsx`. Unrelated local MCP servers (such as `artemis`) are preserved.
