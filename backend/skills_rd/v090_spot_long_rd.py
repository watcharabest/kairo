from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys
from typing import Any

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.services.market_data import DEFAULT_US_WATCHLIST  # noqa: E402

from skills_rd.v090_archetypes import (  # noqa: E402
    ARCHETYPE_NAMES,
    SUB_FACTOR_KEYS,
    build_benchmark_context,
)
from skills_rd.v090_data import (  # noqa: E402
    IS_END_ISO,
    IS_START_ISO,
    OOS_END_ISO,
    OOS_START_ISO,
    OUTPUT_DIR,
    audit_dataset,
    load_or_fetch_v090_data,
)
from skills_rd.v090_simulator import (  # noqa: E402
    compute_monotonicity,
    compute_portfolio_metrics,
    compute_us_breakeven_notional,
    crypto_spot_cost,
    precompute_signals,
    run_all_signals,
    run_single_slot_independent,
    run_single_slot_unified,
    us_dime_cost,
)

RESULTS_JSON_PATH = OUTPUT_DIR / "v090_wave1_spot_long_rd_results.json"
SUMMARY_CSV_PATH = OUTPUT_DIR / "v090_wave1_spot_long_rd_summary.csv"
REPORT_MD_PATH = OUTPUT_DIR / "v090_wave1_spot_long_rd_report.md"

IS_DAYS = 640.0   # 2024-04-01 to 2025-12-31
OOS_DAYS = 353.0  # 2026-01-01 to 2026-12-19


def _fmt_drag(val: float | None) -> str:
    if val is None:
        return "N/A (Gross<=0)"
    return f"{val:.1f}%"


def _fmt_flag(m: dict[str, Any]) -> str:
    return f"{m['trades']}*" if m.get("low_n_flag") else str(m["trades"])


def _fmt_exits(m: dict[str, Any]) -> str:
    ex = m.get("exit_mix") or {}
    return f"TP:{ex.get('TP_HIT', 0)}/SL:{ex.get('SL_HIT', 0)}/BE:{ex.get('BE_SCRATCH', 0)}/TS:{ex.get('TIME_STOP', 0)}"


def run_study(*, refresh_cache: bool = False) -> dict[str, Any]:
    data = load_or_fetch_v090_data(refresh=refresh_cache)
    audit = audit_dataset(data)

    us_all: dict[str, list[dict[str, Any]]] = data.get("us_1d") or {}
    crypto_1d: dict[str, list[dict[str, Any]]] = data.get("crypto_1d") or {}
    us_uni = {k: v for k, v in us_all.items() if k in DEFAULT_US_WATCHLIST}
    spy_1d = us_all.get("SPY") or []
    btc_1d = crypto_1d.get("BTCUSDT") or []

    us_bench = build_benchmark_context("US", spy_1d)
    crypto_bench = build_benchmark_context("CRYPTO", btc_1d)

    # Primary cost configs ($184 notional)
    us_cost_184 = us_dime_cost(184.0, 5.0)
    cr_cost_184_20 = crypto_spot_cost(184.0, 0.20)
    cr_cost_184_40 = crypto_spot_cost(184.0, 0.40)

    # Precompute causal signals for IS and OOS for every archetype
    signals: dict[str, dict[str, dict[str, Any]]] = {}
    for arch in ARCHETYPE_NAMES:
        signals[arch] = {
            "US_IS": precompute_signals(
                archetype=arch, market="US", universe=us_uni, bench_contexts=us_bench,
                start_date=IS_START_ISO, end_date=IS_END_ISO,
            ),
            "US_OOS": precompute_signals(
                archetype=arch, market="US", universe=us_uni, bench_contexts=us_bench,
                start_date=OOS_START_ISO, end_date=OOS_END_ISO,
            ),
            "CRYPTO_IS": precompute_signals(
                archetype=arch, market="CRYPTO", universe=crypto_1d, bench_contexts=crypto_bench,
                start_date=IS_START_ISO, end_date=IS_END_ISO,
            ),
            "CRYPTO_OOS": precompute_signals(
                archetype=arch, market="CRYPTO", universe=crypto_1d, bench_contexts=crypto_bench,
                start_date=OOS_START_ISO, end_date=OOS_END_ISO,
            ),
        }

    # 1. Core Matrix: Control vs 3 Archetypes (All-Signals vs 1-Slot Independent vs 1-Slot Unified)
    core_matrix: dict[str, Any] = {}
    csv_rows: list[dict[str, Any]] = []
    oos_all_trades_by_arch: dict[str, dict[str, list[dict[str, Any]]]] = {}

    for arch in ARCHETYPE_NAMES:
        is_v0 = arch == "V0_BASELINE"
        default_ts_us = 7.0 if is_v0 else 14.0
        default_ts_cr = 7.0 if is_v0 else 14.0
        default_be = 1.0 if is_v0 else None
        cond_ts = is_v0

        arch_res: dict[str, Any] = {}
        oos_all_trades_by_arch[arch] = {}

        for split, win_days in (("IS", IS_DAYS), ("OOS", OOS_DAYS)):
            us_sig = signals[arch][f"US_{split}"]
            cr_sig = signals[arch][f"CRYPTO_{split}"]

            us_all_tr = run_all_signals(
                signals_by_date=us_sig, universe=us_uni, cost=us_cost_184,
                time_stop_days=default_ts_us, breakeven_r=default_be, conditional_time_stop=cond_ts,
            )
            us_1s_tr = run_single_slot_independent(
                signals_by_date=us_sig, universe=us_uni, cost=us_cost_184,
                time_stop_days=default_ts_us, breakeven_r=default_be, conditional_time_stop=cond_ts,
            )
            cr_all_tr = run_all_signals(
                signals_by_date=cr_sig, universe=crypto_1d, cost=cr_cost_184_20,
                time_stop_days=default_ts_cr, breakeven_r=default_be, conditional_time_stop=cond_ts,
            )
            cr_1s_tr = run_single_slot_independent(
                signals_by_date=cr_sig, universe=crypto_1d, cost=cr_cost_184_20,
                time_stop_days=default_ts_cr, breakeven_r=default_be, conditional_time_stop=cond_ts,
            )
            uni_1s_tr = run_single_slot_unified(
                us_signals=us_sig, crypto_signals=cr_sig,
                us_universe=us_uni, crypto_universe=crypto_1d,
                us_cost=us_cost_184, crypto_cost=cr_cost_184_20,
                time_stop_days=default_ts_us, breakeven_r=default_be, conditional_time_stop=cond_ts,
            )

            if split == "OOS":
                oos_all_trades_by_arch[arch]["US"] = us_all_tr
                oos_all_trades_by_arch[arch]["CRYPTO"] = cr_all_tr

            entries = [
                ("US", "ALL_SIGNALS", us_all_tr),
                ("US", "1SLOT_INDEP", us_1s_tr),
                ("CRYPTO", "ALL_SIGNALS", cr_all_tr),
                ("CRYPTO", "1SLOT_INDEP", cr_1s_tr),
                ("UNIFIED", "1SLOT_GLOBAL", uni_1s_tr),
            ]
            for mkt_lbl, mode_lbl, tr_list in entries:
                m = compute_portfolio_metrics(tr_list, starting_capital=184.0, window_days=win_days)
                key = f"{mkt_lbl}_{mode_lbl}_{split}"
                arch_res[key] = m
                csv_rows.append(
                    {
                        "archetype": arch,
                        "market": mkt_lbl,
                        "mode": mode_lbl,
                        "split": split,
                        "notional_usd": 184.0,
                        "trades": m["trades"],
                        "low_n": m["low_n_flag"],
                        "gross_exp_r": m["gross_exp_r"],
                        "net_exp_r": m["net_exp_r"],
                        "net_exp_pct": m["net_exp_pct"],
                        "gross_pf": m["gross_pf"],
                        "net_pf": m["net_pf"],
                        "total_net_pnl_usd": m["total_net_pnl_usd"],
                        "fee_drag_pct": m["fee_drag_pct_of_gross_profit"],
                        "win_rate_pct": m["win_rate_pct"],
                        "max_dd_pct": m["max_dd_pct"],
                        "avg_hold_days": m["avg_hold_days"],
                        "time_in_market_pct": m["time_in_market_pct"],
                    }
                )

        # Top-1 Lift vs All-Signals (OOS Net Exp R)
        arch_res["top1_lift_us_oos_r"] = round(
            arch_res["US_1SLOT_INDEP_OOS"]["net_exp_r"] - arch_res["US_ALL_SIGNALS_OOS"]["net_exp_r"], 4
        )
        arch_res["top1_lift_crypto_oos_r"] = round(
            arch_res["CRYPTO_1SLOT_INDEP_OOS"]["net_exp_r"] - arch_res["CRYPTO_ALL_SIGNALS_OOS"]["net_exp_r"], 4
        )
        core_matrix[arch] = arch_res

    # 2. Capital-Scaling Sensitivity (US $184 / $350 / $600 @ 5bps & 10bps; Crypto $184 @ 0.20% & 0.40% RT)
    capital_sensitivity: dict[str, Any] = {"US": {}, "CRYPTO": {}}
    for arch in ARCHETYPE_NAMES:
        is_v0 = arch == "V0_BASELINE"
        ts_d = 7.0 if is_v0 else 14.0
        be_r = 1.0 if is_v0 else None
        cond_ts = is_v0

        us_rows_sens: list[dict[str, Any]] = []
        for notional in (184.0, 350.0, 600.0):
            for slip_bps in (5.0, 10.0):
                cost = us_dime_cost(notional, slip_bps)
                tr_oos = run_single_slot_independent(
                    signals_by_date=signals[arch]["US_OOS"], universe=us_uni, cost=cost,
                    time_stop_days=ts_d, breakeven_r=be_r, conditional_time_stop=cond_ts,
                )
                m = compute_portfolio_metrics(tr_oos, starting_capital=notional, window_days=OOS_DAYS)
                be_notional = compute_us_breakeven_notional(tr_oos, fixed_rt_fee=1.18, slip_bps_per_side=slip_bps)
                us_rows_sens.append(
                    {
                        "notional_usd": notional,
                        "slip_bps_side": slip_bps,
                        "breakeven_notional_usd": be_notional,
                        **m,
                    }
                )
        capital_sensitivity["US"][arch] = us_rows_sens

        cr_rows_sens: list[dict[str, Any]] = []
        for rt_pct in (0.20, 0.40):
            cost = crypto_spot_cost(184.0, rt_pct)
            tr_oos = run_single_slot_independent(
                signals_by_date=signals[arch]["CRYPTO_OOS"], universe=crypto_1d, cost=cost,
                time_stop_days=ts_d, breakeven_r=be_r, conditional_time_stop=cond_ts,
            )
            m = compute_portfolio_metrics(tr_oos, starting_capital=184.0, window_days=OOS_DAYS)
            cr_rows_sens.append({"notional_usd": 184.0, "rt_cost_pct": rt_pct, **m})
        capital_sensitivity["CRYPTO"][arch] = cr_rows_sens

    # 3. Exit Structure (7d vs 14d Time-Stop) & Breakeven-Stop A/B Test (BE_OFF vs BE_1R) on OOS 1-Slot
    exit_ab: dict[str, Any] = {}
    for arch in ARCHETYPE_NAMES:
        exit_ab[arch] = {}
        for mkt, uni, cost in (("US", us_uni, us_cost_184), ("CRYPTO", crypto_1d, cr_cost_184_20)):
            sig = signals[arch][f"{mkt}_OOS"]
            variants: dict[str, Any] = {}
            for ts_d in (7.0, 14.0):
                for be_lbl, be_val in (("BE_OFF", None), ("BE_1R", 1.0)):
                    tr = run_single_slot_independent(
                        signals_by_date=sig, universe=uni, cost=cost,
                        time_stop_days=ts_d, breakeven_r=be_val, conditional_time_stop=False,
                    )
                    variants[f"TS{int(ts_d)}d_{be_lbl}"] = compute_portfolio_metrics(
                        tr, starting_capital=184.0, window_days=OOS_DAYS
                    )
            exit_ab[arch][mkt] = variants

    # 4. US Minimum ATR% Floor Viability Test (OOS All-Signals & 1-Slot at $184)
    us_atr_floor: dict[str, Any] = {}
    for arch in ("A1_RS_PULLBACK", "A2_VCP_BREAKOUT", "A3_MTF_MOMENTUM_CASH"):
        base_tr = oos_all_trades_by_arch[arch]["US"]
        floor_rows: list[dict[str, Any]] = []
        for min_atr in (0.0, 2.5, 3.5):
            sub = [t for t in base_tr if float(t["atr_pct"]) >= min_atr]
            m = compute_portfolio_metrics(sub, starting_capital=184.0, window_days=OOS_DAYS)
            floor_rows.append({"min_atr_pct": min_atr, **m})
        us_atr_floor[arch] = floor_rows

    # 5. Conviction Score & Sub-Factor OOS Monotonicity (Pooled across A1+A2+A3 OOS All-Signals)
    pooled_us_oos = (
        oos_all_trades_by_arch["A1_RS_PULLBACK"]["US"]
        + oos_all_trades_by_arch["A2_VCP_BREAKOUT"]["US"]
        + oos_all_trades_by_arch["A3_MTF_MOMENTUM_CASH"]["US"]
    )
    pooled_cr_oos = (
        oos_all_trades_by_arch["A1_RS_PULLBACK"]["CRYPTO"]
        + oos_all_trades_by_arch["A2_VCP_BREAKOUT"]["CRYPTO"]
        + oos_all_trades_by_arch["A3_MTF_MOMENTUM_CASH"]["CRYPTO"]
    )
    monotonicity = {
        "US_OOS_POOLED": compute_monotonicity(pooled_us_oos),
        "CRYPTO_OOS_POOLED": compute_monotonicity(pooled_cr_oos),
        "COMBINED_OOS_POOLED": compute_monotonicity(pooled_us_oos + pooled_cr_oos),
    }

    results = {
        "audit": audit,
        "core_matrix": core_matrix,
        "capital_sensitivity": capital_sensitivity,
        "exit_ab": exit_ab,
        "us_atr_floor": us_atr_floor,
        "monotonicity": monotonicity,
    }

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS_JSON_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")

    if csv_rows:
        with SUMMARY_CSV_PATH.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(csv_rows[0].keys()))
            writer.writeheader()
            writer.writerows(csv_rows)

    report_md = build_markdown_report(results)
    REPORT_MD_PATH.write_text(report_md, encoding="utf-8")
    return results


def _determine_verdict(results: dict[str, Any]) -> tuple[str, list[str]]:
    cm = results["core_matrix"]
    us_best = max(
        ((a, cm[a]["US_1SLOT_INDEP_OOS"]) for a in ARCHETYPE_NAMES if a != "V0_BASELINE"),
        key=lambda x: x[1]["net_exp_r"],
    )
    cr_best = max(
        ((a, cm[a]["CRYPTO_1SLOT_INDEP_OOS"]) for a in ARCHETYPE_NAMES if a != "V0_BASELINE"),
        key=lambda x: x[1]["net_exp_r"],
    )
    us_viable = us_best[1]["net_exp_r"] > 0.05 and us_best[1]["net_pf"] > 1.15 and us_best[1]["trades"] >= 10
    cr_viable = cr_best[1]["net_exp_r"] > 0.05 and cr_best[1]["net_pf"] > 1.15 and cr_best[1]["trades"] >= 10

    reasons = [
        f"Best US OOS 1-Slot ($184, $1.18 RT fee): {us_best[0]} -> Net ExpR={us_best[1]['net_exp_r']:+.4f}R, Net PF={us_best[1]['net_pf']:.3f}, Net PnL=${us_best[1]['total_net_pnl_usd']:+.2f}, Trades={us_best[1]['trades']}.",
        f"Best Crypto OOS 1-Slot ($184, 0.20% RT): {cr_best[0]} -> Net ExpR={cr_best[1]['net_exp_r']:+.4f}R, Net PF={cr_best[1]['net_pf']:.3f}, Net PnL=${cr_best[1]['total_net_pnl_usd']:+.2f}, Trades={cr_best[1]['trades']}.",
    ]
    if us_viable and cr_viable:
        return "GO", reasons
    if us_viable or cr_viable:
        return "CONDITIONAL-GO", reasons
    return "NO-GO", reasons


def build_markdown_report(results: dict[str, Any]) -> str:
    audit = results["audit"]
    cm = results["core_matrix"]
    sens = results["capital_sensitivity"]
    exit_ab = results["exit_ab"]
    mono = results["monotonicity"]
    verdict, verdict_reasons = _determine_verdict(results)

    lines: list[str] = []
    lines.append("# Release v0.9.0 Wave 1 (Read-Only R&D) — Spot LONG Conviction Desk Research Memo")
    lines.append("")
    lines.append(f"- **Verdict for Wave 2 (UI + Confirm Entry + LINE Alerts):** **{verdict}**")
    for r in verdict_reasons:
        lines.append(f"- {r}")
    lines.append(f"- **In-Sample (IS):** `{audit['is_window']}` | **Out-of-Sample (OOS):** `{audit['oos_window']}`")
    lines.append("- **Primary Sleeve:** $184 USD per 1-slot position | US Dime! = $1.18 RT + 5 bps/side slip | Crypto Spot = 0.20% RT (0.40% stress)")
    lines.append("")

    # Section 2: Dataset Audit & Blind Spots
    lines.append("## 1. Dataset Audit & Structural Blind Spots")
    us_a = audit["us_1d"]
    cr_a = audit["crypto_1d"]
    lines.append(f"- **US 1D Universe:** {us_a['symbol_count']} symbols (`{us_a['earliest_date']}` to `{us_a['latest_date']}`, bars min/med/max = {us_a['min_bars']}/{us_a['median_bars']}/{us_a['max_bars']}).")
    lines.append(f"- **Crypto 1D Universe:** {cr_a['symbol_count']} symbols (`{cr_a['earliest_date']}` to `{cr_a['latest_date']}`, bars min/med/max = {cr_a['min_bars']}/{cr_a['median_bars']}/{cr_a['max_bars']}).")
    lines.append(f"- **SPY Macro Regime (EMA30 > EMA90):** IS = {audit['spy_regime_is']['bull_days']}/{audit['spy_regime_is']['total_days']} BULL ({audit['spy_regime_is']['bull_pct']}%) | OOS = {audit['spy_regime_oos']['bull_days']}/{audit['spy_regime_oos']['total_days']} BULL ({audit['spy_regime_oos']['bull_pct']}%).")
    lines.append(f"- **BTC Macro Regime (EMA30 > EMA90):** IS = {audit['btc_regime_is']['bull_days']}/{audit['btc_regime_is']['total_days']} BULL ({audit['btc_regime_is']['bull_pct']}%) | OOS = {audit['btc_regime_oos']['bull_days']}/{audit['btc_regime_oos']['total_days']} BULL ({audit['btc_regime_oos']['bull_pct']}%).")
    lines.append("- **Blind Spot 1 (Survivorship Bias):** `DEFAULT_US_WATCHLIST` (35 megacaps) and `DEFAULT_CRYPTO_WATCHLIST` (20 liquid Binance alts) are 2026 survivor lists. Delisted/collapsed names are absent, which biases Spot LONG backtests upward.")
    lines.append("- **Blind Spot 2 (1-Slot Low-N Constraint):** With a 1-2 week hold and max 1 open slot, a 12-month OOS window physically caps trade count (~10-30 trades). Any cell marked `*` has `OOS trades < 15` (low-N instability).")
    lines.append("- **Blind Spot 3 (Dime! Fixed-Floor Fee Asymmetry):** $1.18 RT on $184 is a 0.641% fixed hurdle before slippage (+0.10% RT = 0.741% total drag per trade). Low-ATR US megacaps cannot clear this hurdle consistently over 1-2 weeks.")
    lines.append("")

    # Section 3: Control vs Candidate Archetypes (IS & OOS)
    lines.append("## 2. Control (`V0_BASELINE`) vs Candidate Archetypes (IS & OOS, $184 Notional)")
    lines.append("")
    lines.append("| Archetype | Market / Mode | Split | N (*<15) | Gross ExpR | Net ExpR | Net Exp% | Net PF | Net PnL ($) | Fee Drag (% Gross) | WR% | MaxDD% | Avg Hold (d) | Exit Mix |")
    lines.append("| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |")
    for arch in ARCHETYPE_NAMES:
        for key_prefix, label in (
            ("US_1SLOT_INDEP", "US 1-Slot"),
            ("CRYPTO_1SLOT_INDEP", "Crypto 1-Slot"),
            ("UNIFIED_1SLOT_GLOBAL", "Unified 1-Slot"),
        ):
            for split in ("IS", "OOS"):
                m = cm[arch][f"{key_prefix}_{split}"]
                lines.append(
                    f"| `{arch}` | {label} | {split} | {_fmt_flag(m)} | {m['gross_exp_r']:+.4f} | "
                    f"{m['net_exp_r']:+.4f} | {m['net_exp_pct']:+.2f}% | {m['net_pf']:.3f} | "
                    f"{m['total_net_pnl_usd']:+.2f} | {_fmt_drag(m['fee_drag_pct_of_gross_profit'])} | "
                    f"{m['win_rate_pct']:.1f}% | {m['max_dd_pct']:.1f}% | {m['avg_hold_days']:.1f} | {_fmt_exits(m)} |"
                )
    lines.append("")

    # Top-1 Lift Table
    lines.append("### Top-1 Conviction Lift vs All-Signals (OOS Net ExpR)")
    lines.append("")
    lines.append("| Archetype | US All-Sig ExpR | US 1-Slot ExpR | US Top-1 Lift | Crypto All-Sig ExpR | Crypto 1-Slot ExpR | Crypto Top-1 Lift |")
    lines.append("| :--- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for arch in ARCHETYPE_NAMES:
        us_a_r = cm[arch]["US_ALL_SIGNALS_OOS"]["net_exp_r"]
        us_1_r = cm[arch]["US_1SLOT_INDEP_OOS"]["net_exp_r"]
        cr_a_r = cm[arch]["CRYPTO_ALL_SIGNALS_OOS"]["net_exp_r"]
        cr_1_r = cm[arch]["CRYPTO_1SLOT_INDEP_OOS"]["net_exp_r"]
        lines.append(
            f"| `{arch}` | {us_a_r:+.4f} | {us_1_r:+.4f} | {cm[arch]['top1_lift_us_oos_r']:+.4f} | "
            f"{cr_a_r:+.4f} | {cr_1_r:+.4f} | {cm[arch]['top1_lift_crypto_oos_r']:+.4f} |"
        )
    lines.append("")

    # Section 4: Capital-Scaling & Friction Sensitivity
    lines.append("## 3. Capital-Scaling & Friction Sensitivity (OOS 1-Slot)")
    lines.append("")
    lines.append("### US Equities (Dime! $1.18 RT Fee + Slippage)")
    lines.append("")
    lines.append("| Archetype | Notional ($) | Slip (bps/side) | N | Net ExpR | Net PF | Net PnL ($) | Fee Drag (% Gross) | Break-Even Notional ($) |")
    lines.append("| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for arch in ARCHETYPE_NAMES:
        for row in sens["US"][arch]:
            be_n = f"${row['breakeven_notional_usd']:.0f}" if row["breakeven_notional_usd"] is not None else "N/A (Gross<=0)"
            lines.append(
                f"| `{arch}` | {row['notional_usd']:.0f} | {row['slip_bps_side']:.0f} | {_fmt_flag(row)} | "
                f"{row['net_exp_r']:+.4f} | {row['net_pf']:.3f} | {row['total_net_pnl_usd']:+.2f} | "
                f"{_fmt_drag(row['fee_drag_pct_of_gross_profit'])} | {be_n} |"
            )
    lines.append("")

    lines.append("### Crypto Spot ($184 Notional, 0.20% vs 0.40% RT Cost)")
    lines.append("")
    lines.append("| Archetype | RT Cost (%) | N | Net ExpR | Net PF | Net PnL ($) | Fee Drag (% Gross) |")
    lines.append("| :--- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for arch in ARCHETYPE_NAMES:
        for row in sens["CRYPTO"][arch]:
            lines.append(
                f"| `{arch}` | {row['rt_cost_pct']:.2f}% | {_fmt_flag(row)} | {row['net_exp_r']:+.4f} | "
                f"{row['net_pf']:.3f} | {row['total_net_pnl_usd']:+.2f} | {_fmt_drag(row['fee_drag_pct_of_gross_profit'])} |"
            )
    lines.append("")

    # Section 5: Exit Structure & Breakeven-Stop A/B
    lines.append("## 4. Exit Structure (7d vs 14d Time-Stop) & Breakeven-Stop A/B (OOS 1-Slot, $184)")
    lines.append("")
    lines.append("| Archetype | Market | TS7d BE_OFF (NetR / PnL$) | TS7d BE_1R (NetR / PnL$) | TS14d BE_OFF (NetR / PnL$) | TS14d BE_1R (NetR / PnL$) | BE_1R Impact @ 14d |")
    lines.append("| :--- | :--- | ---: | ---: | ---: | ---: | ---: |")
    for arch in ARCHETYPE_NAMES:
        for mkt in ("US", "CRYPTO"):
            v = exit_ab[arch][mkt]
            delta = v["TS14d_BE_1R"]["net_exp_r"] - v["TS14d_BE_OFF"]["net_exp_r"]
            lines.append(
                f"| `{arch}` | {mkt} | {v['TS7d_BE_OFF']['net_exp_r']:+.4f} / ${v['TS7d_BE_OFF']['total_net_pnl_usd']:+.2f} | "
                f"{v['TS7d_BE_1R']['net_exp_r']:+.4f} / ${v['TS7d_BE_1R']['total_net_pnl_usd']:+.2f} | "
                f"{v['TS14d_BE_OFF']['net_exp_r']:+.4f} / ${v['TS14d_BE_OFF']['total_net_pnl_usd']:+.2f} | "
                f"{v['TS14d_BE_1R']['net_exp_r']:+.4f} / ${v['TS14d_BE_1R']['total_net_pnl_usd']:+.2f} | {delta:+.4f}R |"
            )
    lines.append("")

    # Section 6: Conviction Score & Sub-Factor Monotonicity
    lines.append("## 5. Conviction Score & Sub-Factor OOS Monotonicity (Pooled A1+A2+A3 All-Signals)")
    lines.append("")
    lines.append("| Universe | Factor | Low Tertile NetR | Mid Tertile NetR | Top Tertile NetR | Top - Low | Spearman Rho | Monotonic? |")
    lines.append("| :--- | :--- | ---: | ---: | ---: | ---: | ---: | :--- |")
    for uni_key in ("US_OOS_POOLED", "CRYPTO_OOS_POOLED", "COMBINED_OOS_POOLED"):
        block = mono[uni_key]
        if block.get("insufficient_n"):
            continue
        rows_to_show = [block["composite"]] + [block["sub_factors"][k] for k in SUB_FACTOR_KEYS]
        for r in rows_to_show:
            status = "STRICT" if r["monotonic_strict"] else ("TOP>LOW" if r["top_beats_low"] else "NO")
            lines.append(
                f"| {uni_key} | `{r['factor']}` | {r['low_net_r']:+.4f} | {r['mid_net_r']:+.4f} | "
                f"{r['top_net_r']:+.4f} | {r['top_minus_low_r']:+.4f} | {r['spearman_rho']:+.4f} | {status} |"
            )
    lines.append("")

    lines.append("## 6. Artifacts Generated")
    lines.append(f"- JSON: `{RESULTS_JSON_PATH}`")
    lines.append(f"- CSV: `{SUMMARY_CSV_PATH}`")
    lines.append(f"- Memo: `{REPORT_MD_PATH}`")
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Kairo v0.9.0 Wave 1 Read-Only Spot LONG R&D")
    parser.add_argument("--refresh-cache", action="store_true", help="Force refresh 3-year OHLCV cache")
    args = parser.parse_args()

    results = run_study(refresh_cache=args.refresh_cache)
    verdict, reasons = _determine_verdict(results)
    print("\n=== v0.9.0 WAVE 1 SPOT LONG R&D COMPLETE ===")
    print(f"VERDICT: {verdict}")
    for r in reasons:
        print(f"  - {r}")
    print(f"Report saved to: {REPORT_MD_PATH}")
    print(f"JSON saved to:   {RESULTS_JSON_PATH}")
    print(f"CSV saved to:    {SUMMARY_CSV_PATH}")


if __name__ == "__main__":
    main()
