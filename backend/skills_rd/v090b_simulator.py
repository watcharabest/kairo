from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
import math
import random
from typing import Any

from scripts.walk_forward_backtest import find_realistic_entry_fill

from skills_rd.v090_archetypes import Market, lookup_benchmark_ctx
from skills_rd.v090_simulator import spearman_rank_corr
from skills_rd.v090b_archetypes import V2_SUB_FACTOR_KEYS, evaluate_v090b_archetype


@dataclass(frozen=True)
class CostConfigV2:
    label: str
    notional_usd: float
    fixed_rt_fee_usd: float
    slippage_bps_per_side: float
    pct_fee_per_side: float
    free_quota_monthly: bool = False

    @property
    def slip_rate(self) -> float:
        return self.slippage_bps_per_side / 10_000.0


def dime_smart_cost(
    notional_usd: float = 184.0,
    slip_bps_side: float = 5.0,
    *,
    free_quota_monthly: bool = False,
) -> CostConfigV2:
    """Real Dime! USD-to-USD Smart Commission: 0.15% + 7% VAT = 0.1605%/side (0.321% RT)."""
    tag = "FREEQ" if free_quota_monthly else "BASE"
    return CostConfigV2(
        label=f"DIME_{tag}_${int(notional_usd)}",
        notional_usd=notional_usd,
        fixed_rt_fee_usd=0.0,
        slippage_bps_per_side=slip_bps_side,
        pct_fee_per_side=0.001605,
        free_quota_monthly=free_quota_monthly,
    )


def dime_stress_cost(notional_usd: float = 184.0) -> CostConfigV2:
    """US Stress Friction: 0.60% total RT (0.1605% fee + 0.1395% slip per side)."""
    return CostConfigV2(
        label=f"DIME_STRESS_${int(notional_usd)}",
        notional_usd=notional_usd,
        fixed_rt_fee_usd=0.0,
        slippage_bps_per_side=13.95,
        pct_fee_per_side=0.001605,
    )


def dime_legacy_118_cost(notional_usd: float = 184.0) -> CostConfigV2:
    """Wave 1 legacy fixed $1.18 RT + 5 bps/side slip for reconciliation."""
    return CostConfigV2(
        label=f"DIME_LEGACY118_${int(notional_usd)}",
        notional_usd=notional_usd,
        fixed_rt_fee_usd=1.18,
        slippage_bps_per_side=5.0,
        pct_fee_per_side=0.0,
    )


def crypto_spot_cost_v2(notional_usd: float = 184.0, rt_total_pct: float = 0.20) -> CostConfigV2:
    half_bps = (rt_total_pct * 100.0) / 2.0
    return CostConfigV2(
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


def simulate_swing_trade_v2(
    *,
    candidate: dict[str, Any],
    signal_idx: int,
    candles: list[dict[str, Any]],
    cost: CostConfigV2,
    time_stop_days: float = 14.0,
    breakeven_r: float | None = None,
    trail_after_r: float | None = None,
    conditional_time_stop: bool = False,
    free_quota_used_months: set[str] | None = None,
) -> tuple[dict[str, Any] | None, int]:
    """Strictly causal full-notional Spot LONG simulator with reconciled accounting."""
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
        if raw_entry <= sl or raw_entry >= tp or (raw_entry - ref_close) > 1.0 * atr14:
            return None, signal_idx
        walk_start = entry_idx

    if walk_start >= len(candles):
        return None, entry_idx

    slip_rate = cost.slip_rate
    fill_entry = raw_entry * (1.0 + slip_rate)
    if fill_entry <= sl:
        return None, entry_idx

    # Deploy 100% of slot notional ($184 / $350 / $600)
    qty = cost.notional_usd / fill_entry
    initial_risk_dist = fill_entry - sl
    initial_risk_usd = initial_risk_dist * qty
    if initial_risk_usd <= 0.0:
        return None, entry_idx

    entry_ts = str(candles[entry_idx]["timestamp"])
    entry_dt = _parse_ts(entry_ts)

    active_sl = sl
    be_armed = False
    trail_armed = False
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
            exit_reason = "TRAIL_STOP" if trail_armed else ("BE_SCRATCH" if be_armed else "SL_HIT")
            exit_idx = k
            exit_ts = bar_ts
            settled = True
            break
        if hit_sl:
            raw_exit = bar_open if bar_open <= active_sl else active_sl
            exit_reason = "TRAIL_STOP" if trail_armed else ("BE_SCRATCH" if be_armed else "SL_HIT")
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

        # Causal protection armed at close -> active starting bar k + 1
        if trail_after_r is not None and (bar_high - fill_entry) >= trail_after_r * initial_risk_dist:
            trail_candidate = bar_close - 1.5 * atr14
            if trail_candidate > active_sl:
                active_sl = trail_candidate
                trail_armed = True
        elif breakeven_r is not None and not be_armed:
            if (bar_high - fill_entry) >= breakeven_r * initial_risk_dist:
                active_sl = fill_entry * (1.0 + 2.0 * slip_rate)
                be_armed = True

    if not settled:
        return None, exit_idx

    exit_fill = raw_exit * (1.0 - slip_rate)

    # Apply Dime! optional 1 free order leg per calendar month chronologically
    entry_month = entry_ts[:7]
    exit_month = exit_ts[:7]
    entry_fee = cost.fixed_rt_fee_usd / 2.0 + (fill_entry * qty) * cost.pct_fee_per_side
    exit_fee = cost.fixed_rt_fee_usd / 2.0 + (exit_fill * qty) * cost.pct_fee_per_side
    free_legs_used = 0
    if cost.free_quota_monthly and free_quota_used_months is not None:
        if entry_month not in free_quota_used_months:
            entry_fee = 0.0
            free_quota_used_months.add(entry_month)
            free_legs_used += 1
        if exit_month not in free_quota_used_months:
            exit_fee = 0.0
            free_quota_used_months.add(exit_month)
            free_legs_used += 1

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
        "entry_year": entry_ts[:4],
        "notional_deployed_usd": round(fill_entry * qty, 4),
        "initial_risk_usd": round(initial_risk_usd, 4),
        "stop_dist_pct": round((initial_risk_dist / fill_entry) * 100.0, 4),
        "gross_pnl_usd": round(gross_pnl_usd, 4),
        "net_pnl_usd": round(net_pnl_usd, 4),
        "total_cost_usd": round(total_cost_usd, 4),
        "gross_r": round(gross_r, 4),
        "net_r": round(net_r, 4),
        "net_pct": round(net_pct, 4),
        "hold_days": round(hold_days, 2),
        "exit_reason": exit_reason,
        "free_legs_used": free_legs_used,
        "conviction_score": float(candidate["conviction_score"]),
        "sub_factors": dict(candidate["sub_factors"]),
    }
    return rec, exit_idx


def precompute_signals_v2(
    *,
    archetype: str,
    market: Market,
    universe: dict[str, list[dict[str, Any]]],
    bench_contexts: list[dict[str, Any]],
    start_date: str,
    end_date: str,
    tp_r_mult_override: float | None = None,
) -> tuple[dict[str, list[tuple[dict[str, Any], int]]], int]:
    """Scan universe causally and return (date -> candidates, filtered_below_667_count)."""
    by_date: dict[str, list[tuple[dict[str, Any], int]]] = {}
    filter_counter: dict[str, int] = {"filtered_below_667": 0}
    for sym, candles in sorted(universe.items()):
        if len(candles) < 70:
            continue
        ptr = 0
        for t in range(65, len(candles) - 2):
            d = str(candles[t]["timestamp"])[:10]
            ptr, b_ctx = lookup_benchmark_ctx(d, bench_contexts, ptr)
            if d < start_date or d > end_date:
                continue
            cand = evaluate_v090b_archetype(
                archetype=archetype,
                symbol=sym,
                market=market,
                candles=candles[max(0, t - 199) : t + 1],
                bench_ctx=b_ctx,
                tp_r_mult_override=tp_r_mult_override,
                price_filter_counter=filter_counter,
            )
            if cand is not None:
                by_date.setdefault(d, []).append((cand, t))
    return by_date, filter_counter["filtered_below_667"]


def run_all_signals_v2(
    *,
    signals_by_date: dict[str, list[tuple[dict[str, Any], int]]],
    universe: dict[str, list[dict[str, Any]]],
    cost: CostConfigV2,
    time_stop_days: float = 14.0,
    breakeven_r: float | None = None,
    trail_after_r: float | None = None,
    conditional_time_stop: bool = False,
) -> list[dict[str, Any]]:
    busy_until: dict[str, str] = {}
    trades: list[dict[str, Any]] = []
    for d in sorted(signals_by_date.keys()):
        for cand, sig_idx in signals_by_date[d]:
            sym = str(cand["symbol"])
            if sym in busy_until and d <= busy_until[sym]:
                continue
            rec, _ = simulate_swing_trade_v2(
                candidate=cand,
                signal_idx=sig_idx,
                candles=universe[sym],
                cost=cost,
                time_stop_days=time_stop_days,
                breakeven_r=breakeven_r,
                trail_after_r=trail_after_r,
                conditional_time_stop=conditional_time_stop,
            )
            if rec is not None:
                trades.append(rec)
                busy_until[sym] = rec["exit_date"]
    return trades


def run_single_slot_v2(
    *,
    signals_by_date: dict[str, list[tuple[dict[str, Any], int]]],
    universe: dict[str, list[dict[str, Any]]],
    cost: CostConfigV2,
    time_stop_days: float = 14.0,
    breakeven_r: float | None = None,
    trail_after_r: float | None = None,
    conditional_time_stop: bool = False,
) -> list[dict[str, Any]]:
    busy_until = ""
    free_months: set[str] = set()
    trades: list[dict[str, Any]] = []
    for d in sorted(signals_by_date.keys()):
        if busy_until and d <= busy_until:
            continue
        day_cands = sorted(
            signals_by_date[d],
            key=lambda x: (-float(x[0]["conviction_score"]), str(x[0]["symbol"])),
        )
        top_cand, sig_idx = day_cands[0]
        rec, _ = simulate_swing_trade_v2(
            candidate=top_cand,
            signal_idx=sig_idx,
            candles=universe[str(top_cand["symbol"])],
            cost=cost,
            time_stop_days=time_stop_days,
            breakeven_r=breakeven_r,
            trail_after_r=trail_after_r,
            conditional_time_stop=conditional_time_stop,
            free_quota_used_months=free_months,
        )
        if rec is not None:
            rec["concurrent_candidates"] = len(day_cands)
            trades.append(rec)
            busy_until = rec["exit_date"]
    return trades


def run_random_single_slot_baseline(
    *,
    signals_by_date: dict[str, list[tuple[dict[str, Any], int]]],
    universe: dict[str, list[dict[str, Any]]],
    cost: CostConfigV2,
    time_stop_days: float = 14.0,
    breakeven_r: float | None = None,
    conditional_time_stop: bool = False,
    n_trials: int = 50,
    seed: int = 42,
) -> dict[str, float]:
    """Run deterministic random-pick 1-slot trials to verify Rank #1 adds real lift."""
    rng = random.Random(seed)
    exp_rs: list[float] = []
    pnls: list[float] = []
    pfs: list[float] = []
    dates = sorted(signals_by_date.keys())
    for _ in range(n_trials):
        busy_until = ""
        trial_trades: list[dict[str, Any]] = []
        for d in dates:
            if busy_until and d <= busy_until:
                continue
            day_cands = signals_by_date[d]
            cand, sig_idx = rng.choice(day_cands)
            rec, _ = simulate_swing_trade_v2(
                candidate=cand,
                signal_idx=sig_idx,
                candles=universe[str(cand["symbol"])],
                cost=cost,
                time_stop_days=time_stop_days,
                breakeven_r=breakeven_r,
                conditional_time_stop=conditional_time_stop,
            )
            if rec is not None:
                trial_trades.append(rec)
                busy_until = rec["exit_date"]
        if trial_trades:
            exp_rs.append(sum(t["net_r"] for t in trial_trades) / len(trial_trades))
            pnls.append(sum(t["net_pnl_usd"] for t in trial_trades))
            pos = sum(t["net_pnl_usd"] for t in trial_trades if t["net_pnl_usd"] > 0.0)
            neg = abs(sum(t["net_pnl_usd"] for t in trial_trades if t["net_pnl_usd"] < 0.0))
            pfs.append(pos / neg if neg > 0.0 else (pos if pos > 0.0 else 0.0))
    if not exp_rs:
        return {"mean_net_exp_r": 0.0, "mean_net_pnl_usd": 0.0, "mean_net_pf": 0.0}
    return {
        "mean_net_exp_r": round(sum(exp_rs) / len(exp_rs), 4),
        "mean_net_pnl_usd": round(sum(pnls) / len(pnls), 2),
        "mean_net_pf": round(sum(pfs) / len(pfs), 3),
    }


def simulate_crypto_4h_refined_1slot(
    *,
    signals_1d_by_date: dict[str, list[tuple[dict[str, Any], int]]],
    crypto_1d: dict[str, list[dict[str, Any]]],
    crypto_4h: dict[str, list[dict[str, Any]]],
    cost: CostConfigV2,
    time_stop_days: float = 14.0,
) -> list[dict[str, Any]]:
    """Compare 4H bullish-confirmation entry inside next 24h after 1D close signal."""
    # Pre-index 4H timestamps by date for fast causal lookup
    idx_4h_by_sym_date: dict[str, dict[str, list[int]]] = {}
    for sym, bars in crypto_4h.items():
        m: dict[str, list[int]] = {}
        for i, b in enumerate(bars):
            m.setdefault(str(b["timestamp"])[:10], []).append(i)
        idx_4h_by_sym_date[sym] = m

    busy_until = ""
    trades: list[dict[str, Any]] = []
    slip_rate = cost.slip_rate

    for d in sorted(signals_1d_by_date.keys()):
        if busy_until and d <= busy_until:
            continue
        day_cands = sorted(
            signals_1d_by_date[d],
            key=lambda x: (-float(x[0]["conviction_score"]), str(x[0]["symbol"])),
        )
        cand, _ = day_cands[0]
        sym = str(cand["symbol"])
        bars_4h = crypto_4h.get(sym) or []
        if not bars_4h:
            continue

        # Look strictly at first 6 4H bars on dates > signal date d
        cand_indices: list[int] = []
        for idx, b in enumerate(bars_4h):
            bd = str(b["timestamp"])[:10]
            if bd > d:
                cand_indices.append(idx)
                if len(cand_indices) >= 6:
                    break
        if not cand_indices:
            continue

        sl = float(cand["sl"])
        tp = float(cand["tp"])
        entry_4h_idx: int | None = None
        for i4 in cand_indices:
            b = bars_4h[i4]
            if float(b["close"]) > float(b["open"]) and sl < float(b["close"]) < tp:
                if i4 + 1 < len(bars_4h):
                    next_open = float(bars_4h[i4 + 1]["open"])
                    if sl < next_open < tp:
                        entry_4h_idx = i4 + 1
                break
        if entry_4h_idx is None:
            continue

        raw_entry = float(bars_4h[entry_4h_idx]["open"])
        fill_entry = raw_entry * (1.0 + slip_rate)
        if fill_entry <= sl:
            continue
        qty = cost.notional_usd / fill_entry
        initial_risk_usd = (fill_entry - sl) * qty
        entry_ts = str(bars_4h[entry_4h_idx]["timestamp"])
        entry_dt = _parse_ts(entry_ts)

        settled = False
        raw_exit = 0.0
        exit_ts = ""
        exit_reason = ""
        for k in range(entry_4h_idx, len(bars_4h)):
            b = bars_4h[k]
            bh, bl, bo, bc = float(b["high"]), float(b["low"]), float(b["open"]), float(b["close"])
            bts = str(b["timestamp"])
            bdt = _parse_ts(bts)
            if bl <= sl:
                raw_exit = bo if bo <= sl else sl
                exit_reason = "SL_HIT"
                exit_ts = bts
                settled = True
                break
            if bh >= tp:
                raw_exit = tp
                exit_reason = "TP_HIT"
                exit_ts = bts
                settled = True
                break
            if (bdt - entry_dt).total_seconds() / 86400.0 >= time_stop_days:
                raw_exit = bc
                exit_reason = "TIME_STOP"
                exit_ts = bts
                settled = True
                break
        if not settled:
            continue

        exit_fill = raw_exit * (1.0 - slip_rate)
        fees = (fill_entry * qty + exit_fill * qty) * cost.pct_fee_per_side
        gross_pnl = (raw_exit - raw_entry) * qty
        net_pnl = (exit_fill - fill_entry) * qty - fees
        trades.append(
            {
                "archetype": cand["archetype"],
                "symbol": sym,
                "market": "CRYPTO",
                "signal_ts": cand["signal_ts"],
                "entry_ts": entry_ts,
                "exit_ts": exit_ts,
                "entry_date": entry_ts[:10],
                "exit_date": exit_ts[:10],
                "entry_year": entry_ts[:4],
                "notional_deployed_usd": round(fill_entry * qty, 4),
                "initial_risk_usd": round(initial_risk_usd, 4),
                "stop_dist_pct": round(((fill_entry - sl) / fill_entry) * 100.0, 4),
                "gross_pnl_usd": round(gross_pnl, 4),
                "net_pnl_usd": round(net_pnl, 4),
                "total_cost_usd": round(gross_pnl - net_pnl, 4),
                "gross_r": round(gross_pnl / initial_risk_usd, 4),
                "net_r": round(net_pnl / initial_risk_usd, 4),
                "net_pct": round((net_pnl / cost.notional_usd) * 100.0, 4),
                "hold_days": round((_parse_ts(exit_ts) - entry_dt).total_seconds() / 86400.0, 2),
                "exit_reason": exit_reason,
                "conviction_score": float(cand["conviction_score"]),
                "sub_factors": dict(cand["sub_factors"]),
            }
        )
        busy_until = exit_ts[:10]
    return trades


def compute_metrics_v2(
    trades: list[dict[str, Any]],
    *,
    starting_capital: float = 184.0,
    window_days: float = 365.0,
) -> dict[str, Any]:
    n = len(trades)
    if n == 0:
        return {
            "trades": 0,
            "low_n": True,
            "gross_exp_r": 0.0,
            "net_exp_r": 0.0,
            "net_exp_pct": 0.0,
            "gross_pf": 0.0,
            "net_pf": 0.0,
            "total_gross_pnl_usd": 0.0,
            "total_net_pnl_usd": 0.0,
            "total_costs_usd": 0.0,
            "fee_drag_pct_gross": None,
            "win_rate_pct": 0.0,
            "max_dd_pct": 0.0,
            "avg_hold_days": 0.0,
            "time_in_market_pct": 0.0,
            "free_legs_used": 0,
            "exit_mix": {"TP_HIT": 0, "SL_HIT": 0, "BE_SCRATCH": 0, "TRAIL_STOP": 0, "TIME_STOP": 0},
        }

    gross_pnls = [float(t["gross_pnl_usd"]) for t in trades]
    net_pnls = [float(t["net_pnl_usd"]) for t in trades]
    gross_rs = [float(t["gross_r"]) for t in trades]
    net_rs = [float(t["net_r"]) for t in trades]
    net_pcts = [float(t["net_pct"]) for t in trades]
    costs = [float(t["total_cost_usd"]) for t in trades]

    wins = sum(1 for p in net_pnls if p > 0.0)
    g_pos = sum(p for p in gross_pnls if p > 0.0)
    g_neg = abs(sum(p for p in gross_pnls if p < 0.0))
    n_pos = sum(p for p in net_pnls if p > 0.0)
    n_neg = abs(sum(p for p in net_pnls if p < 0.0))
    total_gross = sum(gross_pnls)
    total_net = sum(net_pnls)
    total_costs = sum(costs)

    ordered = sorted(trades, key=lambda t: (str(t["exit_ts"]), str(t["symbol"])))
    eq = starting_capital
    peak = starting_capital
    max_dd = 0.0
    for t in ordered:
        eq += float(t["net_pnl_usd"])
        if eq > peak:
            peak = eq
        if peak > 0.0:
            max_dd = max(max_dd, ((peak - eq) / peak) * 100.0)

    total_hold = sum(float(t["hold_days"]) for t in trades)
    ex = Counter(str(t["exit_reason"]) for t in trades)
    return {
        "trades": n,
        "low_n": n < 20,
        "gross_exp_r": round(sum(gross_rs) / n, 4),
        "net_exp_r": round(sum(net_rs) / n, 4),
        "net_exp_pct": round(sum(net_pcts) / n, 3),
        "gross_pf": round(g_pos / g_neg, 3) if g_neg > 0.0 else (round(g_pos, 3) if g_pos > 0.0 else 0.0),
        "net_pf": round(n_pos / n_neg, 3) if n_neg > 0.0 else (round(n_pos, 3) if n_pos > 0.0 else 0.0),
        "total_gross_pnl_usd": round(total_gross, 2),
        "total_net_pnl_usd": round(total_net, 2),
        "total_costs_usd": round(total_costs, 2),
        "fee_drag_pct_gross": round((total_costs / total_gross) * 100.0, 2) if total_gross > 0.0 else None,
        "win_rate_pct": round((wins / n) * 100.0, 1),
        "max_dd_pct": round(max_dd, 2),
        "avg_hold_days": round(total_hold / n, 1),
        "time_in_market_pct": round(min(100.0, (total_hold / window_days) * 100.0), 1) if window_days > 0 else 0.0,
        "free_legs_used": sum(int(t.get("free_legs_used") or 0) for t in trades),
        "exit_mix": {
            "TP_HIT": ex.get("TP_HIT", 0),
            "SL_HIT": ex.get("SL_HIT", 0),
            "BE_SCRATCH": ex.get("BE_SCRATCH", 0),
            "TRAIL_STOP": ex.get("TRAIL_STOP", 0),
            "TIME_STOP": ex.get("TIME_STOP", 0),
        },
    }


def compute_monotonicity_v2(trades: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(trades)
    if n < 9:
        return {"trades": n, "insufficient_n": True}

    def _one(label: str, fn: Any) -> dict[str, Any]:
        pairs = sorted(((float(fn(t)), float(t["net_r"])) for t in trades), key=lambda x: x[0])
        t1, t2 = n // 3, (2 * n) // 3
        low, mid, top = pairs[:t1], pairs[t1:t2], pairs[t2:]
        lr = sum(x[1] for x in low) / len(low) if low else 0.0
        mr = sum(x[1] for x in mid) / len(mid) if mid else 0.0
        tr = sum(x[1] for x in top) / len(top) if top else 0.0
        return {
            "factor": label,
            "low_net_r": round(lr, 4),
            "mid_net_r": round(mr, 4),
            "top_net_r": round(tr, 4),
            "top_minus_low_r": round(tr - lr, 4),
            "monotonic_strict": bool(tr > mr > lr),
            "top_beats_low": bool(tr > lr),
            "spearman_rho": spearman_rank_corr([x[0] for x in pairs], [x[1] for x in pairs]),
        }

    sample_sf = trades[0].get("sub_factors") or {}
    sub_keys = [k for k in V2_SUB_FACTOR_KEYS if k in sample_sf]
    if not sub_keys:
        sub_keys = sorted(sample_sf.keys())
    return {
        "trades": n,
        "insufficient_n": False,
        "composite": _one("conviction_score", lambda t: t["conviction_score"]),
        "sub_factors": {k: _one(k, lambda t, key=k: t["sub_factors"][key]) for k in sub_keys if all(key in (t.get("sub_factors") or {}) for t in trades for key in (k,))},
    }


def evaluate_promotion_gate(
    *,
    agg_base: dict[str, Any],
    agg_stress: dict[str, Any],
    yearly_metrics: dict[str, dict[str, Any]],
    all_sig_metrics: dict[str, Any],
    random_baseline: dict[str, float],
    mono: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate Ken's strict 7-gate promotion rubric for Wave 2."""
    pos_years = [yr for yr, m in yearly_metrics.items() if m["trades"] > 0 and m["total_net_pnl_usd"] > 0.0]
    drag = agg_base["fee_drag_pct_gross"]
    comp_top_gt_low = (
        not mono.get("insufficient_n")
        and bool((mono.get("composite") or {}).get("top_beats_low"))
    )

    gates = {
        "positive_exp_r_and_pct": bool(agg_base["net_exp_r"] > 0.0 and agg_base["net_exp_pct"] > 0.0),
        "net_pf_ge_1_30": bool(agg_base["net_pf"] >= 1.30),
        "pos_pnl_ge_2_years": len(pos_years) >= 2,
        "oos_trades_ge_20": agg_base["trades"] >= 20,
        "fee_drag_le_20pct": bool(drag is not None and drag <= 20.0),
        "stress_net_positive": bool(agg_stress["total_net_pnl_usd"] > 0.0 and agg_stress["net_exp_r"] > 0.0),
        "ranker_lift_and_mono": bool(
            comp_top_gt_low
            and agg_base["net_exp_r"] > all_sig_metrics["net_exp_r"]
            and agg_base["net_exp_r"] > random_baseline["mean_net_exp_r"]
        ),
    }
    passed = sum(1 for v in gates.values() if v)
    if all(gates.values()):
        verdict = "GO"
    elif passed >= 5 and gates["positive_exp_r_and_pct"] and gates["stress_net_positive"]:
        verdict = "CONDITIONAL-GO"
    else:
        verdict = "NO-GO"
    return {
        "verdict": verdict,
        "gates_passed": passed,
        "gates_total": len(gates),
        "positive_years": pos_years,
        "gates": gates,
    }
