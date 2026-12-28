---
name: kairo-github-cli
description: Runbook for CLI-first GitHub operations using the native gh CLI instead of GitHub MCP. Use when inspecting Actions workflow runs, logs, dispatching workflows, checking PRs/issues, or managing releases.
---

# Kairo GitHub CLI Runbook (Replaces GitHub MCP)

Using native `gh` CLI avoids bloated GitHub MCP tool schemas and saves 60-90% context tokens per session.

## Installation Check
```powershell
Get-Command gh -ErrorAction SilentlyContinue
if (-not $?) { Write-Output "Install with: winget install --id GitHub.cli" }
gh auth status
```

## Common Workflow Commands
```powershell
# List recent Actions runs
gh run list --limit 10

# Inspect a failed run's logs
gh run view <run-id> --log-failed

# Manually dispatch Kairo workflows
gh workflow run kairo-scan.yml -f market=US -f dry_run=true
gh workflow run kairo-enrichment.yml -f symbols=NVDA,MSFT -f max_symbols=5 -f dry_run=true
gh workflow run kairo-ken-bridge.yml -f dry_run=true

# Inspect pull requests and issues
gh pr list --state open
gh issue list --state open

# Inspect release tags
gh release list --limit 5
```

## PowerShell 5.1 Reminders
- Never use `&&`, `||`, or `??`. Use `;` and check `$LASTEXITCODE`.
- Pass explicit `--repo watcharabest/kairo` if running outside the repository root.
- Zero emojis in PR titles, issue comments, and release notes.
