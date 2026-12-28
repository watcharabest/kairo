from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from skills_rd.wave5.common import (
    BASELINE_RT_FEE,
    FCD_ANNUAL_RATE,
    FCD_DAILY_RATE,
    FEE_GRID_RT,
    IS_END,
    IS_START,
    OOS_START,
    STRESS_2022_END,
    STRESS_2022_START,
    compute_cash_slice_metrics,
    compute_spy_2state_gate,
    side_cost_from_rt,
    slice_window,
    summarize_equity_curve,
)

CANARY_SYMBOL = "TIP"
OFFENSIVE_UNIVERSE: tuple[str, ...] = ("SPY", "QQQ", "GLD", "DBC")
MOM_WINDOWS: tuple[int, ...] = (21, 63, 126, 252)

HAA_PASS_OOS_CAGR_MIN = 7.5
HAA_PASS_OOS_MAX_DD = 15.0
HAA_PASS_MAX_SWITCHES_YR = 8.0


def compute_13612u(close: pd.Series) -> pd.Series:
    """Compute unweighted 13612U momentum score: (1M + 3M + 6M + 12M) / 4 using t close only."""
    c = close.astype(float)
    parts = [c.pct_change(w) for w in MOM_WINDOWS]
    return sum(parts) / float(len(parts))


def _month_end_dates(dates: list[str]) -> set[str]:
    if not dates:
        return set()
    s = pd.Series(dates, index=pd.to_datetime(dates))
    last_per_month = s.groupby(s.index.to_period("M")).last()
    return set(last_per_month.tolist())


def _select_haa_targets(
    date_prev: str,
    scores: dict[str, pd.Series],
    spy_active_prev: bool,
    *,
    top_k: int,
    pos_filter: bool,
    cash_only: bool,
) -> dict[str, float]:
    """Return target asset weights at t close (remainder sits in native USD FCD)."""
    if cash_only and spy_active_prev:
        return {}

    tip_val = float(scores[CANARY_SYMBOL].loc[date_prev]) if date_prev in scores[CANARY_SYMBOL].index else float("nan")
    if not np.isfinite(tip_val) or tip_val <= 0.0:
        return {}

    ranked: list[tuple[float, str]] = []
    for sym in OFFENSIVE_UNIVERSE:
        val = float(scores[sym].loc[date_prev]) if date_prev in scores[sym].index else float("nan")
        if np.isfinite(val):
            ranked.append((val, sym))
    if not ranked:
        return {}

    # Deterministic tie-break: highest score first, then alphabetical symbol
    ranked.sort(key=lambda item: (-item[0], item[1]))
    chosen = ranked[:top_k]
    slot_w = 1.0 / float(top_k)

    targets: dict[str, float] = {}
    for val, sym in chosen:
        if pos_filter and val <= 0.0:
            continue
        targets[sym] = slot_w
    return targets


def simulate_haa_variant(
    etfs: dict[str, pd.DataFrame],
    *,
    top_k: int,
    pos_filter: bool,
    cash_only: bool,
    rt_fee: float,
    start_date: str = IS_START,
) -> dict[str, Any]:
    """Simulate HAA-Simple strictly causally: signal at month-end t close -> fill at t+1 open.

    All unallocated / defensive weight earns native KKP Dime! USD FCD (4.50% p.a., 0% switch fee).
    Turnover fee applies strictly to abs(target_w - drifted_w) at t+1 open.
    """
    required = (CANARY_SYMBOL,) + OFFENSIVE_UNIVERSE
    common_dates = sorted(set.intersection(*(set(etfs[s].index) for s in required)))
    if len(common_dates) < 300:
        raise RuntimeError(f"Insufficient aligned HAA dates: {len(common_dates)}")

    opens = {s: etfs[s]["open"].reindex(common_dates).ffill() for s in OFFENSIVE_UNIVERSE}
    closes = {s: etfs[s]["close"].reindex(common_dates).ffill() for s in required}
    scores = {s: compute_13612u(closes[s]) for s in required}
    spy_active = compute_spy_2state_gate(etfs["SPY"].reindex(common_dates).ffill())
    month_ends = _month_end_dates(common_dates)
    side_cost = side_cost_from_rt(rt_fee)

    # Portfolio state held in exact dollar amounts per asset + USD FCD cash
    equity_rows: list[tuple[str, float, float, float, float]] = []
    # (date, equity, day_fee_frac, day_switches, invested_frac)
    rebalance_log: list[dict[str, Any]] = []

    shares: dict[str, float] = {s: 0.0 for s in OFFENSIVE_UNIVERSE}
    cash_usd = 1.0
    prev_total = 1.0

    start_idx = 1
    for i, d in enumerate(common_dates):
        if d >= start_date and i >= 260:
            start_idx = i
            break

    for i in range(start_idx, len(common_dates)):
        d_prev = common_dates[i - 1]
        d_cur = common_dates[i]

        day_fee_frac = 0.0
        day_switches = 0.0

        # Idle USD FCD compounds daily at 4.50% p.a. (0% switch fee)
        cash_usd *= 1.0 + FCD_DAILY_RATE

        # Check month-end signal strictly from d_prev close -> rebalance at d_cur open
        if d_prev in month_ends or i == start_idx:
            targets = _select_haa_targets(
                d_prev,
                scores,
                bool(spy_active.loc[d_prev]),
                top_k=top_k,
                pos_filter=pos_filter,
                cash_only=cash_only,
            )

            # Value portfolio at d_cur open before trading
            open_vals = {s: shares[s] * float(opens[s].loc[d_cur]) for s in OFFENSIVE_UNIVERSE}
            pre_eq = cash_usd + sum(open_vals.values())

            traded_notional = 0.0
            slot_events = 0.0
            new_shares: dict[str, float] = {}
            target_total_eq = 0.0

            for s in OFFENSIVE_UNIVERSE:
                o_p = float(opens[s].loc[d_cur])
                cur_val = open_vals[s]
                cur_w = cur_val / pre_eq if pre_eq > 0 else 0.0
                tgt_w = targets.get(s, 0.0)
                tgt_val = pre_eq * tgt_w
                delta_val = tgt_val - cur_val
                if abs(delta_val) > 1e-6 * pre_eq:
                    traded_notional += abs(delta_val)
                    # Count entry/exit transitions as 0.5 per leg so 1 full entry+exit round-trip = 1.0 switch
                    if (cur_w <= 1e-6 and tgt_w > 1e-6) or (cur_w > 1e-6 and tgt_w <= 1e-6):
                        slot_events += 0.5
                    elif abs(tgt_w - cur_w) > 0.15:
                        slot_events += 0.5 * abs(tgt_w - cur_w) / max(tgt_w, cur_w)
                new_shares[s] = tgt_val / o_p if tgt_w > 0.0 and o_p > 0.0 else 0.0
                target_total_eq += tgt_val

            fee_usd = traded_notional * side_cost
            if pre_eq > 0.0 and fee_usd > 0.0:
                # Deduct transaction cost proportionally from cash/equity cleanly
                scale = (pre_eq - fee_usd) / pre_eq
                for s in OFFENSIVE_UNIVERSE:
                    shares[s] = new_shares[s] * scale
                cash_usd = max(0.0, (pre_eq - target_total_eq) * scale)
                day_fee_frac = fee_usd / pre_eq
                day_switches = slot_events
            else:
                shares = new_shares
                cash_usd = max(0.0, pre_eq - target_total_eq)

            if d_prev in month_ends:
                rebalance_log.append(
                    {
                        "signal_date": d_prev,
                        "fill_date": d_cur,
                        "tip_13612u": round(float(scores[CANARY_SYMBOL].loc[d_prev]), 4),
                        "spy_active": bool(spy_active.loc[d_prev]),
                        "targets": targets,
                        "fee_bps": round(day_fee_frac * 10_000.0, 2),
                        "switch_units": round(day_switches, 2),
                    }
                )

        # Mark-to-market at d_cur close
        close_vals = {s: shares[s] * float(closes[s].loc[d_cur]) for s in OFFENSIVE_UNIVERSE}
        invested_usd = sum(close_vals.values())
        total_eq = cash_usd + invested_usd
        invested_frac = invested_usd / total_eq if total_eq > 0 else 0.0

        equity_rows.append((d_cur, total_eq, day_fee_frac, day_switches, invested_frac))
        prev_total = total_eq

    hist = pd.DataFrame(
        equity_rows,
        columns=["date", "equity", "fee_frac", "switches", "invested_frac"],
    ).set_index("date")
    hist["daily_ret"] = hist["equity"].pct_change().fillna(0.0)
    return {
        "history": hist,
        "rebalances": rebalance_log,
        "spy_close": closes["SPY"],
        "spy_active": spy_active,
    }


def _evaluate_window(
    hist: pd.DataFrame,
    spy_close: pd.Series,
    start: str,
    end: str | None,
    *,
    n_trials: int,
) -> dict[str, Any]:
    eq_slice = slice_window(hist["equity"], start, end)
    if eq_slice.empty:
        return summarize_equity_curve(eq_slice, spy_close=spy_close, n_trials=n_trials)
    sub = hist.loc[eq_slice.index]
    return summarize_equity_curve(
        eq_slice,
        fcd_annual_rate=FCD_ANNUAL_RATE,
        spy_close=spy_close,
        switches=float(sub["switches"].sum()),
        fee_drag_total_frac=float(sub["fee_frac"].sum()),
        time_in_market_frac=float(sub["invested_frac"].mean()),
        n_trials=n_trials,
    )


def run_candidate2(etfs: dict[str, pd.DataFrame]) -> dict[str, Any]:
    """Run Candidate 2 (HAA-Simple) across bounded variants and 0.421%/0.50%/0.60% RT fee grid."""
    variants: list[dict[str, Any]] = [
        {"name": "HAA_Top1_PosFilter", "top_k": 1, "pos_filter": True, "cash_only": False},
        {"name": "HAA_Top2_PosFilter", "top_k": 2, "pos_filter": True, "cash_only": False},
        {"name": "HAA_Top1_NoFilter", "top_k": 1, "pos_filter": False, "cash_only": False},
        {"name": "HAA_Top2_NoFilter", "top_k": 2, "pos_filter": False, "cash_only": False},
        {"name": "HAA_Top1_CashOnly", "top_k": 1, "pos_filter": True, "cash_only": True},
        {"name": "HAA_Top2_CashOnly", "top_k": 2, "pos_filter": True, "cash_only": True},
    ]
    n_trials = len(variants)

    variant_results: list[dict[str, Any]] = []
    fee_matrix: list[dict[str, Any]] = []

    for v in variants:
        base_metrics: dict[str, Any] = {}
        cash_slice_oos: dict[str, Any] = {}
        sample_rebalances: list[dict[str, Any]] = []

        for rt_fee in FEE_GRID_RT:
            sim = simulate_haa_variant(
                etfs,
                top_k=v["top_k"],
                pos_filter=v["pos_filter"],
                cash_only=v["cash_only"],
                rt_fee=rt_fee,
            )
            hist = sim["history"]
            spy_close = sim["spy_close"]
            cash_mask = ~sim["spy_active"]

            w_is = _evaluate_window(hist, spy_close, IS_START, IS_END, n_trials=n_trials)
            w_2022 = _evaluate_window(hist, spy_close, STRESS_2022_START, STRESS_2022_END, n_trials=n_trials)
            w_oos = _evaluate_window(hist, spy_close, OOS_START, None, n_trials=n_trials)
            w_full = _evaluate_window(hist, spy_close, IS_START, None, n_trials=n_trials)

            fee_matrix.append(
                {
                    "variant": v["name"],
                    "rt_fee_pct": round(rt_fee * 100.0, 3),
                    "oos_cagr_pct": w_oos["cagr_pct"],
                    "oos_net_alpha_fcd_pct": w_oos["net_alpha_vs_fcd_pct"],
                    "oos_max_dd_pct": w_oos["max_dd_pct"],
                    "oos_sharpe": w_oos["sharpe"],
                    "oos_switches_yr": w_oos["switches_per_yr"],
                    "oos_fee_drag_pct": w_oos["annual_fee_drag_pct"],
                    "full_cagr_pct": w_full["cagr_pct"],
                    "full_max_dd_pct": w_full["max_dd_pct"],
                }
            )

            if abs(rt_fee - BASELINE_RT_FEE) < 1e-9:
                oos_sub = hist.loc[hist.index >= OOS_START]
                cash_slice_oos = compute_cash_slice_metrics(oos_sub["daily_ret"], cash_mask)
                base_metrics = {
                    "is_2013_2021": w_is,
                    "stress_2022": w_2022,
                    "oos_2022_2026": w_oos,
                    "full_2013_2026": w_full,
                }
                sample_rebalances = sim["rebalances"][-6:]

        oos = base_metrics["oos_2022_2026"]
        ok_cagr = oos["cagr_pct"] >= HAA_PASS_OOS_CAGR_MIN
        ok_dd = oos["max_dd_pct"] <= HAA_PASS_OOS_MAX_DD
        ok_sw = oos["switches_per_yr"] <= HAA_PASS_MAX_SWITCHES_YR
        verdict = "PASS" if (ok_cagr and ok_dd and ok_sw) else "FAIL"

        variant_results.append(
            {
                "variant": v["name"],
                "top_k": v["top_k"],
                "pos_filter": v["pos_filter"],
                "cash_only": v["cash_only"],
                "windows": base_metrics,
                "cash_regime_slice_oos": cash_slice_oos,
                "gates": {
                    "oos_cagr_ge_7_5": ok_cagr,
                    "oos_max_dd_le_15": ok_dd,
                    "oos_switches_le_8": ok_sw,
                },
                "verdict": verdict,
                "recent_rebalances": sample_rebalances,
            }
        )

    # Identify best passing primary (standalone) variant
    standalone = [r for r in variant_results if not r["cash_only"]]
    passing_standalone = [r for r in standalone if r["verdict"] == "PASS"]
    if passing_standalone:
        best = max(passing_standalone, key=lambda r: (r["windows"]["oos_2022_2026"]["sharpe"], r["windows"]["oos_2022_2026"]["cagr_pct"]))
        overall_verdict = "PASS"
    else:
        best = max(standalone, key=lambda r: (r["windows"]["oos_2022_2026"]["cagr_pct"], -r["windows"]["oos_2022_2026"]["max_dd_pct"]))
        overall_verdict = "FAIL"

    return {
        "candidate": "Candidate 2: Tactical Canary ETF Rotation (HAA-Simple)",
        "canary": CANARY_SYMBOL,
        "offensive_universe": list(OFFENSIVE_UNIVERSE),
        "defensive_cash": f"Native KKP Dime! USD FCD {FCD_ANNUAL_RATE * 100.0:.2f}% p.a. (0% switch fee)",
        "pass_gates": {
            "oos_cagr_min_pct": HAA_PASS_OOS_CAGR_MIN,
            "oos_max_dd_max_pct": HAA_PASS_OOS_MAX_DD,
            "switches_per_yr_max": HAA_PASS_MAX_SWITCHES_YR,
        },
        "overall_verdict": overall_verdict,
        "best_variant": best["variant"],
        "variants": variant_results,
        "fee_sensitivity_matrix": fee_matrix,
    }
