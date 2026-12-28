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

C3_PASS_2022_MAX_DD = 12.0
C3_PASS_OOS_MAX_DD = 12.0
C3_ARM_MAX_TD = 45


def compute_722_breadth_table(
    equities: dict[str, pd.DataFrame],
    dates: list[str],
) -> pd.DataFrame:
    """Compute causal daily breadth metrics across the cached 722+ US equity universe."""
    gt20_cols: dict[str, pd.Series] = {}
    gt50_cols: dict[str, pd.Series] = {}
    for sym, df in equities.items():
        if len(df) < 60:
            continue
        c = df["close"].astype(float)
        sma20 = c.rolling(20).mean()
        sma50 = c.rolling(50).mean()
        gt20_cols[sym] = (c > sma20).reindex(dates)
        gt50_cols[sym] = (c > sma50).reindex(dates)

    gt20_df = pd.DataFrame(gt20_cols, index=dates)
    gt50_df = pd.DataFrame(gt50_cols, index=dates)
    active_count = gt20_df.notna().sum(axis=1)
    pct_gt20 = gt20_df.mean(axis=1) * 100.0
    pct_gt50 = gt50_df.mean(axis=1) * 100.0
    surge_10d = pct_gt20 - pct_gt20.shift(10)
    thrust_ok = (surge_10d >= 20.0) | (pct_gt50 >= 45.0)
    return pd.DataFrame(
        {
            "active_count": active_count,
            "pct_gt_sma20": pct_gt20,
            "pct_gt_sma50": pct_gt50,
            "surge_10d_pp": surge_10d,
            "breadth_thrust_ok": thrust_ok.fillna(False),
        },
        index=dates,
    )


def _compute_rsp_breadth_proxy(rsp_df: pd.DataFrame, dates: list[str]) -> pd.Series:
    """Broad-market RSP > EMA20 proxy used ONLY for 2013-2021 IS (when 722-stock cache is unavailable)."""
    rsp_c = rsp_df["close"].astype(float).reindex(dates).ffill()
    rsp_ema20 = rsp_c.ewm(span=20, adjust=False).mean()
    return (rsp_c > rsp_ema20).fillna(False)


def simulate_vix_bridge(
    etfs: dict[str, pd.DataFrame],
    *,
    target_symbol: str,
    cross_threshold: float,
    exit_mode: str,
    hold_td: int,
    use_breadth_filter: bool,
    breadth_table: pd.DataFrame | None,
    rt_fee: float,
    start_date: str = IS_START,
    end_date: str | None = None,
) -> dict[str, Any]:
    """Causal VIX/VIX3M normalization bridge: evaluate t close -> execute at t+1 open.

    exit_mode options:
      - "fixed": exit after hold_td trading days
      - "handoff_spy_gate": exit when Kairo 2-State SPY Gate turns ACTIVE (min 5td, max hold_td)
      - "reinv_guard": handoff_spy_gate + defensive exit if VIX/VIX3M > 1.05 at t close
    """
    common_dates = sorted(
        set(etfs[target_symbol].index)
        & set(etfs["SPY"].index)
        & set(etfs["^VIX"].index)
        & set(etfs["^VIX3M"].index)
        & set(etfs["RSP"].index)
    )
    if end_date is not None:
        common_dates = [d for d in common_dates if d <= end_date]

    tgt_o = etfs[target_symbol]["open"].reindex(common_dates).ffill()
    tgt_c = etfs[target_symbol]["close"].reindex(common_dates).ffill()
    spy_df = etfs["SPY"].reindex(common_dates).ffill()
    spy_c = spy_df["close"]
    spy_active = compute_spy_2state_gate(spy_df)
    vix_c = etfs["^VIX"]["close"].reindex(common_dates).ffill()
    vix3m_c = etfs["^VIX3M"]["close"].reindex(common_dates).ffill().replace(0.0, np.nan)
    vix_ratio = (vix_c / vix3m_c).replace([np.inf, -np.inf], np.nan)

    rsp_proxy = _compute_rsp_breadth_proxy(etfs["RSP"], common_dates)
    if breadth_table is not None:
        b_ok_722 = breadth_table["breadth_thrust_ok"].reindex(common_dates).fillna(False)
        b_cnt = breadth_table["active_count"].reindex(common_dates).fillna(0)
        # Use 722-stock breadth wherever >= 400 stocks are populated, else RSP proxy (clearly labeled)
        breadth_ok = np.where(b_cnt >= 400, b_ok_722.to_numpy(dtype=bool), rsp_proxy.to_numpy(dtype=bool))
        breadth_ok_s = pd.Series(breadth_ok, index=common_dates)
    else:
        breadth_ok_s = rsp_proxy

    side_cost = side_cost_from_rt(rt_fee)

    # State variables
    armed = False
    arm_age = 0
    in_pos = False
    shares = 0.0
    cash_usd = 1.0
    held_td = 0
    entry_date = ""
    entry_price_net = 0.0
    trades: list[dict[str, Any]] = []
    rows: list[tuple[str, float, float, float, float]] = []

    start_idx = 1
    for i, d in enumerate(common_dates):
        if d >= start_date and i >= 2:
            start_idx = i
            break

    for i in range(start_idx, len(common_dates)):
        d_prev = common_dates[i - 1]
        d_cur = common_dates[i]

        vr_prev = float(vix_ratio.loc[d_prev]) if pd.notna(vix_ratio.loc[d_prev]) else np.nan
        vr_prev2 = float(vix_ratio.loc[common_dates[i - 2]]) if i >= 2 and pd.notna(vix_ratio.loc[common_dates[i - 2]]) else np.nan
        gate_prev = bool(spy_active.loc[d_prev])
        b_prev = bool(breadth_ok_s.loc[d_prev])

        day_fee_frac = 0.0
        day_switches = 0.0

        # Idle USD FCD compounds daily at 4.50% p.a.
        if not in_pos:
            cash_usd *= 1.0 + FCD_DAILY_RATE

        # Evaluate exits at d_prev close -> fill at d_cur open
        if in_pos:
            held_td += 1
            exit_reason = ""
            if exit_mode == "fixed":
                if held_td >= hold_td:
                    exit_reason = f"HOLD_{hold_td}TD"
            elif exit_mode == "handoff_spy_gate":
                if held_td >= 5 and gate_prev:
                    exit_reason = "SPY_GATE_HANDOFF"
                elif held_td >= hold_td:
                    exit_reason = f"MAX_HOLD_{hold_td}TD"
            elif exit_mode == "reinv_guard":
                if np.isfinite(vr_prev) and vr_prev > 1.05:
                    exit_reason = "VIX_REINVERSION_GUARD"
                elif held_td >= 5 and gate_prev:
                    exit_reason = "SPY_GATE_HANDOFF"
                elif held_td >= hold_td:
                    exit_reason = f"MAX_HOLD_{hold_td}TD"

            if exit_reason:
                o_p = float(tgt_o.loc[d_cur])
                gross_val = shares * o_p
                fee_usd = gross_val * side_cost
                net_proceeds = gross_val - fee_usd
                cash_usd = net_proceeds
                shares = 0.0
                in_pos = False
                day_fee_frac += side_cost
                day_switches += 0.5
                exit_price_net = o_p * (1.0 - side_cost)
                trades.append(
                    {
                        "symbol": target_symbol,
                        "entry_date": entry_date,
                        "exit_date": d_cur,
                        "held_td": held_td,
                        "exit_reason": exit_reason,
                        "net_ret_pct": round(((exit_price_net / entry_price_net) - 1.0) * 100.0, 3),
                    }
                )
                held_td = 0
                # Re-arm immediately if exited on re-inversion
                if exit_reason == "VIX_REINVERSION_GUARD":
                    armed = True
                    arm_age = 0

        # Evaluate arming & entry strictly from d_prev close -> fill at d_cur open
        if not in_pos and np.isfinite(vr_prev):
            if vr_prev > 1.0:
                armed = True
                arm_age = 0
            elif armed:
                arm_age += 1
                if arm_age > C3_ARM_MAX_TD:
                    armed = False
                    arm_age = 0

            crossed_below = (
                armed
                and vr_prev <= cross_threshold
                and (not np.isfinite(vr_prev2) or vr_prev2 > cross_threshold or cross_threshold == 0.95)
                and vr_prev < 1.0
            )
            if crossed_below and (not use_breadth_filter or b_prev):
                o_p = float(tgt_o.loc[d_cur])
                fee_usd = cash_usd * side_cost
                invest_usd = cash_usd - fee_usd
                shares = invest_usd / o_p if o_p > 0 else 0.0
                cash_usd = 0.0
                in_pos = True
                armed = False
                arm_age = 0
                held_td = 0
                entry_date = d_cur
                entry_price_net = o_p * (1.0 + side_cost)
                day_fee_frac += side_cost
                day_switches += 0.5

        total_eq = (shares * float(tgt_c.loc[d_cur])) if in_pos else cash_usd
        invested_frac = 1.0 if in_pos else 0.0
        rows.append((d_cur, total_eq, day_fee_frac, day_switches, invested_frac))

    hist = pd.DataFrame(
        rows,
        columns=["date", "equity", "fee_frac", "switches", "invested_frac"],
    ).set_index("date")
    hist["daily_ret"] = hist["equity"].pct_change().fillna(0.0)
    return {
        "history": hist,
        "trades": trades,
        "spy_close": spy_c,
        "spy_active": spy_active,
    }


def _eval_win(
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


def run_candidate3(
    etfs: dict[str, pd.DataFrame],
    equities: dict[str, pd.DataFrame],
) -> dict[str, Any]:
    """Run Candidate 3 (^VIX/^VIX3M normalization + 722-stock breadth thrust bridge)."""
    spy_dates = sorted(etfs["SPY"].index.tolist())
    breadth_table = compute_722_breadth_table(equities, spy_dates)

    # Diagnostic summary of 722-stock breadth coverage
    b_oos = breadth_table.loc[breadth_table.index >= OOS_START]
    breadth_meta = {
        "equity_symbols_loaded": len(equities),
        "oos_days": int(len(b_oos)),
        "oos_min_active_stocks": int(b_oos["active_count"].min()) if len(b_oos) else 0,
        "oos_median_active_stocks": int(b_oos["active_count"].median()) if len(b_oos) else 0,
        "oos_thrust_true_days": int(b_oos["breadth_thrust_ok"].sum()) if len(b_oos) else 0,
        "is_2013_2021_note": "722-stock OHLCV cache starts 2021-12-20; IS breadth-filtered variants use RSP > EMA20 proxy (clearly labeled).",
    }

    configs: list[dict[str, Any]] = [
        {"name": "SPY_VIX_lt100_Fixed42", "symbol": "SPY", "cross": 1.00, "exit_mode": "fixed", "hold_td": 42, "breadth": False},
        {"name": "SPY_VIX_lt100_Handoff63", "symbol": "SPY", "cross": 1.00, "exit_mode": "handoff_spy_gate", "hold_td": 63, "breadth": False},
        {"name": "SPY_VIX_le095_Reinv63", "symbol": "SPY", "cross": 0.95, "exit_mode": "reinv_guard", "hold_td": 63, "breadth": False},
        {"name": "SPY_VIX_lt100_Reinv63_B722", "symbol": "SPY", "cross": 1.00, "exit_mode": "reinv_guard", "hold_td": 63, "breadth": True},
        {"name": "QQQ_VIX_lt100_Fixed42", "symbol": "QQQ", "cross": 1.00, "exit_mode": "fixed", "hold_td": 42, "breadth": False},
        {"name": "QQQ_VIX_le095_Reinv63", "symbol": "QQQ", "cross": 0.95, "exit_mode": "reinv_guard", "hold_td": 63, "breadth": False},
        {"name": "QQQ_VIX_lt100_Reinv63_B722", "symbol": "QQQ", "cross": 1.00, "exit_mode": "reinv_guard", "hold_td": 63, "breadth": True},
        {"name": "SPY_VIX_le095_Fixed21_B722", "symbol": "SPY", "cross": 0.95, "exit_mode": "fixed", "hold_td": 21, "breadth": True},
    ]
    n_trials = len(configs)

    variant_results: list[dict[str, Any]] = []
    fee_matrix: list[dict[str, Any]] = []

    for cfg in configs:
        base_windows: dict[str, Any] = {}
        cash_slice_oos: dict[str, Any] = {}
        oos_trade_stats: dict[str, Any] = {}

        for rt_fee in FEE_GRID_RT:
            sim_full = simulate_vix_bridge(
                etfs,
                target_symbol=cfg["symbol"],
                cross_threshold=cfg["cross"],
                exit_mode=cfg["exit_mode"],
                hold_td=cfg["hold_td"],
                use_breadth_filter=cfg["breadth"],
                breadth_table=breadth_table,
                rt_fee=rt_fee,
                start_date=IS_START,
            )
            hist_full = sim_full["history"]
            spy_close = sim_full["spy_close"]
            cash_mask = ~sim_full["spy_active"]

            w_is = _eval_win(hist_full, spy_close, IS_START, IS_END, n_trials=n_trials)
            w_2022 = _eval_win(hist_full, spy_close, STRESS_2022_START, STRESS_2022_END, n_trials=n_trials)
            w_oos = _eval_win(hist_full, spy_close, OOS_START, None, n_trials=n_trials)
            w_all = _eval_win(hist_full, spy_close, IS_START, None, n_trials=n_trials)

            fee_matrix.append(
                {
                    "variant": cfg["name"],
                    "rt_fee_pct": round(rt_fee * 100.0, 3),
                    "stress_2022_ret_pct": w_2022["total_ret_pct"],
                    "stress_2022_max_dd_pct": w_2022["max_dd_pct"],
                    "oos_cagr_pct": w_oos["cagr_pct"],
                    "oos_net_alpha_fcd_pct": w_oos["net_alpha_vs_fcd_pct"],
                    "oos_max_dd_pct": w_oos["max_dd_pct"],
                    "oos_sharpe": w_oos["sharpe"],
                    "oos_switches_yr": w_oos["switches_per_yr"],
                }
            )

            if abs(rt_fee - BASELINE_RT_FEE) < 1e-9:
                oos_sub = hist_full.loc[hist_full.index >= OOS_START]
                cash_slice_oos = compute_cash_slice_metrics(oos_sub["daily_ret"], cash_mask)
                oos_trades = [t for t in sim_full["trades"] if t["entry_date"] >= OOS_START]
                trades_2022 = [t for t in sim_full["trades"] if STRESS_2022_START <= t["entry_date"] <= STRESS_2022_END]
                wins_oos = sum(1 for t in oos_trades if t["net_ret_pct"] > 0)
                oos_trade_stats = {
                    "trades_oos": len(oos_trades),
                    "trades_2022": len(trades_2022),
                    "win_rate_oos_pct": round((wins_oos / len(oos_trades)) * 100.0, 1) if oos_trades else 0.0,
                    "avg_net_ret_oos_pct": round(float(np.mean([t["net_ret_pct"] for t in oos_trades])), 2) if oos_trades else 0.0,
                    "avg_hold_td_oos": round(float(np.mean([t["held_td"] for t in oos_trades])), 1) if oos_trades else 0.0,
                }
                base_windows = {
                    "is_2013_2021": w_is,
                    "stress_2022": w_2022,
                    "oos_2022_2026": w_oos,
                    "full_2013_2026": w_all,
                }

        s22 = base_windows["stress_2022"]
        oos = base_windows["oos_2022_2026"]
        ok_2022_dd = s22["max_dd_pct"] <= C3_PASS_2022_MAX_DD
        ok_oos_dd = oos["max_dd_pct"] <= C3_PASS_OOS_MAX_DD
        ok_alpha = oos["net_alpha_vs_fcd_pct"] > 0.0
        verdict = "PASS" if (ok_2022_dd and ok_oos_dd and ok_alpha) else "FAIL"

        variant_results.append(
            {
                "variant": cfg["name"],
                "symbol": cfg["symbol"],
                "cross_threshold": cfg["cross"],
                "exit_mode": cfg["exit_mode"],
                "hold_td": cfg["hold_td"],
                "use_breadth_filter": cfg["breadth"],
                "windows": base_windows,
                "oos_trade_stats": oos_trade_stats,
                "cash_regime_slice_oos": cash_slice_oos,
                "gates": {
                    "stress_2022_max_dd_le_12": ok_2022_dd,
                    "oos_max_dd_le_12": ok_oos_dd,
                    "oos_net_alpha_vs_fcd_gt_0": ok_alpha,
                },
                "verdict": verdict,
            }
        )

    passing = [r for r in variant_results if r["verdict"] == "PASS"]
    if passing:
        best = max(passing, key=lambda r: (r["windows"]["oos_2022_2026"]["net_alpha_vs_fcd_pct"], -r["windows"]["stress_2022"]["max_dd_pct"]))
        overall_verdict = "PASS"
    else:
        best = max(variant_results, key=lambda r: (r["windows"]["oos_2022_2026"]["net_alpha_vs_fcd_pct"], -r["windows"]["stress_2022"]["max_dd_pct"]))
        overall_verdict = "FAIL"

    return {
        "candidate": "Candidate 3: ^VIX/^VIX3M Normalization + 722-Stock Breadth Thrust Bridge",
        "breadth_meta": breadth_meta,
        "defensive_cash": f"Native KKP Dime! USD FCD {FCD_ANNUAL_RATE * 100.0:.2f}% p.a. (0% switch fee)",
        "pass_gates": {
            "stress_2022_max_dd_max_pct": C3_PASS_2022_MAX_DD,
            "oos_max_dd_max_pct": C3_PASS_OOS_MAX_DD,
            "oos_net_alpha_vs_fcd_gt_0": True,
        },
        "overall_verdict": overall_verdict,
        "best_variant": best["variant"],
        "variants": variant_results,
        "fee_sensitivity_matrix": fee_matrix,
    }
