---
name: kairo-frontend-verify
description: Runbook for Kairo frontend verification including typecheck, Next.js build, token-lean playwright-cli checks on Edge, zero passive Railway wakeup verification, and Dual-Theme UI rules. Use when modifying or verifying frontend pages and components.
---

# Kairo Frontend Verification Runbook

## Typecheck & Production Build
```powershell
npm.cmd --prefix frontend run typecheck
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
npm.cmd --prefix frontend run build
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
```

## Token-Lean Browser Verification (`playwright-cli` + Edge)
Always target Microsoft Edge (`--browser msedge`). Do not use `--browser chrome` or `--browser chromium`.

```powershell
# Start or verify dev/prod server separately, then inspect with playwright-cli
playwright-cli open --browser=msedge --config=.agents/playwright-cli.json http://127.0.0.1:3000/desk
playwright-cli snapshot
playwright-cli console warning
playwright-cli requests
playwright-cli resize 1440 900
playwright-cli snapshot
playwright-cli resize 390 844
playwright-cli snapshot
playwright-cli close
```

If global `playwright-cli` is unavailable, invoke `npx.cmd -y @playwright/cli@latest` with the same arguments.

## Required /desk Smoke Checklist
1. Routes tested: `/desk` (desktop `1440x900` and mobile `390x844`), `?demo=active`, and `?demo=cash`.
2. Zero console errors and zero uncaught page exceptions.
3. Zero horizontal overflow at both `1440px` and `390px`.
4. Exact `EMA90` parity between Gate 2 Macro Regime card and 60D SPY sparkline legend.
5. Zero passive Railway requests in `playwright-cli requests` output.
6. CASH Radar Preview renders `ON DECK` watchlist-only badge with no actionable buy trigger.

## Design System Invariants
- Stack: Next.js App Router + React + TypeScript + pure Tailwind CSS v4.
- Dual-Theme: Obsidian dark (`#09090B` canvas, `#111113` card, `#18181B` elevated, `#27272A` hairline) and Ivory & Champagne Gold light.
- Semantic data colors only: `#10B981` positive, `#F43F5E` negative, `#F59E0B` caution. Zero neon chrome.
- Typography: `IBM_Plex_Sans_Thai` (UI), `JetBrains_Mono` (telemetry), `tabular-nums` mandatory on all prices, percentages, ratios, and timestamps.
- Strictly zero emojis in UI copy, logs, and labels.
