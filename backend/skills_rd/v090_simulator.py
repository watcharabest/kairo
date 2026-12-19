from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
import math
from typing import Any, Literal

from scripts.walk_forward_backtest import find_realistic_entry_fill

from skills_rd.v090_archetypes import (
    Market,
    SUB_FACTOR_KEYS,
    evaluate_archetype,
    lookup_benchmark_ctx,
)


@dataclass(frozen=True)
class CostConfig:
    label: str
    notional_usd: float
    fixed_rt_fee_usd: float
    slippage_bps_per_side: float
    pct_fee_per_side: float = 0.0

    @property
    def slip_rate(self) -> float:
        return self.slippage_bps_per_side / 10_000.0


def us_dime_cost(notional_usd: float = 184.0, slippage_bps_per_side: float = 5.0) -> CostConfig:
    return CostConfig(
        label=f"US_${int(notional_usd)}_slip{int(slippage_bps_per_side)}bps",
        notional_usd=notional_usd,
        fixed_rt_fee_usd=1.18,
        slippage_bps_per_side=slippage_bps_per_side,
        pct_fee_per_side=0.0,
    )


def crypto_spot_cost(notional_usd: float = 184.0, rt_total_pct: float = 0.20) -> CostConfig:
    # Split total RT friction evenly across entry/exit as slippage + fee
    half_bps = (rt_total_pct * 100.0) / 2.0
    return CostConfig(
        label=f"CRYPTO_${int(notional_usd)}_rt{rt_total_pct:.2f}pct",
        notional_usd=notional_usd,
        fixed_rt_fee_usd=0.0,
        slippage_bps_per_side=half_bps / 2.0,
        pct_fee_per_side=(half_bps / 2.0) / 10_000.0,
    )


def _parse_ts(raw: str) -> datetime:
    text = str(raw).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def simulate_swing_trade(
    *,
    candidate: dict[str, Any],
    signal_idx: int,
    candles: list[dict[str, Any]],
    cost: CostConfig,
    time_stop_days: float = 14.0,
    breakeven_r: float | None = None,
    conditional_time_stop: bool = False,
) -> tuple[dict[str, Any] | None, int]:
    """Strictly causal single-trade Spot LONG simulator with real friction and 3-exit rules."""
    archetype = str(candidate["archetype"])
    sl = float(candidate["sl"])
    tp = float(candidate["tp"])
    ref_close = float(candidate["ref_close"])
    atr14 = float(candidate["atr14"])

    if signal_idx + 1 >= len(candles) - 1:
        return None, signal_idx

    if archetype == "V0_BASELINE":
        fill = find_realistic_entry_fill(
            signal_idx=signal_idx,
            side="LONG",
            entry_low=float(candidate["entry_low"]),
            entry_high=float(candidate["entry_high"]),
            stop_loss=sl,
            candles=candles,
            max_wait_bars=3,
        )
        if fill is None:
            return None, signal_idx
        entry_idx, raw_entry = fill
        walk_start = entry_idx + 1
    else:
        entry_idx = signal_idx + 1
        raw_entry = float(candles[entry_idx]["open"])
        # Gap-invalidation guard: skip if next open already broke SL, hit TP, or gapped > +1.0 ATR
        if raw_entry <= sl or raw_entry >= tp or (raw_entry - ref_close) > 1.0 * atr14:
            return None, signal_idx
        walk_start = entry_idx

    if walk_start >= len(candles):
        return None, entry_idx

    slip_rate = cost.slip_rate
    fill_entry = raw_entry * (1.0 + slip_rate)
    if fill_entry <= sl:
        return None, entry_idx

    qty = cost.notional_usd / fill_entry
    initial_risk_dist = fill_entry - sl
    initial_risk_usd = initial_risk_dist * qty
    if initial_risk_usd <= 0.0:
        return None, entry_idx

    entry_ts = str(candles[entry_idx]["timestamp"])
    entry_dt = _parse_ts(entry_ts)

    active_sl = sl
    be_armed = False
    settled = False
    exit_idx = len(candles) - 1
    exit_ts = str(candles[exit_idx]["timestamp"])
    raw_exit = float(candles[exit_idx]["close"])
    exit_reason = "UNSETTLED"

    for k in range(walk_start, len(candles)):
        bar = candles[k]
        bar_open = float(bar["open"])
        bar_high = float(bar["high"])
        bar_low = float(bar["low"])
        bar_close = float(bar["close"])
        bar_ts = str(bar["timestamp"])
        bar_dt = _parse_ts(bar_ts)

        hit_sl = bar_low <= active_sl
        hit_tp = bar_high >= tp

        if hit_sl and hit_tp:
            raw_exit = bar_open if bar_open <= active_sl else active_sl
            exit_reason = "BE_SCRATCH" if be_armed else "SL_HIT"
            exit_idx = k
            exit_ts = bar_ts
            settled = True
            break
        if hit_sl:
            raw_exit = bar_open if bar_open <= active_sl else active_sl
            exit_reason = "BE_SCRATCH" if be_armed else "SL_HIT"
            exit_idx = k
            exit_ts = bar_ts
            settled = True
            break
        if hit_tp:
            raw_exit = tp
            exit_reason = "TP_HIT"
            exit_idx = k
            exit_ts = bar_ts
            settled = True
            break

        held_days = (bar_dt - entry_dt).total_seconds() / 86400.0
        if held_days >= time_stop_days:
            if (not conditional_time_stop) or (bar_close <= fill_entry):
                raw_exit = bar_close
                exit_reason = "TIME_STOP"
                exit_idx = k
                exit_ts = bar_ts
                settled = True
                break

        # Causal Breakeven arming at bar close -> active from bar k + 1
        if breakeven_r is not None and not be_armed:
            if (bar_high - fill_entry) >= breakeven_r * initial_risk_dist:
                active_sl = fill_entry * (1.0 + 2.0 * slip_rate)
                be_armed = True

    if not settled:
        # Zero candles[-1] fallback: exclude unsettled tail from closed-trade metrics
        return None, exit_idx

    exit_fill = raw_exit * (1.0 - slip_rate)
    entry_fee = cost.fixed_rt_fee_usd / 2.0 + (fill_entry * qty) * cost.pct_fee_per_side
    exit_fee = cost.fixed_rt_fee_usd / 2.0 + (exit_fill * qty) * cost.pct_fee_per_side
    total_fees_usd = entry_fee + exit_fee

    gross_pnl_usd = (raw_exit - raw_entry) * qty
    net_pnl_usd = (exit_fill - fill_entry) * qty - total_fees_usd
    total_cost_usd = gross_pnl_usd - net_pnl_usd

    gross_r = gross_pnl_usd / initial_risk_usd
    net_r = net_pnl_usd / initial_risk_usd
    net_pct = (net_pnl_usd / cost.notional_usd) * 100.0
    hold_days = max(0.0, (_parse_ts(exit_ts) - entry_dt).total_seconds() / 86400.0)

    rec: dict[str, Any] = {
        "archetype": archetype,
        "symbol": candidate["symbol"],
        "market": candidate["market"],
        "signal_ts": candidate["signal_ts"],
        "entry_ts": entry_ts,
        "exit_ts": exit_ts,
        "entry_date": entry_ts[:10],
        "exit_date": exit_ts[:10],
        "raw_entry": round(raw_entry, 6),
        "fill_entry": round(fill_entry, 6),
        "raw_exit": round(raw_exit, 6),
        "exit_fill": round(exit_fill, 6),
        "sl": round(sl, 6),
        "tp": round(tp, 6),
        "atr_pct": round(float(candidate["atr_pct"]), 4),
        "stop_dist_pct": round((initial_risk_dist / fill_entry) * 100.0, 4),
        "notional_usd": cost.notional_usd,
        "gross_pnl_usd": round(gross_pnl_usd, 4),
        "net_pnl_usd": round(net_pnl_usd, 4),
        "total_cost_usd": round(total_cost_usd, 4),
        "gross_r": round(gross_r, 4),
        "net_r": round(net_r, 4),
        "net_pct": round(net_pct, 4),
        "hold_days": round(hold_days, 2),
        "exit_reason": exit_reason,
        "be_armed": be_armed,
        "conviction_score": float(candidate["conviction_score"]),
        "sub_factors": dict(candidate["sub_factors"]),
    }
    return rec, exit_idx


def precompute_signals(
    *,
    archetype: str,
    market: Market,
    universe: dict[str, list[dict[str, Any]]],
    bench_contexts: list[dict[str, Any]],
    start_date: str,
    end_date: str,
) -> dict[str, list[tuple[dict[str, Any], int]]]:
    """Scan universe causally and return date -> list[(candidate, signal_idx)]."""
    by_date: dict[str, list[tuple[dict[str, Any], int]]] = {}
    for sym, candles in sorted(universe.items()):
        if len(candles) < 70:
            continue
        ptr = 0
        for t in range(65, len(candles) - 2):
            d = str(candles[t]["timestamp"])[:10]
            ptr, b_ctx = lookup_benchmark_ctx(d, bench_contexts, ptr)
            if d < start_date or d > end_date:
                continue
            cand = evaluate_archetype(
                archetype=archetype,
                symbol=sym,
                market=market,
                candles=candles[max(0, t - 199) : t + 1],
                bench_ctx=b_ctx,
            )
            if cand is not None:
                by_date.setdefault(d, []).append((cand, t))
    return by_date


def run_all_signals(
    *,
    signals_by_date: dict[str, list[tuple[dict[str, Any], int]]],
    universe: dict[str, list[dict[str, Any]]],
    cost: CostConfig,
    time_stop_days: float = 14.0,
    breakeven_r: float | None = None,
    conditional_time_stop: bool = False,
) -> list[dict[str, Any]]:
    """Pooled all-signals replay (max 1 open per symbol at a time)."""
    busy_until: dict[str, str] = {}
    trades: list[dict[str, Any]] = []
    for d in sorted(signals_by_date.keys()):
        for cand, sig_idx in signals_by_date[d]:
            sym = str(cand["symbol"])
            if sym in busy_until and d <= busy_until[sym]:
                continue
            rec, _ = simulate_swing_trade(
                candidate=cand,
                signal_idx=sig_idx,
                candles=universe[sym],
                cost=cost,
                time_stop_days=time_stop_days,
                breakeven_r=breakeven_r,
                conditional_time_stop=conditional_time_stop,
            )
            if rec is not None:
                trades.append(rec)
                busy_until[sym] = rec["exit_date"]
    return trades


def run_single_slot_independent(
    *,
    signals_by_date: dict[str, list[tuple[dict[str, Any], int]]],
    universe: dict[str, list[dict[str, Any]]],
    cost: CostConfig,
    time_stop_days: float = 14.0,
    breakeven_r: float | None = None,
    conditional_time_stop: bool = False,
) -> list[dict[str, Any]]:
    """True 1-slot portfolio simulation: pick ONLY Rank #1 by causal conviction_score."""
    busy_until = ""
    trades: list[dict[str, Any]] = []
    for d in sorted(signals_by_date.keys()):
        if busy_until and d <= busy_until:
            continue
        day_cands = sorted(
            signals_by_date[d],
            key=lambda x: (-float(x[0]["conviction_score"]), str(x[0]["symbol"])),
        )
        top_cand, sig_idx = day_cands[0]
        rec, _ = simulate_swing_trade(
            candidate=top_cand,
            signal_idx=sig_idx,
            candles=universe[str(top_cand["symbol"])],
            cost=cost,
            time_stop_days=time_stop_days,
            breakeven_r=breakeven_r,
            conditional_time_stop=conditional_time_stop,
        )
        if rec is not None:
            rec["concurrent_candidates"] = len(day_cands)
            trades.append(rec)
            busy_until = rec["exit_date"]
    return trades


def run_single_slot_unified(
    *,
    us_signals: dict[str, list[tuple[dict[str, Any], int]]],
    crypto_signals: dict[str, list[tuple[dict[str, Any], int]]],
    us_universe: dict[str, list[dict[str, Any]]],
    crypto_universe: dict[str, list[dict[str, Any]]],
    us_cost: CostConfig,
    crypto_cost: CostConfig,
    time_stop_days: float = 14.0,
    breakeven_r: float | None = None,
    conditional_time_stop: bool = False,
) -> list[dict[str, Any]]:
    """1 unified global slot across US + Crypto: pick global Rank #1 by conviction_score."""
    all_dates = sorted(set(us_signals.keys()) | set(crypto_signals.keys()))
    busy_until = ""
    trades: list[dict[str, Any]] = []
    for d in all_dates:
        if busy_until and d <= busy_until:
            continue
        combined: list[tuple[dict[str, Any], int]] = []
        if d in us_signals:
            combined.extend(us_signals[d])
        if d in crypto_signals:
            combined.extend(crypto_signals[d])
        if not combined:
            continue
        combined.sort(key=lambda x: (-float(x[0]["conviction_score"]), str(x[0]["symbol"])))
        top_cand, sig_idx = combined[0]
        mkt = str(top_cand["market"])
        uni = us_universe if mkt == "US" else crypto_universe
        cost = us_cost if mkt == "US" else crypto_cost
        rec, _ = simulate_swing_trade(
            candidate=top_cand,
            signal_idx=sig_idx,
            candles=uni[str(top_cand["symbol"])],
            cost=cost,
            time_stop_days=time_stop_days,
            breakeven_r=breakeven_r,
            conditional_time_stop=conditional_time_stop,
        )
        if rec is not None:
            rec["concurrent_candidates"] = len(combined)
            trades.append(rec)
            busy_until = rec["exit_date"]
    return trades


def compute_portfolio_metrics(
    trades: list[dict[str, Any]],
    *,
    starting_capital: float = 184.0,
    window_days: float = 365.0,
) -> dict[str, Any]:
    """Compute complete Gross vs Net metrics, drawdown %, fee drag, and exit mix."""
    n = len(trades)
    if n == 0:
        return {
            "trades": 0,
            "low_n_flag": True,
            "gross_exp_r": 0.0,
            "net_exp_r": 0.0,
            "net_exp_pct": 0.0,
            "gross_pf": 0.0,
            "net_pf": 0.0,
            "total_gross_pnl_usd": 0.0,
            "total_net_pnl_usd": 0.0,
            "total_costs_usd": 0.0,
            "fee_drag_pct_of_gross_profit": None,
            "win_rate_pct": 0.0,
            "max_dd_pct": 0.0,
            "avg_hold_days": 0.0,
            "time_in_market_pct": 0.0,
            "exit_mix": {"TP_HIT": 0, "SL_HIT": 0, "BE_SCRATCH": 0, "TIME_STOP": 0},
        }

    gross_rs = [float(t["gross_r"]) for t in trades]
    net_rs = [float(t["net_r"]) for t in trades]
    net_pcts = [float(t["net_pct"]) for t in trades]
    gross_pnls = [float(t["gross_pnl_usd"]) for t in trades]
    net_pnls = [float(t["net_pnl_usd"]) for t in trades]
    costs = [float(t["total_cost_usd"]) for t in trades]

    wins = sum(1 for p in net_pnls if p > 0.0)
    win_rate = (wins / n) * 100.0

    g_pos = sum(p for p in gross_pnls if p > 0.0)
    g_neg = abs(sum(p for p in gross_pnls if p < 0.0))
    gross_pf = (g_pos / g_neg) if g_neg > 0.0 else (g_pos if g_pos > 0.0 else 0.0)

    n_pos = sum(p for p in net_pnls if p > 0.0)
    n_neg = abs(sum(p for p in net_pnls if p < 0.0))
    net_pf = (n_pos / n_neg) if n_neg > 0.0 else (n_pos if n_pos > 0.0 else 0.0)

    total_gross = sum(gross_pnls)
    total_net = sum(net_pnls)
    total_costs = sum(costs)
    fee_drag_pct = round((total_costs / total_gross) * 100.0, 2) if total_gross > 0.0 else None

    # Realized equity curve drawdown % ordered by exit_ts
    ordered = sorted(trades, key=lambda t: (str(t["exit_ts"]), str(t["symbol"])))
    equity = starting_capital
    peak = starting_capital
    max_dd_pct = 0.0
    for t in ordered:
        equity += float(t["net_pnl_usd"])
        if equity > peak:
            peak = equity
        if peak > 0.0:
            dd_pct = ((peak - equity) / peak) * 100.0
            if dd_pct > max_dd_pct:
                max_dd_pct = dd_pct

    total_hold_days = sum(float(t["hold_days"]) for t in trades)
    avg_hold = total_hold_days / n
    time_in_mkt = min(100.0, (total_hold_days / window_days) * 100.0) if window_days > 0.0 else 0.0

    counts = Counter(str(t["exit_reason"]) for t in trades)
    exit_mix = {
        "TP_HIT": counts.get("TP_HIT", 0),
        "SL_HIT": counts.get("SL_HIT", 0),
        "BE_SCRATCH": counts.get("BE_SCRATCH", 0),
        "TIME_STOP": counts.get("TIME_STOP", 0),
    }

    return {
        "trades": n,
        "low_n_flag": n < 15,
        "gross_exp_r": round(sum(gross_rs) / n, 4),
        "net_exp_r": round(sum(net_rs) / n, 4),
        "net_exp_pct": round(sum(net_pcts) / n, 3),
        "gross_pf": round(gross_pf, 3),
        "net_pf": round(net_pf, 3),
        "total_gross_pnl_usd": round(total_gross, 2),
        "total_net_pnl_usd": round(total_net, 2),
        "total_costs_usd": round(total_costs, 2),
        "fee_drag_pct_of_gross_profit": fee_drag_pct,
        "win_rate_pct": round(win_rate, 2),
        "max_dd_pct": round(max_dd_pct, 2),
        "avg_hold_days": round(avg_hold, 2),
        "time_in_market_pct": round(time_in_mkt, 1),
        "exit_mix": exit_mix,
    }


def _average_ranks(values: list[float]) -> list[float]:
    n = len(values)
    indexed = sorted(enumerate(values), key=lambda x: x[1])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg_r = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[indexed[k][0]] = avg_r
        i = j + 1
    return ranks


def spearman_rank_corr(xs: list[float], ys: list[float]) -> float:
    """Pure-Python Spearman rank correlation (zero external ML dependencies)."""
    n = len(xs)
    if n < 3 or len(ys) != n:
        return 0.0
    rx = _average_ranks(xs)
    ry = _average_ranks(ys)
    mx = sum(rx) / n
    my = sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    dx = math.sqrt(sum((a - mx) ** 2 for a in rx))
    dy = math.sqrt(sum((b - my) ** 2 for b in ry))
    if dx <= 1e-12 or dy <= 1e-12:
        return 0.0
    return round(num / (dx * dy), 4)


def compute_monotonicity(trades: list[dict[str, Any]]) -> dict[str, Any]:
    """Audit OOS tertile monotonicity and Spearman rho for composite score and all 5 sub-factors."""
    n = len(trades)
    if n < 6:
        return {"trades": n, "insufficient_n": True}

    def _audit_key(label: str, extractor: Any) -> dict[str, Any]:
        pairs = [(float(extractor(t)), float(t["net_r"]), float(t["net_pct"])) for t in trades]
        pairs.sort(key=lambda x: x[0])
        t1 = n // 3
        t2 = (2 * n) // 3
        low = pairs[:t1]
        mid = pairs[t1:t2]
        top = pairs[t2:]
        low_r = sum(x[1] for x in low) / len(low) if low else 0.0
        mid_r = sum(x[1] for x in mid) / len(mid) if mid else 0.0
        top_r = sum(x[1] for x in top) / len(top) if top else 0.0
        rho = spearman_rank_corr([x[0] for x in pairs], [x[1] for x in pairs])
        return {
            "factor": label,
            "low_n": len(low),
            "mid_n": len(mid),
            "top_n": len(top),
            "low_net_r": round(low_r, 4),
            "mid_net_r": round(mid_r, 4),
            "top_net_r": round(top_r, 4),
            "top_minus_low_r": round(top_r - low_r, 4),
            "monotonic_strict": bool(top_r > mid_r > low_r),
            "top_beats_low": bool(top_r > low_r),
            "spearman_rho": rho,
        }

    out: dict[str, Any] = {
        "trades": n,
        "insufficient_n": False,
        "composite": _audit_key("conviction_score", lambda t: t["conviction_score"]),
        "sub_factors": {},
    }
    for key in SUB_FACTOR_KEYS:
        out["sub_factors"][key] = _audit_key(key, lambda t, k=key: t["sub_factors"][k])
    return out


def compute_us_breakeven_notional(trades: list[dict[str, Any]], fixed_rt_fee: float = 1.18, slip_bps_per_side: float = 5.0) -> float | None:
    """Analytical US notional ($) where Net Expectancy == 0 given gross edge and slippage."""
    if not trades:
        return None
    slip_rt = (2.0 * slip_bps_per_side) / 10_000.0
    # Gross return % per trade on notional
    gross_rets = [float(t["gross_pnl_usd"]) / float(t["notional_usd"]) for t in trades if float(t["notional_usd"]) > 0.0]
    if not gross_rets:
        return None
    avg_gross_ret = sum(gross_rets) / len(gross_rets)
    net_ret_before_fixed = avg_gross_ret - slip_rt
    if net_ret_before_fixed <= 0.0:
        return None  # Negative edge even at infinite capital
    return round(fixed_rt_fee / net_ret_before_fixed, 2)
