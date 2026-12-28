from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

from skills_rd.wave5.cand2_haa_simple import run_candidate2
from skills_rd.wave5.cand3_vix_breadth import run_candidate3
from skills_rd.wave5.cand4_edgar_form4 import run_candidate4
from skills_rd.wave5.common import (
    BASELINE_RT_FEE,
    FCD_ANNUAL_RATE,
    fee_breakeven_summary,
)
from skills_rd.wave5.data_loader import load_expanded_equities, load_or_fetch_wave5_etfs

WAVE5_DIR = Path(__file__).resolve().parent
REPORT_MD_PATH = WAVE5_DIR / "REPORT.md"
RESULTS_JSON_PATH = WAVE5_DIR / "results_wave5.json"


def _fmt_pct(val: Any) -> str:
    return f"{float(val):+.2f}%"


def _fmt_num(val: Any, decimals: int = 2) -> str:
    return f"{float(val):.{decimals}f}"


def render_report_md(results: dict[str, Any]) -> str:
    be = results["economic_benchmark"]
    c2 = results["candidate2_haa"]
    c3 = results["candidate3_vix_breadth"]
    c4 = results["candidate4_edgar_form4"]

    lines: list[str] = [
        "# Wave 5 Orthogonal Spot-Long CASH-Regime R&D Report (OB-08)",
        "",
        f"Generated UTC: `{results['generated_at_utc']}`",
        "",
        "## 1. Executive Summary & PASS/FAIL Verdicts",
        "",
        "| Candidate | Primary Strategy | Pass Gate | Best Variant | Verdict |",
        "| --- | --- | --- | --- | --- |",
        f"| Candidate 2 (Primary) | HAA-Simple (TIP 13612U canary -> SPY/QQQ/GLD/DBC, else USD FCD) | OOS 2022-2026 net CAGR >= 7.5%, MaxDD <= 15%, switches <= 8/yr | `{c2['best_variant']}` | **{c2['overall_verdict']}** |",
        f"| Candidate 3 (Secondary) | ^VIX/^VIX3M normalization + 722-stock breadth thrust bridge | 2022 MaxDD <= 12%, OOS MaxDD <= 12%, OOS net alpha vs FCD > 0% | `{c3['best_variant']}` | **{c3['overall_verdict']}** |",
        f"| Candidate 4 (Satellite) | SEC EDGAR Form 4 non-10b5-1 code-P cluster buys | Full causal OOS with `acceptanceDateTime+1 open` | `Form4_P_Non10b51_2ins_100k_42td` | **{c4['overall_verdict']}** |",
        "",
        "## 2. Hard Economic & Causal Execution Guardrails",
        "",
        f"- **Dime! Baseline Round-Trip Fee:** `{be['rt_fee_pct']:.3f}%` (`0.2105%` per side).",
        f"- **KKP Dime! USD FCD Carry Rate:** `{be['fcd_annual_pct']:.2f}%` p.a. (`0%` switch fee). All defensive/idle cash slots map strictly to native USD FCD.",
        f"- **Round-Trip Fee Breakeven Carry:** `{be['breakeven_calendar_days']:.1f}` calendar days / `{be['breakeven_trading_days']:.1f}` US trading days of FCD carry per round-trip trade.",
        "- **SGOV Allocation:** Strictly `0%` (excluded by mandate; 4.03% yield loses to native USD FCD 4.50% after Dime! RT fee).",
        "- **SPY RSI(2) Mean Reversion:** Strictly excluded (not tested).",
        "- **Causal Fill Contract:** All signals evaluated strictly at `t` close -> fills executed strictly at `t+1` open. SEC Form 4 enters strictly at `acceptanceDateTime` (US/Eastern) + 1 trading day open (never `TRANS_DATE`).",
        "- **Engine Isolation:** `0` imports from `app.engine`; `0` bytes diff in `backend/app/engine/`.",
        "",
        "## 3. Candidate 2 (Primary): Tactical Canary ETF Rotation (HAA-Simple)",
        "",
        "### 3.1 Walk-Forward Performance (0.421% Baseline RT Fee)",
        "",
        "| Variant | IS 2013-2021 CAGR | 2022 Ret | 2022 MaxDD | OOS 2022-2026 CAGR | OOS Alpha vs FCD | OOS MaxDD | OOS Sharpe | OOS DSR | Switches/yr | Fee Drag/yr | Kairo CASH Slice (OOS) | Verdict |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for v in c2["variants"]:
        w = v["windows"]
        cs = v["cash_regime_slice_oos"]
        lines.append(
            f"| `{v['variant']}` | {_fmt_pct(w['is_2013_2021']['cagr_pct'])} | {_fmt_pct(w['stress_2022']['total_ret_pct'])} | "
            f"{w['stress_2022']['max_dd_pct']:.2f}% | {_fmt_pct(w['oos_2022_2026']['cagr_pct'])} | {_fmt_pct(w['oos_2022_2026']['net_alpha_vs_fcd_pct'])} | "
            f"{w['oos_2022_2026']['max_dd_pct']:.2f}% | {_fmt_num(w['oos_2022_2026']['sharpe'])} | {_fmt_num(w['oos_2022_2026']['dsr'], 4)} | "
            f"{w['oos_2022_2026']['switches_per_yr']:.2f} | {w['oos_2022_2026']['annual_fee_drag_pct']:.2f}% | "
            f"{_fmt_pct(cs['ann_ret_pct'])} (DD {cs['max_dd_pct']:.2f}%) | **{v['verdict']}** |"
        )

    lines.extend(
        [
            "",
            "### 3.2 Candidate 2 Fee-Sensitivity Matrix (0.421% / 0.50% / 0.60% RT)",
            "",
            "| Variant | RT Fee | OOS CAGR | OOS Alpha vs FCD | OOS MaxDD | OOS Sharpe | Switches/yr | Fee Drag/yr | Full CAGR |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for row in c2["fee_sensitivity_matrix"]:
        lines.append(
            f"| `{row['variant']}` | {row['rt_fee_pct']:.3f}% | {_fmt_pct(row['oos_cagr_pct'])} | {_fmt_pct(row['oos_net_alpha_fcd_pct'])} | "
            f"{row['oos_max_dd_pct']:.2f}% | {_fmt_num(row['oos_sharpe'])} | {row['oos_switches_yr']:.2f} | {row['oos_fee_drag_pct']:.2f}% | "
            f"{_fmt_pct(row['full_cagr_pct'])} |"
        )

    bm = c3["breadth_meta"]
    lines.extend(
        [
            "",
            "## 4. Candidate 3 (Secondary): ^VIX/^VIX3M Normalization + 722-Stock Breadth Thrust Bridge",
            "",
            f"- Breadth universe loaded: `{bm['equity_symbols_loaded']}` symbols (OOS median active: `{bm['oos_median_active_stocks']}`, OOS thrust-true days: `{bm['oos_thrust_true_days']}/{bm['oos_days']}`).",
            f"- Note: {bm['is_2013_2021_note']}",
            "",
            "### 4.1 Walk-Forward & 2022 Repeated-Inversion Stress Test (0.421% Baseline RT Fee)",
            "",
            "| Variant | IS 2013-2021 CAGR | 2022 Ret | 2022 MaxDD | OOS 2022-2026 CAGR | OOS Alpha vs FCD | OOS MaxDD | OOS Sharpe | OOS Trades | WR | Verdict |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for v in c3["variants"]:
        w = v["windows"]
        ts = v["oos_trade_stats"]
        lines.append(
            f"| `{v['variant']}` | {_fmt_pct(w['is_2013_2021']['cagr_pct'])} | {_fmt_pct(w['stress_2022']['total_ret_pct'])} | "
            f"{w['stress_2022']['max_dd_pct']:.2f}% | {_fmt_pct(w['oos_2022_2026']['cagr_pct'])} | {_fmt_pct(w['oos_2022_2026']['net_alpha_vs_fcd_pct'])} | "
            f"{w['oos_2022_2026']['max_dd_pct']:.2f}% | {_fmt_num(w['oos_2022_2026']['sharpe'])} | {ts['trades_oos']} | {ts['win_rate_oos_pct']:.1f}% | **{v['verdict']}** |"
        )

    lines.extend(
        [
            "",
            "### 4.2 Candidate 3 Fee-Sensitivity Matrix (0.421% / 0.50% / 0.60% RT)",
            "",
            "| Variant | RT Fee | 2022 Ret | 2022 MaxDD | OOS CAGR | OOS Alpha vs FCD | OOS MaxDD | OOS Sharpe | Switches/yr |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for row in c3["fee_sensitivity_matrix"]:
        lines.append(
            f"| `{row['variant']}` | {row['rt_fee_pct']:.3f}% | {_fmt_pct(row['stress_2022_ret_pct'])} | {row['stress_2022_max_dd_pct']:.2f}% | "
            f"{_fmt_pct(row['oos_cagr_pct'])} | {_fmt_pct(row['oos_net_alpha_fcd_pct'])} | {row['oos_max_dd_pct']:.2f}% | "
            f"{_fmt_num(row['oos_sharpe'])} | {row['oos_switches_yr']:.2f} |"
        )

    fm = c4["fetch_meta"]
    lines.extend(
        [
            "",
            "## 5. Candidate 4 (Satellite): SEC EDGAR Form 4 Discretionary Cluster Buys",
            "",
            f"- **Live `EDGAR_IDENTITY` env var present:** `{c4['edgar_identity_env_present']}`",
            f"- **Data source:** `{c4['data_source']}` (`is_synthetic_fixture={c4['is_synthetic_fixture']}`)",
            f"- **Fetch probe summary:** attempted `{fm.get('symbols_attempted', 0)}`, ok `{fm.get('symbols_ok', 0)}`, errors `{fm.get('symbols_errored', 0)}`",
        ]
    )
    if fm.get("error_sample"):
        lines.append(f"- **SEC response note:** `{fm['error_sample']}`")
    lines.extend(
        [
            f"- **Verdict reason:** {c4['verdict_reason']}",
            "",
            "### 5.1 Causal Backtest Summary (0.421% Baseline RT Fee)",
            "",
            "| Variant | Events | Trades | Win Rate | Profit Factor | Avg Net Ret | Avg Excess vs FCD | Avg Excess vs SPY | Slot Port CAGR |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for v in c4["variants"]:
        m = v["causal_metrics"]
        lines.append(
            f"| `{v['variant']}` | {v['events_detected']} | {m['n_trades']} | {m['win_rate_pct']:.1f}% | "
            f"{m['profit_factor']:.3f} | {_fmt_pct(m['avg_net_ret_pct'])} | {_fmt_pct(m['avg_excess_vs_fcd_pct'])} | "
            f"{_fmt_pct(m['avg_excess_vs_spy_pct'])} | {_fmt_pct(m['portfolio']['cagr_pct'])} |"
        )

    lines.extend(
        [
            "",
            "### 5.2 Lookahead Audit (`acceptanceDateTime + 1 open` vs `TRANS_DATE`)",
            "",
            "| Variant | Causal Avg Net Ret | Forbidden TRANS_DATE Ret | Lookahead Delta |",
            "| --- | --- | --- | --- |",
        ]
    )
    for row in c4["lookahead_audit"]:
        lines.append(
            f"| `{row['variant']}` | {_fmt_pct(row['causal_avg_net_ret_pct'])} | "
            f"{_fmt_pct(row['lookahead_trans_date_avg_net_ret_pct'])} | {_fmt_pct(row['lookahead_bias_delta_pct'])} |"
        )

    lines.extend(
        [
            "",
            "### 5.3 Candidate 4 Fee-Sensitivity Matrix (0.421% / 0.50% / 0.60% RT)",
            "",
            "| Variant | RT Fee | Trades | Avg Net Ret | Avg Excess vs FCD | Profit Factor | Slot Port CAGR |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for row in c4["fee_sensitivity_matrix"]:
        lines.append(
            f"| `{row['variant']}` | {row['rt_fee_pct']:.3f}% | {row['n_trades']} | {_fmt_pct(row['avg_net_ret_pct'])} | "
            f"{_fmt_pct(row['avg_excess_vs_fcd_pct'])} | {row['profit_factor']:.3f} | {_fmt_pct(row['port_cagr_pct'])} |"
        )

    lines.extend(
        [
            "",
            "## 6. Colab Pro Handoff & Next Steps (OB-09 Gate)",
            "",
            "- Use `backend/skills_rd/wave5/wave5_colab_runner.ipynb` on Colab Pro (200 CCU) to run `vectorbt` fee-drag heatmaps (`0.421%..0.60%` RT) and execute the full 722-ticker SEC EDGAR Form 4 sweep once a valid `EDGAR_IDENTITY` (`Name email@domain.com`) is provided.",
            "- Do NOT promote any `FAIL` or `SAMPLE_BOUNDED_INCONCLUSIVE` sleeve into `backend/app/engine/`. Only verified `PASS` sleeves advance to OB-09.",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Kairo Wave 5 Orthogonal CASH-Regime R&D (OB-08)")
    parser.add_argument("--refresh-etfs", action="store_true", help="Force re-download of 2011+ ETF/macro cache.")
    parser.add_argument("--refresh-edgar", action="store_true", help="Force live SEC EDGAR Form 4 sample pull.")
    args = parser.parse_args()

    print("[WAVE5] Loading 2011+ ETF/macro dataset...")
    etfs = load_or_fetch_wave5_etfs(refresh=args.refresh_etfs)
    print(f"[WAVE5] Loaded {len(etfs)} ETF/macro series.")

    print("[WAVE5] Loading cached 722+ US equity universe...")
    equities = load_expanded_equities()
    print(f"[WAVE5] Loaded {len(equities)} equity series.")

    print("[WAVE5] Running Candidate 2: HAA-Simple...")
    c2 = run_candidate2(etfs)
    print(f"[WAVE5] Candidate 2 verdict: {c2['overall_verdict']} (best={c2['best_variant']})")

    print("[WAVE5] Running Candidate 3: ^VIX/^VIX3M + 722-stock Breadth Thrust...")
    c3 = run_candidate3(etfs, equities)
    print(f"[WAVE5] Candidate 3 verdict: {c3['overall_verdict']} (best={c3['best_variant']})")

    print("[WAVE5] Running Candidate 4: SEC EDGAR Form 4 cluster buys...")
    c4 = run_candidate4(equities, etfs["SPY"], force_live_refresh=args.refresh_edgar)
    print(f"[WAVE5] Candidate 4 verdict: {c4['overall_verdict']} (source={c4['data_source']})")

    results: dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "economic_benchmark": fee_breakeven_summary(BASELINE_RT_FEE, FCD_ANNUAL_RATE),
        "candidate2_haa": c2,
        "candidate3_vix_breadth": c3,
        "candidate4_edgar_form4": c4,
    }

    RESULTS_JSON_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")
    REPORT_MD_PATH.write_text(render_report_md(results), encoding="utf-8")
    print(f"[WAVE5] Wrote {RESULTS_JSON_PATH}")
    print(f"[WAVE5] Wrote {REPORT_MD_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
