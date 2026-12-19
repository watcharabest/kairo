from __future__ import annotations

import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import sys
from typing import Any

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.services.market_data import DEFAULT_US_WATCHLIST  # noqa: E402

from skills_rd.v090_archetypes import build_benchmark_context  # noqa: E402
from skills_rd.v090_data import (  # noqa: E402
    IS_END_ISO,
    IS_START_ISO,
    OOS_END_ISO,
    OOS_START_ISO,
    OUTPUT_DIR,
    load_or_fetch_v090_data,
)
from skills_rd.v090_simulator import (  # noqa: E402
    precompute_signals as precompute_w1_signals,
    run_single_slot_independent as run_w1_1slot,
    us_dime_cost as w1_us_dime_cost,
)
from skills_rd.v090b_archetypes import V2_SUB_FACTOR_KEYS, WAVE1B_ARCHETYPES  # noqa: E402
from skills_rd.v090b_data import (  # noqa: E402
    CRYPTO_FOLDS,
    US_FOLDS,
    audit_multiyear_dataset,
    load_crypto_4h_cache,
    load_or_fetch_v090b_data,
)
from skills_rd.v090b_simulator import (  # noqa: E402
    compute_metrics_v2,
    compute_monotonicity_v2,
    crypto_spot_cost_v2,
    dime_legacy_118_cost,
    dime_smart_cost,
    dime_stress_cost,
    evaluate_promotion_gate,
    precompute_signals_v2,
    run_all_signals_v2,
    run_random_single_slot_baseline,
    run_single_slot_v2,
    simulate_crypto_4h_refined_1slot,
)

RESULTS_JSON_PATH = OUTPUT_DIR / "v090_wave1b_rd_results.json"
SUMMARY_CSV_PATH = OUTPUT_DIR / "v090_wave1b_rd_summary.csv"
REPORT_MD_PATH = OUTPUT_DIR / "v090_wave1b_rd_report.md"


def _fmt_drag(val: float | None) -> str:
    return "N/A (Gross<=0)" if val is None else f"{val:.1f}%"


def _fmt_exits(m: dict[str, Any]) -> str:
    ex = m.get("exit_mix") or {}
    return f"TP:{ex.get('TP_HIT',0)}/SL:{ex.get('SL_HIT',0)}/BE:{ex.get('BE_SCRATCH',0)}/TR:{ex.get('TRAIL_STOP',0)}/TS:{ex.get('TIME_STOP',0)}"


def audit_wave1_mechanics_and_a3_is() -> tuple[dict[str, Any], dict[str, Any]]:
    """Run programmatic audits on Wave 1 simulator sizing and A3 2024-2025 Crypto IS loss."""
    w1_data = load_or_fetch_v090_data(refresh=False)
    us_all = w1_data["us_1d"]
    cr_1d = w1_data["crypto_1d"]
    us_uni = {k: v for k, v in us_all.items() if k in DEFAULT_US_WATCHLIST}

    spy_ctx = build_benchmark_context("US", us_all["SPY"])
    btc_ctx = build_benchmark_context("CRYPTO", cr_1d["BTCUSDT"])

    # 1. Wave 1 V0_BASELINE US OOS sizing audit
    v0_sig = precompute_w1_signals(
        archetype="V0_BASELINE", market="US", universe=us_uni, bench_contexts=spy_ctx,
        start_date=OOS_START_ISO, end_date=OOS_END_ISO,
    )
    v0_tr = run_w1_1slot(
        signals_by_date=v0_sig, universe=us_uni, cost=w1_us_dime_cost(184.0, 5.0),
        time_stop_days=7.0, breakeven_r=1.0, conditional_time_stop=True,
    )
    risks = sorted(float(t["stop_dist_pct"]) * 1.84 for t in v0_tr)  # 1R in USD on $184
    w1_audit = {
        "trades": len(v0_tr),
        "deployed_notional_per_trade_usd": 184.0,
        "total_gross_pnl_usd": round(sum(t["gross_pnl_usd"] for t in v0_tr), 2),
        "total_net_pnl_usd": round(sum(t["net_pnl_usd"] for t in v0_tr), 2),
        "total_costs_usd": round(sum(t["total_cost_usd"] for t in v0_tr), 2),
        "avg_net_r": round(sum(t["net_r"] for t in v0_tr) / len(v0_tr), 4) if v0_tr else 0.0,
        "min_1r_usd": round(min(risks), 2) if risks else 0.0,
        "median_1r_usd": round(risks[len(risks) // 2], 2) if risks else 0.0,
        "max_1r_usd": round(max(risks), 2) if risks else 0.0,
    }

    # 2. A3 Crypto 2024-2025 IS failure autopsy
    a3_sig = precompute_w1_signals(
        archetype="A3_MTF_MOMENTUM_CASH", market="CRYPTO", universe=cr_1d, bench_contexts=btc_ctx,
        start_date=IS_START_ISO, end_date=IS_END_ISO,
    )
    a3_tr = run_w1_1slot(
        signals_by_date=a3_sig, universe=cr_1d,
        cost=crypto_spot_cost_v2(184.0, 0.20),  # type: ignore[arg-type]
        time_stop_days=14.0, breakeven_r=None, conditional_time_stop=False,
    )
    by_exit: dict[str, dict[str, Any]] = {}
    for reason in ("TP_HIT", "SL_HIT", "TIME_STOP"):
        sub = [t for t in a3_tr if t["exit_reason"] == reason]
        by_exit[reason] = {
            "n": len(sub),
            "avg_net_r": round(sum(t["net_r"] for t in sub) / len(sub), 4) if sub else 0.0,
            "sum_pnl_usd": round(sum(t["net_pnl_usd"] for t in sub), 2),
        }

    rs_saturated = [t for t in a3_tr if float(t["sub_factors"]["sub_rs"]) >= 24.0]
    rs_normal = [t for t in a3_tr if float(t["sub_factors"]["sub_rs"]) < 24.0]
    wide_stops = [t for t in a3_tr if float(t["stop_dist_pct"]) >= 15.0]
    normal_stops = [t for t in a3_tr if float(t["stop_dist_pct"]) < 15.0]

    sub_periods = [
        ("2024-Q2Q3", "2024-04-01", "2024-09-30"),
        ("2024-Q4", "2024-10-01", "2024-12-31"),
        ("2025-Q1", "2025-01-01", "2025-03-31"),
        ("2025-Q2Q4", "2025-04-01", "2025-12-31"),
    ]
    period_stats: dict[str, dict[str, Any]] = {}
    for lbl, s_d, e_d in sub_periods:
        sub = [t for t in a3_tr if s_d <= t["entry_date"] <= e_d]
        period_stats[lbl] = {
            "n": len(sub),
            "sum_pnl_usd": round(sum(t["net_pnl_usd"] for t in sub), 2),
            "avg_net_r": round(sum(t["net_r"] for t in sub) / len(sub), 4) if sub else 0.0,
        }

    a3_autopsy = {
        "trades": len(a3_tr),
        "sum_pnl_usd": round(sum(t["net_pnl_usd"] for t in a3_tr), 2),
        "avg_net_r": round(sum(t["net_r"] for t in a3_tr) / len(a3_tr), 4) if a3_tr else 0.0,
        "by_exit": by_exit,
        "sub_rs_ge_24_count": len(rs_saturated),
        "sub_rs_ge_24_pnl": round(sum(t["net_pnl_usd"] for t in rs_saturated), 2),
        "sub_rs_ge_24_avg_r": round(sum(t["net_r"] for t in rs_saturated) / len(rs_saturated), 4) if rs_saturated else 0.0,
        "sub_rs_lt_24_count": len(rs_normal),
        "sub_rs_lt_24_pnl": round(sum(t["net_pnl_usd"] for t in rs_normal), 2),
        "wide_stop_ge_15pct_count": len(wide_stops),
        "wide_stop_ge_15pct_pnl": round(sum(t["net_pnl_usd"] for t in wide_stops), 2),
        "normal_stop_lt_15pct_count": len(normal_stops),
        "normal_stop_lt_15pct_pnl": round(sum(t["net_pnl_usd"] for t in normal_stops), 2),
        "by_sub_period": period_stats,
    }
    return w1_audit, a3_autopsy


def _slice_signals(
    sig_map: dict[str, list[tuple[dict[str, Any], int]]],
    start_d: str,
    end_d: str,
) -> dict[str, list[tuple[dict[str, Any], int]]]:
    return {d: v for d, v in sig_map.items() if start_d <= d <= end_d}


def run_wave1b(*, refresh_cache: bool = False) -> dict[str, Any]:
    w1_audit, a3_autopsy = audit_wave1_mechanics_and_a3_is()
    data = load_or_fetch_v090b_data(refresh=refresh_cache)
    audit = audit_multiyear_dataset(data)

    us_all = data["us_1d"]
    cr_1d = data["crypto_1d"]
    us_uni = {k: v for k, v in us_all.items() if k in DEFAULT_US_WATCHLIST}
    spy_ctx = build_benchmark_context("US", us_all["SPY"])
    btc_ctx = build_benchmark_context("CRYPTO", cr_1d["BTCUSDT"])

    cr_4h = load_crypto_4h_cache()

    csv_rows: list[dict[str, Any]] = []

    # 1. Precompute full multi-year causal signals (Crypto 2022-2026, US 2022H2-2026)
    cr_sigs: dict[str, dict[str, Any]] = {}
    us_sigs: dict[str, dict[str, Any]] = {}
    us_sigs_pos: dict[str, dict[str, Any]] = {}  # 2.5R TP for 4-6 week positional US test
    us_filtered_counts: dict[str, int] = {}

    for arch in WAVE1B_ARCHETYPES:
        cr_sigs[arch], _ = precompute_signals_v2(
            archetype=arch, market="CRYPTO", universe=cr_1d, bench_contexts=btc_ctx,
            start_date="2022-01-01", end_date="2026-12-19",
        )
        us_sigs[arch], f_cnt = precompute_signals_v2(
            archetype=arch, market="US", universe=us_uni, bench_contexts=spy_ctx,
            start_date="2022-05-01", end_date="2026-12-19",
        )
        us_filtered_counts[arch] = f_cnt
        tp_ovr = None if arch in ("V0_BASELINE", "A3_WAVE1_REF") else 2.5
        us_sigs_pos[arch], _ = precompute_signals_v2(
            archetype=arch, market="US", universe=us_uni, bench_contexts=spy_ctx,
            start_date="2022-05-01", end_date="2026-12-19", tp_r_mult_override=tp_ovr,
        )

    # 2. CRYPTO MULTI-YEAR WALK-FORWARD (2022-2026, $184, 0.20% base & 0.40% stress)
    cr_base_cost = crypto_spot_cost_v2(184.0, 0.20)
    cr_stress_cost = crypto_spot_cost_v2(184.0, 0.40)
    cr_total_days = sum(f[3] for f in CRYPTO_FOLDS)

    crypto_wf: dict[str, Any] = {}
    crypto_pooled_all_sig: list[dict[str, Any]] = []
    crypto_4h_ab: dict[str, Any] = {}

    for arch in WAVE1B_ARCHETYPES:
        is_v0 = arch == "V0_BASELINE"
        ts_default = 7.0 if is_v0 else 14.0
        be_default = 1.0 if is_v0 else None
        cond_ts = is_v0

        yearly_base: dict[str, dict[str, Any]] = {}
        yearly_stress: dict[str, dict[str, Any]] = {}
        agg_trades_base: list[dict[str, Any]] = []
        agg_trades_stress: list[dict[str, Any]] = []

        for yr, s_d, e_d, days in CRYPTO_FOLDS:
            fold_sig = _slice_signals(cr_sigs[arch], s_d, e_d)
            tr_b = run_single_slot_v2(
                signals_by_date=fold_sig, universe=cr_1d, cost=cr_base_cost,
                time_stop_days=ts_default, breakeven_r=be_default, conditional_time_stop=cond_ts,
            )
            tr_s = run_single_slot_v2(
                signals_by_date=fold_sig, universe=cr_1d, cost=cr_stress_cost,
                time_stop_days=ts_default, breakeven_r=be_default, conditional_time_stop=cond_ts,
            )
            yearly_base[yr] = compute_metrics_v2(tr_b, starting_capital=184.0, window_days=days)
            yearly_stress[yr] = compute_metrics_v2(tr_s, starting_capital=184.0, window_days=days)
            agg_trades_base.extend(tr_b)
            agg_trades_stress.extend(tr_s)

        agg_b_m = compute_metrics_v2(agg_trades_base, starting_capital=184.0, window_days=cr_total_days)
        agg_s_m = compute_metrics_v2(agg_trades_stress, starting_capital=184.0, window_days=cr_total_days)
        all_sig_tr = run_all_signals_v2(
            signals_by_date=cr_sigs[arch], universe=cr_1d, cost=cr_base_cost,
            time_stop_days=ts_default, breakeven_r=be_default, conditional_time_stop=cond_ts,
        )
        all_sig_m = compute_metrics_v2(all_sig_tr, starting_capital=184.0, window_days=cr_total_days)
        rand_m = run_random_single_slot_baseline(
            signals_by_date=cr_sigs[arch], universe=cr_1d, cost=cr_base_cost,
            time_stop_days=ts_default, breakeven_r=be_default, conditional_time_stop=cond_ts,
            n_trials=50, seed=42,
        )
        if arch in ("B1_REGIME_PULLBACK", "B2_DRYUP_RETEST", "B3_LEADER_DIP_SWING"):
            crypto_pooled_all_sig.extend(all_sig_tr)

        # Time-stop (10d / 14d / 21d) & Protection (BE_OFF / BE_1.5R / TRAIL_1.5R) matrix
        ts_exit_matrix: dict[str, dict[str, Any]] = {}
        for ts_d in (10.0, 14.0, 21.0):
            for prot_lbl, be_r, tr_r in (
                ("BE_OFF", None, None),
                ("BE_1.5R", 1.5, None),
                ("TRAIL_1.5R", None, 1.5),
            ):
                tr_p = run_single_slot_v2(
                    signals_by_date=cr_sigs[arch], universe=cr_1d, cost=cr_base_cost,
                    time_stop_days=ts_d, breakeven_r=be_r, trail_after_r=tr_r, conditional_time_stop=False,
                )
                ts_exit_matrix[f"TS{int(ts_d)}d_{prot_lbl}"] = compute_metrics_v2(
                    tr_p, starting_capital=184.0, window_days=cr_total_days,
                )

        # 1D vs 4H entry refinement (2025-08-15 to 2026-12-19)
        if cr_4h:
            ov_sig = _slice_signals(cr_sigs[arch], "2025-08-15", "2026-12-15")
            tr_1d_ov = run_single_slot_v2(
                signals_by_date=ov_sig, universe=cr_1d, cost=cr_base_cost,
                time_stop_days=14.0, breakeven_r=None, conditional_time_stop=False,
            )
            tr_4h_ov = simulate_crypto_4h_refined_1slot(
                signals_1d_by_date=ov_sig, crypto_1d=cr_1d, crypto_4h=cr_4h,
                cost=cr_base_cost, time_stop_days=14.0,
            )
            crypto_4h_ab[arch] = {
                "pure_1d": compute_metrics_v2(tr_1d_ov, starting_capital=184.0, window_days=490.0),
                "refined_4h": compute_metrics_v2(tr_4h_ov, starting_capital=184.0, window_days=490.0),
            }

        arch_mono = compute_monotonicity_v2(all_sig_tr)
        gate_res = evaluate_promotion_gate(
            agg_base=agg_b_m,
            agg_stress=agg_s_m,
            yearly_metrics=yearly_base,
            all_sig_metrics=all_sig_m,
            random_baseline=rand_m,
            mono=arch_mono,
        )
        crypto_wf[arch] = {
            "yearly_base": yearly_base,
            "yearly_stress": yearly_stress,
            "agg_base": agg_b_m,
            "agg_stress": agg_s_m,
            "all_signals": all_sig_m,
            "random_1slot": rand_m,
            "ts_exit_matrix": ts_exit_matrix,
            "mono_self": arch_mono,
            "gate": gate_res,
        }
        csv_rows.append(
            {
                "market": "CRYPTO", "archetype": arch, "horizon": "14d_WF",
                "cost_model": "0.20pct_RT", "notional_usd": 184.0,
                "trades": agg_b_m["trades"], "net_exp_r": agg_b_m["net_exp_r"],
                "net_exp_pct": agg_b_m["net_exp_pct"], "net_pf": agg_b_m["net_pf"],
                "total_net_pnl_usd": agg_b_m["total_net_pnl_usd"],
                "fee_drag_pct_gross": agg_b_m["fee_drag_pct_gross"],
                "max_dd_pct": agg_b_m["max_dd_pct"], "verdict": gate_res["verdict"],
            }
        )

    # 3. US MULTI-YEAR WALK-FORWARD (2022H2-2026, Corrected Dime! Smart Commission 0.421% RT)
    us_total_days = sum(f[3] for f in US_FOLDS)
    us_base_184 = dime_smart_cost(184.0, 5.0, free_quota_monthly=False)
    us_freeq_184 = dime_smart_cost(184.0, 5.0, free_quota_monthly=True)
    us_stress_184 = dime_stress_cost(184.0)
    us_legacy_184 = dime_legacy_118_cost(184.0)

    us_wf: dict[str, Any] = {}
    us_horizon_ab: dict[str, Any] = {}
    us_scaling: dict[str, list[dict[str, Any]]] = {}
    us_pooled_all_sig: list[dict[str, Any]] = []

    for arch in WAVE1B_ARCHETYPES:
        is_v0 = arch == "V0_BASELINE"
        ts_default = 7.0 if is_v0 else 14.0
        be_default = 1.0 if is_v0 else None
        cond_ts = is_v0

        yearly_base: dict[str, dict[str, Any]] = {}
        agg_b_tr: list[dict[str, Any]] = []
        agg_fq_tr: list[dict[str, Any]] = []
        agg_s_tr: list[dict[str, Any]] = []
        agg_leg_tr: list[dict[str, Any]] = []

        for yr, s_d, e_d, days in US_FOLDS:
            fold_sig = _slice_signals(us_sigs[arch], s_d, e_d)
            tb = run_single_slot_v2(
                signals_by_date=fold_sig, universe=us_uni, cost=us_base_184,
                time_stop_days=ts_default, breakeven_r=be_default, conditional_time_stop=cond_ts,
            )
            tfq = run_single_slot_v2(
                signals_by_date=fold_sig, universe=us_uni, cost=us_freeq_184,
                time_stop_days=ts_default, breakeven_r=be_default, conditional_time_stop=cond_ts,
            )
            ts_t = run_single_slot_v2(
                signals_by_date=fold_sig, universe=us_uni, cost=us_stress_184,
                time_stop_days=ts_default, breakeven_r=be_default, conditional_time_stop=cond_ts,
            )
            tleg = run_single_slot_v2(
                signals_by_date=fold_sig, universe=us_uni, cost=us_legacy_184,
                time_stop_days=ts_default, breakeven_r=be_default, conditional_time_stop=cond_ts,
            )
            yearly_base[yr] = compute_metrics_v2(tb, starting_capital=184.0, window_days=days)
            agg_b_tr.extend(tb)
            agg_fq_tr.extend(tfq)
            agg_s_tr.extend(ts_t)
            agg_leg_tr.extend(tleg)

        agg_b_m = compute_metrics_v2(agg_b_tr, starting_capital=184.0, window_days=us_total_days)
        agg_fq_m = compute_metrics_v2(agg_fq_tr, starting_capital=184.0, window_days=us_total_days)
        agg_s_m = compute_metrics_v2(agg_s_tr, starting_capital=184.0, window_days=us_total_days)
        agg_leg_m = compute_metrics_v2(agg_leg_tr, starting_capital=184.0, window_days=us_total_days)

        all_sig_tr = run_all_signals_v2(
            signals_by_date=us_sigs[arch], universe=us_uni, cost=us_base_184,
            time_stop_days=ts_default, breakeven_r=be_default, conditional_time_stop=cond_ts,
        )
        all_sig_m = compute_metrics_v2(all_sig_tr, starting_capital=184.0, window_days=us_total_days)
        rand_m = run_random_single_slot_baseline(
            signals_by_date=us_sigs[arch], universe=us_uni, cost=us_base_184,
            time_stop_days=ts_default, breakeven_r=be_default, conditional_time_stop=cond_ts,
            n_trials=50, seed=42,
        )
        if arch in ("B1_REGIME_PULLBACK", "B2_DRYUP_RETEST", "B3_LEADER_DIP_SWING"):
            us_pooled_all_sig.extend(all_sig_tr)

        # Hold-horizon A/B: 1-2 week (7d/14d) vs 4-6 week positional (30d/42d, 2.5R TP)
        h_map: dict[str, dict[str, Any]] = {}
        for h_lbl, sig_src, ts_d in (
            ("SWING_7d", us_sigs[arch], 7.0),
            ("SWING_14d", us_sigs[arch], 14.0),
            ("POS_30d", us_sigs_pos[arch], 30.0),
            ("POS_42d", us_sigs_pos[arch], 42.0),
        ):
            tr_h = run_single_slot_v2(
                signals_by_date=sig_src, universe=us_uni, cost=us_base_184,
                time_stop_days=ts_d, breakeven_r=None, conditional_time_stop=False,
            )
            h_map[h_lbl] = compute_metrics_v2(tr_h, starting_capital=184.0, window_days=us_total_days)
        us_horizon_ab[arch] = h_map

        # Capital scaling ($184 / $350 / $600) under Base (0.421%) & Free-Quota
        sc_rows: list[dict[str, Any]] = []
        for notional in (184.0, 350.0, 600.0):
            for fq in (False, True):
                c_obj = dime_smart_cost(notional, 5.0, free_quota_monthly=fq)
                tr_sc = run_single_slot_v2(
                    signals_by_date=us_sigs[arch], universe=us_uni, cost=c_obj,
                    time_stop_days=ts_default, breakeven_r=be_default, conditional_time_stop=cond_ts,
                )
                sc_rows.append(
                    {
                        "notional_usd": notional,
                        "free_quota": fq,
                        **compute_metrics_v2(tr_sc, starting_capital=notional, window_days=us_total_days),
                    }
                )
        us_scaling[arch] = sc_rows

        arch_mono = compute_monotonicity_v2(all_sig_tr)
        gate_res = evaluate_promotion_gate(
            agg_base=agg_b_m,
            agg_stress=agg_s_m,
            yearly_metrics=yearly_base,
            all_sig_metrics=all_sig_m,
            random_baseline=rand_m,
            mono=arch_mono,
        )
        us_wf[arch] = {
            "filtered_below_667": us_filtered_counts[arch],
            "yearly_base": yearly_base,
            "agg_base": agg_b_m,
            "agg_free_quota": agg_fq_m,
            "agg_stress": agg_s_m,
            "agg_legacy_118": agg_leg_m,
            "all_signals": all_sig_m,
            "random_1slot": rand_m,
            "mono_self": arch_mono,
            "gate": gate_res,
        }
        csv_rows.append(
            {
                "market": "US", "archetype": arch, "horizon": "14d_WF",
                "cost_model": "DIME_0.421pct_RT", "notional_usd": 184.0,
                "trades": agg_b_m["trades"], "net_exp_r": agg_b_m["net_exp_r"],
                "net_exp_pct": agg_b_m["net_exp_pct"], "net_pf": agg_b_m["net_pf"],
                "total_net_pnl_usd": agg_b_m["total_net_pnl_usd"],
                "fee_drag_pct_gross": agg_b_m["fee_drag_pct_gross"],
                "max_dd_pct": agg_b_m["max_dd_pct"], "verdict": gate_res["verdict"],
            }
        )

    # 4. Ranker v2 Monotonicity (Pooled B1+B2+B3 across full multi-year all-signals)
    monotonicity_v2 = {
        "CRYPTO_ALL_YEARS": compute_monotonicity_v2(crypto_pooled_all_sig),
        "US_ALL_YEARS": compute_monotonicity_v2(us_pooled_all_sig),
        "CRYPTO_2025_2026": compute_monotonicity_v2(
            [t for t in crypto_pooled_all_sig if t["entry_year"] in ("2025", "2026")]
        ),
        "US_2025_2026": compute_monotonicity_v2(
            [t for t in us_pooled_all_sig if t["entry_year"] in ("2025", "2026")]
        ),
    }

    results = {
        "wave1_sizing_audit": w1_audit,
        "a3_is_autopsy": a3_autopsy,
        "dataset_audit": audit,
        "crypto_wf": crypto_wf,
        "crypto_4h_ab": crypto_4h_ab,
        "us_wf": us_wf,
        "us_horizon_ab": us_horizon_ab,
        "us_scaling": us_scaling,
        "monotonicity_v2": monotonicity_v2,
    }

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS_JSON_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")
    if csv_rows:
        with SUMMARY_CSV_PATH.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(csv_rows[0].keys()))
            writer.writeheader()
            writer.writerows(csv_rows)

    REPORT_MD_PATH.write_text(build_report_md(results), encoding="utf-8")
    return results


def build_report_md(res: dict[str, Any]) -> str:
    w1a = res["wave1_sizing_audit"]
    aut = res["a3_is_autopsy"]
    da = res["dataset_audit"]
    cwf = res["crypto_wf"]
    c4h = res["crypto_4h_ab"]
    uwf = res["us_wf"]
    uh = res["us_horizon_ab"]
    usc = res["us_scaling"]
    mv2 = res["monotonicity_v2"]

    best_cr = max(WAVE1B_ARCHETYPES, key=lambda a: (cwf[a]["gate"]["gates_passed"], cwf[a]["agg_base"]["net_pf"]))
    best_us = max(WAVE1B_ARCHETYPES, key=lambda a: (uwf[a]["gate"]["gates_passed"], uwf[a]["agg_base"]["net_pf"]))

    lines: list[str] = []
    lines.append("# Release v0.9.0 Wave 1b (Read-Only R&D) — Real Dime! Fees, Multi-Year Walk-Forward & Ranker v2")
    lines.append("")
    lines.append("## 1. Executive Verdict & Gate-by-Gate Scorecard")
    lines.append(f"- **Best Crypto Candidate:** `{best_cr}` -> **{cwf[best_cr]['gate']['verdict']}** ({cwf[best_cr]['gate']['gates_passed']}/7 gates passed)")
    lines.append(f"- **Best US Candidate (Corrected Dime! 0.421% RT):** `{best_us}` -> **{uwf[best_us]['gate']['verdict']}** ({uwf[best_us]['gate']['gates_passed']}/7 gates passed)")
    lines.append("")
    lines.append("| Market | Archetype | Verdict | Gates | ExpR & Exp%>0 | PF>=1.30 | >=2 Pos Yrs | N>=20 | Fee<=20% | Stress>0 | Ranker Lift+Mono |")
    lines.append("| :--- | :--- | :--- | ---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |")
    for mkt_lbl, wf_map in (("CRYPTO", cwf), ("US", uwf)):
        for arch in WAVE1B_ARCHETYPES:
            g = wf_map[arch]["gate"]
            gt = g["gates"]
            lines.append(
                f"| {mkt_lbl} | `{arch}` | **{g['verdict']}** | {g['gates_passed']}/7 | "
                f"{'PASS' if gt['positive_exp_r_and_pct'] else 'FAIL'} | "
                f"{'PASS' if gt['net_pf_ge_1_30'] else 'FAIL'} | "
                f"{'PASS' if gt['pos_pnl_ge_2_years'] else 'FAIL'} | "
                f"{'PASS' if gt['oos_trades_ge_20'] else 'FAIL'} | "
                f"{'PASS' if gt['fee_drag_le_20pct'] else 'FAIL'} | "
                f"{'PASS' if gt['stress_net_positive'] else 'FAIL'} | "
                f"{'PASS' if gt['ranker_lift_and_mono'] else 'FAIL'} |"
            )
    lines.append("")

    # Section 2: Simulator Sanity Audit & A3 Autopsy
    lines.append("## 2. Wave 1 Simulator Sanity Audit & `A3` Crypto IS Autopsy")
    lines.append(f"- **Wave 1 US `V0_BASELINE` Sizing Audit (N={w1a['trades']}):** Deployed notional was **100% of slot (${w1a['deployed_notional_per_trade_usd']:.2f})** on every trade (no partial risk-sizing distortion). Gross PnL = ${w1a['total_gross_pnl_usd']:+.2f}, Legacy $1.18+slip costs = ${w1a['total_costs_usd']:.2f}, Net PnL = ${w1a['total_net_pnl_usd']:+.2f}, Avg Net R = {w1a['avg_net_r']:+.4f}R.")
    lines.append(f"- **Why `+0.1124R` yielded only `+$1.27`:** Fixed notional ($184) creates variable `1R` denominators (min `${w1a['min_1r_usd']:.2f}`, median `${w1a['median_1r_usd']:.2f}`, max `${w1a['max_1r_usd']:.2f}`). Small-stop winners yielded high `+R` with modest dollar gain, while wider-stop losers lost larger dollar amounts — proving dollar PF/PnL and Net Exp% must always accompany R-multiples.")
    lines.append(f"- **`A3_MTF_MOMENTUM_CASH` Crypto 2024-2025 IS Autopsy (N={aut['trades']}, Net PnL ${aut['sum_pnl_usd']:+.2f}, Avg {aut['avg_net_r']:+.4f}R):**")
    for reason, st in aut["by_exit"].items():
        lines.append(f"  - Exit `{reason}`: N={st['n']}, Avg {st['avg_net_r']:+.4f}R, Sum ${st['sum_pnl_usd']:+.2f}")
    lines.append(f"  - **`sub_rs` Chasing Saturation (`sub_rs >= 24.0`):** {aut['sub_rs_ge_24_count']}/{aut['trades']} trades ({round(aut['sub_rs_ge_24_count']/max(1,aut['trades'])*100,1)}%) -> Sum ${aut['sub_rs_ge_24_pnl']:+.2f} (Avg {aut['sub_rs_ge_24_avg_r']:+.4f}R) vs `sub_rs < 24`: N={aut['sub_rs_lt_24_count']}, Sum ${aut['sub_rs_lt_24_pnl']:+.2f}.")
    lines.append(f"  - **Wide-Stop Blow-Offs (`stop >= 15%`):** N={aut['wide_stop_ge_15pct_count']}, Sum ${aut['wide_stop_ge_15pct_pnl']:+.2f} vs `stop < 15%`: N={aut['normal_stop_lt_15pct_count']}, Sum ${aut['normal_stop_lt_15pct_pnl']:+.2f}.")
    lines.append("  - **Sub-Period Breakdown:** " + " | ".join(f"{k}: N={v['n']} ${v['sum_pnl_usd']:+.2f}" for k, v in aut["by_sub_period"].items()))
    lines.append("")

    # Section 3: Multi-Year Dataset & Survivorship Bias Audit
    lines.append("## 3. Multi-Year Dataset & Survivorship Bias Audit (2022-2026)")
    lines.append(f"- **Crypto 1D:** {da['crypto_symbol_count']} symbols (`{da['crypto_date_range']}`) | Late listings (>2022-01-01): " + (", ".join(f"{x['symbol']} ({x['first_date']})" for x in da["crypto_late_listings"]) or "None"))
    lines.append(f"- **US 1D:** {da['us_symbol_count']} symbols (`{da['us_date_range']}`) | Bars below `$6.67` (Dime! Smart Commission minimum): {da['us_below_667_total_bars']}/{da['us_total_bars']} ({da['us_below_667_pct']}%) " + (str(da["us_below_667_symbols"]) if da["us_below_667_symbols"] else ""))
    lines.append("")
    lines.append("| Market | Fold | Active Syms | Bench BULL Days | Total Days | BULL % |")
    lines.append("| :--- | :--- | ---: | ---: | ---: | ---: |")
    for lbl, reg_m, av_m in (
        ("CRYPTO", da["btc_regime_by_year"], da["crypto_availability_by_year"]),
        ("US", da["spy_regime_by_year"], da["us_availability_by_year"]),
    ):
        for yr in reg_m:
            lines.append(
                f"| {lbl} | {yr} | {av_m[yr]['active_symbols']}/{av_m[yr]['total_symbols']} | "
                f"{reg_m[yr]['bull_days']} | {reg_m[yr]['total_days']} | {reg_m[yr]['bull_pct']:.1f}% |"
            )
    lines.append("")

    # Section 4: Crypto Multi-Year Walk-Forward
    lines.append("## 4. Crypto Spot LONG Multi-Year Walk-Forward (2022-2026, $184, 0.20% Base / 0.40% Stress)")
    lines.append("")
    lines.append("| Archetype | N | Gross ExpR | Net ExpR | Net Exp% | Net PF | Net PnL ($) | Stress 0.40% PnL ($) | Fee Drag% | MaxDD% | All-Sig ExpR | Rand-1Slot ExpR | Pos Yrs |")
    lines.append("| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |")
    for arch in WAVE1B_ARCHETYPES:
        a = cwf[arch]
        mb, ms = a["agg_base"], a["agg_stress"]
        lines.append(
            f"| `{arch}` | {mb['trades']} | {mb['gross_exp_r']:+.4f} | {mb['net_exp_r']:+.4f} | "
            f"{mb['net_exp_pct']:+.2f}% | {mb['net_pf']:.3f} | {mb['total_net_pnl_usd']:+.2f} | "
            f"{ms['total_net_pnl_usd']:+.2f} | {_fmt_drag(mb['fee_drag_pct_gross'])} | "
            f"{mb['max_dd_pct']:.1f}% | {a['all_signals']['net_exp_r']:+.4f} | "
            f"{a['random_1slot']['mean_net_exp_r']:+.4f} | {','.join(a['gate']['positive_years']) or 'NONE'} |"
        )
    lines.append("")
    lines.append("### Crypto Year-by-Year Net PnL ($) / Trades (0.20% RT, $184)")
    lines.append("")
    lines.append("| Archetype | 2022 (Bear) | 2023 (Chop) | 2024 (Bull) | 2025 (Chop/Bull) | 2026 (Bear) |")
    lines.append("| :--- | ---: | ---: | ---: | ---: | ---: |")
    for arch in WAVE1B_ARCHETYPES:
        yb = cwf[arch]["yearly_base"]
        cells = [f"${yb[y]['total_net_pnl_usd']:+.2f} (N={yb[y]['trades']})" for y in ("2022", "2023", "2024", "2025", "2026")]
        lines.append(f"| `{arch}` | " + " | ".join(cells) + " |")
    lines.append("")

    # Crypto Time-Stop & Protection Matrix (best + B1/B2/B3)
    lines.append("### Crypto Time-Stop (10d/14d/21d) & Wide Protection (`BE_OFF` vs `BE_1.5R` vs `TRAIL_1.5R`)")
    lines.append("")
    lines.append("| Archetype | TS10d BE_OFF | TS14d BE_OFF | TS21d BE_OFF | TS14d BE_1.5R | TS14d TRAIL_1.5R |")
    lines.append("| :--- | ---: | ---: | ---: | ---: | ---: |")
    for arch in WAVE1B_ARCHETYPES:
        em = cwf[arch]["ts_exit_matrix"]
        lines.append(
            f"| `{arch}` | {em['TS10d_BE_OFF']['net_exp_r']:+.3f}R/${em['TS10d_BE_OFF']['total_net_pnl_usd']:+.0f} | "
            f"{em['TS14d_BE_OFF']['net_exp_r']:+.3f}R/${em['TS14d_BE_OFF']['total_net_pnl_usd']:+.0f} | "
            f"{em['TS21d_BE_OFF']['net_exp_r']:+.3f}R/${em['TS21d_BE_OFF']['total_net_pnl_usd']:+.0f} | "
            f"{em['TS14d_BE_1.5R']['net_exp_r']:+.3f}R/${em['TS14d_BE_1.5R']['total_net_pnl_usd']:+.0f} | "
            f"{em['TS14d_TRAIL_1.5R']['net_exp_r']:+.3f}R/${em['TS14d_TRAIL_1.5R']['total_net_pnl_usd']:+.0f} |"
        )
    lines.append("")

    # Crypto 1D vs 4H Entry Refinement
    if c4h:
        lines.append("### Crypto Pure 1D vs 4H Entry Refinement (2025-08-15 to 2026-12-15, $184, 0.20% RT)")
        lines.append("")
        lines.append("| Archetype | Pure 1D (N / NetR / PnL$) | 4H-Refined (N / NetR / PnL$) | Delta NetR |")
        lines.append("| :--- | ---: | ---: | ---: |")
        for arch, d4 in c4h.items():
            p1, p4 = d4["pure_1d"], d4["refined_4h"]
            lines.append(
                f"| `{arch}` | {p1['trades']} / {p1['net_exp_r']:+.4f} / ${p1['total_net_pnl_usd']:+.2f} | "
                f"{p4['trades']} / {p4['net_exp_r']:+.4f} / ${p4['total_net_pnl_usd']:+.2f} | "
                f"{p4['net_exp_r'] - p1['net_exp_r']:+.4f}R |"
            )
        lines.append("")

    # Section 5: US Multi-Year Walk-Forward Under Corrected Dime! Fees
    lines.append("## 5. US Spot LONG Multi-Year Walk-Forward Under Corrected Dime! Fees (2022H2-2026, $184)")
    lines.append("")
    lines.append("| Archetype | N | Base 0.421% NetR / PF / PnL$ | Free-Quota PnL$ (FreeLegs) | Stress 0.60% PnL$ | Legacy $1.18 PnL$ | Fee Drag% (Base) | MaxDD% | All-Sig R | Rand-1Slot R | Filtered<$6.67 |")
    lines.append("| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for arch in WAVE1B_ARCHETYPES:
        a = uwf[arch]
        mb, mfq, ms, ml = a["agg_base"], a["agg_free_quota"], a["agg_stress"], a["agg_legacy_118"]
        lines.append(
            f"| `{arch}` | {mb['trades']} | {mb['net_exp_r']:+.3f}R / {mb['net_pf']:.2f} / ${mb['total_net_pnl_usd']:+.2f} | "
            f"${mfq['total_net_pnl_usd']:+.2f} ({mfq['free_legs_used']}) | ${ms['total_net_pnl_usd']:+.2f} | "
            f"${ml['total_net_pnl_usd']:+.2f} | {_fmt_drag(mb['fee_drag_pct_gross'])} | "
            f"{mb['max_dd_pct']:.1f}% | {a['all_signals']['net_exp_r']:+.3f} | "
            f"{a['random_1slot']['mean_net_exp_r']:+.3f} | {a['filtered_below_667']} |"
        )
    lines.append("")
    lines.append("### US Year-by-Year Net PnL ($) / Trades (Base 0.421% RT, $184)")
    lines.append("")
    lines.append("| Archetype | 2022H2 | 2023 | 2024 | 2025 | 2026 |")
    lines.append("| :--- | ---: | ---: | ---: | ---: | ---: |")
    for arch in WAVE1B_ARCHETYPES:
        yb = uwf[arch]["yearly_base"]
        cells = [f"${yb[y]['total_net_pnl_usd']:+.2f} (N={yb[y]['trades']})" for y in ("2022H2", "2023", "2024", "2025", "2026")]
        lines.append(f"| `{arch}` | " + " | ".join(cells) + " |")
    lines.append("")

    # US Hold-Horizon A/B: 1-2W Swing vs 4-6W Positional
    lines.append("### US Hold-Horizon A/B: 1-2 Week Swing vs 4-6 Week Positional (Base 0.421% RT, $184)")
    lines.append("")
    lines.append("| Archetype | SWING 7d (N / PF / PnL$) | SWING 14d (N / PF / PnL$) | POS 30d (N / PF / PnL$) | POS 42d (N / PF / PnL$) |")
    lines.append("| :--- | ---: | ---: | ---: | ---: |")
    for arch in WAVE1B_ARCHETYPES:
        hm = uh[arch]
        cells = [f"{hm[k]['trades']} / {hm[k]['net_pf']:.2f} / ${hm[k]['total_net_pnl_usd']:+.2f}" for k in ("SWING_7d", "SWING_14d", "POS_30d", "POS_42d")]
        lines.append(f"| `{arch}` | " + " | ".join(cells) + " |")
    lines.append("")

    # US Capital Scaling
    lines.append("### US Notional Scaling ($184 / $350 / $600, Base 0.421% vs 1-Free-Trade/Mo)")
    lines.append("")
    lines.append("| Archetype | $184 Base PnL$ (Drag) | $184 FreeQ PnL$ | $350 Base PnL$ | $600 Base PnL$ |")
    lines.append("| :--- | ---: | ---: | ---: | ---: |")
    for arch in WAVE1B_ARCHETYPES:
        rows = {(int(r["notional_usd"]), bool(r["free_quota"])): r for r in usc[arch]}
        b184 = rows[(184, False)]
        f184 = rows[(184, True)]
        b350 = rows[(350, False)]
        b600 = rows[(600, False)]
        lines.append(
            f"| `{arch}` | ${b184['total_net_pnl_usd']:+.2f} ({_fmt_drag(b184['fee_drag_pct_gross'])}) | "
            f"${f184['total_net_pnl_usd']:+.2f} | ${b350['total_net_pnl_usd']:+.2f} | ${b600['total_net_pnl_usd']:+.2f} |"
        )
    lines.append("")

    # Section 6: Ranker v2 OOS Monotonicity
    lines.append("## 6. Conviction Ranker v2 Monotonicity Audit (Pooled B1+B2+B3 All-Signals)")
    lines.append("")
    lines.append("| Universe | Factor | N | Low NetR | Mid NetR | Top NetR | Top - Low | Spearman Rho | Status |")
    lines.append("| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- |")
    for key in ("CRYPTO_ALL_YEARS", "CRYPTO_2025_2026", "US_ALL_YEARS", "US_2025_2026"):
        block = mv2[key]
        if block.get("insufficient_n"):
            continue
        for r in [block["composite"]] + [block["sub_factors"][k] for k in V2_SUB_FACTOR_KEYS]:
            st = "STRICT" if r["monotonic_strict"] else ("TOP>LOW" if r["top_beats_low"] else "NO")
            lines.append(
                f"| {key} | `{r['factor']}` | {block['trades']} | {r['low_net_r']:+.4f} | "
                f"{r['mid_net_r']:+.4f} | {r['top_net_r']:+.4f} | {r['top_minus_low_r']:+.4f} | "
                f"{r['spearman_rho']:+.4f} | {st} |"
            )
    lines.append("")
    lines.append("## 7. Artifacts Generated")
    lines.append(f"- JSON: `{RESULTS_JSON_PATH}`")
    lines.append(f"- CSV: `{SUMMARY_CSV_PATH}`")
    lines.append(f"- Memo: `{REPORT_MD_PATH}`")
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Kairo v0.9.0 Wave 1b Read-Only R&D")
    parser.add_argument("--refresh-cache", action="store_true")
    args = parser.parse_args()

    res = run_wave1b(refresh_cache=args.refresh_cache)
    print("\n=== v0.9.0 WAVE 1b R&D COMPLETE ===")
    for mkt, wf in (("CRYPTO", res["crypto_wf"]), ("US", res["us_wf"])):
        best = max(WAVE1B_ARCHETYPES, key=lambda a: (wf[a]["gate"]["gates_passed"], wf[a]["agg_base"]["net_pf"]))
        g = wf[best]["gate"]
        mb = wf[best]["agg_base"]
        print(
            f"  [{mkt}] Best={best} -> {g['verdict']} ({g['gates_passed']}/7) | "
            f"N={mb['trades']} PF={mb['net_pf']:.3f} NetR={mb['net_exp_r']:+.4f} "
            f"PnL=${mb['total_net_pnl_usd']:+.2f} Drag={_fmt_drag(mb['fee_drag_pct_gross'])}"
        )
    print(f"Report: {REPORT_MD_PATH}")


if __name__ == "__main__":
    main()
