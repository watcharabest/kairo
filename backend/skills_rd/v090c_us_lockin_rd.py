from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
from pathlib import Path
import random
import sys
from typing import Any

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.engine.rules.ema_pullback import evaluate_ema_pullback  # noqa: E402
from app.services.market_data import DEFAULT_US_WATCHLIST  # noqa: E402
from scripts.walk_forward_backtest import find_realistic_entry_fill  # noqa: E402
from skills_rd.v090_archetypes import build_benchmark_context, lookup_benchmark_ctx  # noqa: E402
from skills_rd.v090_simulator import spearman_rank_corr  # noqa: E402
from skills_rd.v090b_archetypes import DIME_MIN_SHARE_PRICE_USD, score_conviction_v2  # noqa: E402
from skills_rd.v090b_data import CACHE_V090B_PATH, OUTPUT_DIR, US_FOLDS  # noqa: E402

RESULTS_JSON_PATH = OUTPUT_DIR / "v090_wave1c_us_lockin_results.json"
REPORT_MD_PATH = OUTPUT_DIR / "v090_wave1c_us_lockin_report.md"

ARCHETYPES: tuple[str, ...] = ("V0_BASELINE", "A3_WAVE1_REF", "U1_US_TREND_CONT")
RANKERS: tuple[str, ...] = ("NATIVE", "V2_REGIME_VOL_ONLY", "US_REGIME_TREND")
HORIZONS: tuple[int, ...] = (10, 15, 25)
BE_MODES: tuple[tuple[str, float | None], ...] = (("BE_OFF", None), ("BE_1R", 1.0))
RISK_CAPS: tuple[tuple[str, float | None], ...] = (
    ("CAP_NONE", None),
    ("CAP_RISK_8PCT", 0.08),
    ("CAP_RISK_6PCT", 0.06),
)

SLOT_USD = 184.0
THB_PER_USD = 34.0
TOTAL_MONTHS = 55.6  # 2022-05-01 to 2026-12-18


@dataclass(frozen=True)
class DimeCost:
    label: str
    slip_rate: float
    fee_rate_side: float
    free_quota_monthly: bool


DIME_BASE = DimeCost("DIME_BASE_0.421", 0.0005, 0.001605, False)
DIME_FREEQ = DimeCost("DIME_FREEQ_EFF", 0.0005, 0.001605, True)
DIME_STRESS = DimeCost("DIME_STRESS_0.60", 0.001395, 0.001605, False)


def _ema_series_full(values: list[float], period: int) -> list[float | None]:
    n = len(values)
    out: list[float | None] = [None] * n
    if n < period or period <= 0:
        return out
    k = 2.0 / (period + 1)
    sma = sum(values[:period]) / period
    out[period - 1] = sma
    prev = sma
    for i in range(period, n):
        prev = (values[i] - prev) * k + prev
        out[i] = prev
    return out


def _rsi_series_full(closes: list[float], period: int = 14) -> list[float | None]:
    n = len(closes)
    out: list[float | None] = [None] * n
    if n <= period:
        return out
    gains = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, n)]
    losses = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, n)]
    avg_g = sum(gains[:period]) / period
    avg_l = sum(losses[:period]) / period
    out[period] = 100.0 if (avg_l == 0.0 and avg_g > 0.0) else (50.0 if avg_l == 0.0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l))
    for i in range(period, len(gains)):
        avg_g = (avg_g * (period - 1) + gains[i]) / period
        avg_l = (avg_l * (period - 1) + losses[i]) / period
        if avg_l == 0.0:
            out[i + 1] = 100.0 if avg_g > 0.0 else 50.0
        else:
            out[i + 1] = 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    return out


def _atr_series_full(candles: list[dict[str, Any]], period: int = 14) -> list[float | None]:
    n = len(candles)
    out: list[float | None] = [None] * n
    if n <= period:
        return out
    trs: list[float] = []
    for i in range(1, n):
        h = float(candles[i]["high"])
        l = float(candles[i]["low"])
        pc = float(candles[i - 1]["close"])
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    atr = sum(trs[:period]) / period
    out[period] = atr
    for i in range(period, len(trs)):
        atr = (atr * (period - 1) + trs[i]) / period
        out[i + 1] = atr
    return out


def _vol_sma20_prev(volumes: list[float]) -> list[float | None]:
    n = len(volumes)
    out: list[float | None] = [None] * n
    for i in range(20, n):
        out[i] = sum(volumes[i - 20 : i]) / 20.0
    return out


def precompute_us_signals(
    us_uni: dict[str, list[dict[str, Any]]],
    spy_ctx: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, list[dict[str, Any]]]], dict[str, int]]:
    """O(N) causal daily signal generation for all 3 US archetypes (2022-05-01..2026-12-18)."""
    signals: dict[str, dict[str, list[dict[str, Any]]]] = {a: {} for a in ARCHETYPES}
    filtered_below_667 = {a: 0 for a in ARCHETYPES}

    for sym, candles in sorted(us_uni.items()):
        n = len(candles)
        if n < 70:
            continue
        closes = [float(c["close"]) for c in candles]
        volumes = [float(c.get("volume") or 0.0) for c in candles]
        dates = [str(c["timestamp"])[:10] for c in candles]

        ema20 = _ema_series_full(closes, 20)
        ema50 = _ema_series_full(closes, 50)
        rsi14 = _rsi_series_full(closes, 14)
        atr14 = _atr_series_full(candles, 14)
        vsma20 = _vol_sma20_prev(volumes)

        ptr = 0
        for t in range(65, n - 2):
            d = dates[t]
            ptr, bctx = lookup_benchmark_ctx(d, spy_ctx, ptr)
            if d < "2022-05-01" or d > "2026-12-18":
                continue
            close = closes[t]
            if close < DIME_MIN_SHARE_PRICE_USD:
                for a in ARCHETYPES:
                    filtered_below_667[a] += 1
                continue

            e20 = ema20[t]
            e50 = ema50[t]
            e50_p10 = ema50[t - 10]
            rsi = rsi14[t]
            atr = atr14[t]
            vs = vsma20[t]
            if e20 is None or e50 is None or e50_p10 is None or rsi is None or atr is None or atr <= 0.0:
                continue

            roc10 = (close - closes[t - 10]) / closes[t - 10]
            roc20 = (close - closes[t - 20]) / closes[t - 20]
            roc60 = (close - closes[t - 60]) / closes[t - 60]
            ema50_slope_pct = ((e50 - e50_p10) / e50_p10) * 100.0 if e50_p10 > 0 else 0.0
            vol_ratio = (volumes[t] / vs) if (vs is not None and vs > 0.0) else 1.0

            allow_longs = bool(bctx["allow_longs"])
            b_close = float(bctx["close"])
            b_ema20 = bctx["ema20"]
            b_roc20 = float(bctx["roc20"])
            b_roc60 = float(bctx["roc60"])
            b_spread = float(bctx["spread_30_90"])
            b_gt_ema20 = b_ema20 is not None and b_close > float(b_ema20)

            rs_20 = roc20 - b_roc20
            rs_60 = roc60 - b_roc60
            atr_pct = (atr / close) * 100.0

            _, v2_sub = score_conviction_v2(
                market="US",
                close=close,
                ema20=e20,
                ema50=e50,
                ema50_slope_pct=ema50_slope_pct,
                rsi14=rsi,
                atr14=atr,
                rs_20=rs_20,
                vol_ratio=vol_ratio,
                bench_spread_30_90=b_spread,
                bench_above_ema20=b_gt_ema20,
                bench_roc20=b_roc20,
            )
            rv_norm = round((v2_sub["v2_regime_vol"] / 30.0) * 100.0, 2)
            ts_norm = round((v2_sub["v2_trend_struct"] / 20.0) * 100.0, 2)
            reg_trend_score = round(0.55 * rv_norm + 0.45 * ts_norm, 2)

            # 1. V0_BASELINE
            if allow_longs:
                plan = evaluate_ema_pullback(sym, "US", candles[max(0, t - 199) : t + 1])
                if plan is not None:
                    sl = float(plan["stop_loss"])
                    tp = float(plan["target_price"])
                    signals["V0_BASELINE"].setdefault(d, []).append(
                        {
                            "symbol": sym,
                            "archetype": "V0_BASELINE",
                            "signal_idx": t,
                            "date": d,
                            "ref_close": close,
                            "sl": sl,
                            "tp": tp,
                            "entry_low": float(plan["entry_low"]),
                            "entry_high": float(plan["entry_high"]),
                            "atr14": atr,
                            "atr_pct": atr_pct,
                            "scores": {
                                "NATIVE": float(plan["win_prob"]),
                                "V2_REGIME_VOL_ONLY": rv_norm,
                                "US_REGIME_TREND": reg_trend_score,
                            },
                        }
                    )

            # 2. A3_WAVE1_REF (fast SPY cash gate)
            if (
                allow_longs
                and b_gt_ema20
                and close > e20 > e50
                and roc60 > 0.0
                and roc20 > 0.0
                and roc10 > 0.0
                and rs_20 > 0.0
                and rs_60 > 0.0
                and 50.0 <= rsi <= 72.0
                and ((close - e20) / atr) <= 2.2
            ):
                # Recompute Wave 1 native score cleanly
                rs_blend = 0.6 * rs_20 + 0.4 * rs_60
                w1_rs = max(0.0, min(25.0, 10.0 + rs_blend * 100.0))
                w1_tr = max(0.0, min(12.0, ((e20 - e50) / e50) * 150.0)) + max(0.0, min(8.0, ema50_slope_pct * 2.0))
                w1_ve = 2.0 if atr_pct < 1.2 else (2.0 + (atr_pct - 1.2) * 10.0 if atr_pct < 2.2 else (12.0 + (atr_pct - 2.2) / 3.3 * 8.0 if atr_pct <= 5.5 else max(8.0, 20.0 - (atr_pct - 5.5) * 2.5)))
                w1_tm = max(0.0, min(10.0, 10.0 - abs(((close - e20) / atr) - 0.4) * 4.0)) + max(0.0, min(10.0, 10.0 - abs(rsi - 56.0) * 0.45))
                w1_vr = max(0.0, min(8.0, (vol_ratio - 0.7) * 8.0)) + max(0.0, min(7.0, b_spread * 140.0))
                w1_native = round(w1_rs + w1_tr + w1_ve + w1_tm + w1_vr, 2)
                sl = close - 2.2 * atr
                tp = close + 4.4 * atr
                if sl > 0.0:
                    signals["A3_WAVE1_REF"].setdefault(d, []).append(
                        {
                            "symbol": sym,
                            "archetype": "A3_WAVE1_REF",
                            "signal_idx": t,
                            "date": d,
                            "ref_close": close,
                            "sl": sl,
                            "tp": tp,
                            "atr14": atr,
                            "atr_pct": atr_pct,
                            "scores": {
                                "NATIVE": w1_native,
                                "V2_REGIME_VOL_ONLY": rv_norm,
                                "US_REGIME_TREND": reg_trend_score,
                            },
                        }
                    )

            # 3. U1_US_TREND_CONT (ATR% >= 1.5%, non-parabolic, 2.5R asymmetric TP)
            if (
                allow_longs
                and b_gt_ema20
                and close > e20 > e50
                and e50 > e50_p10
                and roc60 > 0.0
                and roc20 > 0.0
                and rs_60 > 0.0
                and 50.0 <= rsi <= 70.0
                and ((close - e20) / atr) <= 1.8
                and atr_pct >= 1.5
            ):
                sl = close - 2.0 * atr
                tp = close + 5.0 * atr
                if sl > 0.0:
                    signals["U1_US_TREND_CONT"].setdefault(d, []).append(
                        {
                            "symbol": sym,
                            "archetype": "U1_US_TREND_CONT",
                            "signal_idx": t,
                            "date": d,
                            "ref_close": close,
                            "sl": sl,
                            "tp": tp,
                            "atr14": atr,
                            "atr_pct": atr_pct,
                            "scores": {
                                "NATIVE": rv_norm,
                                "V2_REGIME_VOL_ONLY": rv_norm,
                                "US_REGIME_TREND": reg_trend_score,
                            },
                        }
                    )

    return signals, filtered_below_667


def simulate_us_trade(
    *,
    cand: dict[str, Any],
    candles: list[dict[str, Any]],
    cost: DimeCost,
    max_trading_days: int,
    breakeven_r: float | None,
    risk_cap_pct: float | None,
    free_quota_months: set[str] | None,
) -> dict[str, Any] | None:
    sig_idx = int(cand["signal_idx"])
    sl = float(cand["sl"])
    tp = float(cand["tp"])
    atr14 = float(cand["atr14"])
    ref_close = float(cand["ref_close"])

    if cand["archetype"] == "V0_BASELINE":
        fill = find_realistic_entry_fill(
            signal_idx=sig_idx,
            side="LONG",
            entry_low=float(cand["entry_low"]),
            entry_high=float(cand["entry_high"]),
            stop_loss=sl,
            candles=candles,
            max_wait_bars=3,
        )
        if fill is None:
            return None
        entry_idx, raw_entry = fill
        walk_start = entry_idx + 1
    else:
        entry_idx = sig_idx + 1
        if entry_idx >= len(candles) - 1:
            return None
        raw_entry = float(candles[entry_idx]["open"])
        if raw_entry <= sl or raw_entry >= tp or (raw_entry - ref_close) > 1.0 * atr14:
            return None
        walk_start = entry_idx

    if walk_start >= len(candles):
        return None

    fill_entry = raw_entry * (1.0 + cost.slip_rate)
    if fill_entry <= sl:
        return None

    stop_dist_pct = (fill_entry - sl) / fill_entry
    if risk_cap_pct is not None and stop_dist_pct > 0.0:
        notional = min(SLOT_USD, (SLOT_USD * risk_cap_pct) / stop_dist_pct)
    else:
        notional = SLOT_USD
    qty = notional / fill_entry
    initial_risk_usd = (fill_entry - sl) * qty

    active_sl = sl
    be_armed = False
    settled = False
    exit_idx = len(candles) - 1
    raw_exit = 0.0
    exit_reason = ""

    for k in range(walk_start, len(candles)):
        bar = candles[k]
        bo, bh, bl, bc = float(bar["open"]), float(bar["high"]), float(bar["low"]), float(bar["close"])
        if bl <= active_sl:
            raw_exit = bo if bo <= active_sl else active_sl
            exit_reason = "BE_SCRATCH" if be_armed else "SL_HIT"
            exit_idx = k
            settled = True
            break
        if bh >= tp:
            raw_exit = tp
            exit_reason = "TP_HIT"
            exit_idx = k
            settled = True
            break
        if (k - entry_idx) >= max_trading_days:
            raw_exit = bc
            exit_reason = "TIME_STOP"
            exit_idx = k
            settled = True
            break
        if breakeven_r is not None and not be_armed:
            if (bh - fill_entry) >= breakeven_r * (fill_entry - sl):
                active_sl = fill_entry * (1.0 + 2.0 * cost.slip_rate)
                be_armed = True

    if not settled:
        return None

    exit_fill = raw_exit * (1.0 - cost.slip_rate)
    entry_date = str(candles[entry_idx]["timestamp"])[:10]
    exit_date = str(candles[exit_idx]["timestamp"])[:10]
    entry_fee = (fill_entry * qty) * cost.fee_rate_side
    exit_fee = (exit_fill * qty) * cost.fee_rate_side
    free_legs = 0
    if cost.free_quota_monthly and free_quota_months is not None:
        em = entry_date[:7]
        xm = exit_date[:7]
        if em not in free_quota_months:
            entry_fee = 0.0
            free_quota_months.add(em)
            free_legs += 1
        if xm not in free_quota_months:
            exit_fee = 0.0
            free_quota_months.add(xm)
            free_legs += 1

    gross_pnl = (raw_exit - raw_entry) * qty
    net_pnl = (exit_fill - fill_entry) * qty - entry_fee - exit_fee
    total_cost = gross_pnl - net_pnl
    return {
        "symbol": cand["symbol"],
        "entry_date": entry_date,
        "exit_date": exit_date,
        "entry_year": "2022H2" if entry_date[:4] == "2022" else entry_date[:4],
        "notional_usd": round(notional, 2),
        "gross_pnl": round(gross_pnl, 4),
        "net_pnl": round(net_pnl, 4),
        "cost_usd": round(total_cost, 4),
        "gross_r": round(gross_pnl / initial_risk_usd, 4),
        "net_r": round(net_pnl / initial_risk_usd, 4),
        "net_pct_slot": round((net_pnl / SLOT_USD) * 100.0, 4),
        "bars_held": exit_idx - entry_idx,
        "exit_reason": exit_reason,
        "free_legs": free_legs,
        "scores": cand["scores"],
    }


def run_1slot(
    *,
    sig_map: dict[str, list[dict[str, Any]]],
    us_uni: dict[str, list[dict[str, Any]]],
    ranker: str,
    cost: DimeCost,
    max_trading_days: int,
    breakeven_r: float | None,
    risk_cap_pct: float | None,
) -> list[dict[str, Any]]:
    busy_until = ""
    free_months: set[str] = set()
    trades: list[dict[str, Any]] = []
    for d in sorted(sig_map.keys()):
        if busy_until and d <= busy_until:
            continue
        day_cands = sorted(sig_map[d], key=lambda c: (-float(c["scores"][ranker]), str(c["symbol"])))
        top = day_cands[0]
        rec = simulate_us_trade(
            cand=top,
            candles=us_uni[top["symbol"]],
            cost=cost,
            max_trading_days=max_trading_days,
            breakeven_r=breakeven_r,
            risk_cap_pct=risk_cap_pct,
            free_quota_months=free_months,
        )
        if rec is not None:
            rec["concurrent"] = len(day_cands)
            trades.append(rec)
            busy_until = rec["exit_date"]
    return trades


def run_all_signals_us(
    *,
    sig_map: dict[str, list[dict[str, Any]]],
    us_uni: dict[str, list[dict[str, Any]]],
    cost: DimeCost,
    max_trading_days: int,
    breakeven_r: float | None,
    risk_cap_pct: float | None,
) -> list[dict[str, Any]]:
    busy_by_sym: dict[str, str] = {}
    trades: list[dict[str, Any]] = []
    for d in sorted(sig_map.keys()):
        for cand in sig_map[d]:
            sym = cand["symbol"]
            if sym in busy_by_sym and d <= busy_by_sym[sym]:
                continue
            rec = simulate_us_trade(
                cand=cand,
                candles=us_uni[sym],
                cost=cost,
                max_trading_days=max_trading_days,
                breakeven_r=breakeven_r,
                risk_cap_pct=risk_cap_pct,
                free_quota_months=None,
            )
            if rec is not None:
                trades.append(rec)
                busy_by_sym[sym] = rec["exit_date"]
    return trades


def run_random_1slot_us(
    *,
    sig_map: dict[str, list[dict[str, Any]]],
    us_uni: dict[str, list[dict[str, Any]]],
    cost: DimeCost,
    max_trading_days: int,
    breakeven_r: float | None,
    risk_cap_pct: float | None,
    n_trials: int = 50,
    seed: int = 42,
) -> float:
    rng = random.Random(seed)
    dates = sorted(sig_map.keys())
    means: list[float] = []
    for _ in range(n_trials):
        busy_until = ""
        free_months: set[str] = set()
        rs: list[float] = []
        for d in dates:
            if busy_until and d <= busy_until:
                continue
            cand = rng.choice(sig_map[d])
            rec = simulate_us_trade(
                cand=cand,
                candles=us_uni[cand["symbol"]],
                cost=cost,
                max_trading_days=max_trading_days,
                breakeven_r=breakeven_r,
                risk_cap_pct=risk_cap_pct,
                free_quota_months=free_months,
            )
            if rec is not None:
                rs.append(rec["net_r"])
                busy_until = rec["exit_date"]
        if rs:
            means.append(sum(rs) / len(rs))
    return round(sum(means) / len(means), 4) if means else 0.0


def compute_metrics(trades: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(trades)
    if n == 0:
        return {
            "trades": 0, "trades_per_mo": 0.0, "win_rate_pct": 0.0,
            "net_pf": 0.0, "net_exp_r": 0.0, "net_exp_pct": 0.0,
            "total_gross_pnl": 0.0, "total_net_pnl": 0.0, "total_cost": 0.0,
            "fee_drag_pct": None, "avg_win_usd": 0.0, "avg_loss_usd": 0.0,
            "avg_tp_win_usd": 0.0, "max_dd_pct": 0.0, "avg_bars_held": 0.0,
            "free_legs": 0, "yearly_pnl": {f[0]: 0.0 for f in US_FOLDS},
            "yearly_n": {f[0]: 0 for f in US_FOLDS},
            "exit_mix": {"TP_HIT": 0, "SL_HIT": 0, "BE_SCRATCH": 0, "TIME_STOP": 0},
        }

    net_pnls = [float(t["net_pnl"]) for t in trades]
    gross_pnls = [float(t["gross_pnl"]) for t in trades]
    costs = [float(t["cost_usd"]) for t in trades]
    wins = [p for p in net_pnls if p > 0.0]
    losses = [p for p in net_pnls if p < 0.0]
    tp_wins = [float(t["net_pnl"]) for t in trades if t["exit_reason"] == "TP_HIT"]

    pos_sum = sum(wins)
    neg_sum = abs(sum(losses))
    tot_gross = sum(gross_pnls)
    tot_net = sum(net_pnls)
    tot_cost = sum(costs)

    eq = SLOT_USD
    peak = SLOT_USD
    max_dd = 0.0
    for t in sorted(trades, key=lambda x: (x["exit_date"], x["symbol"])):
        eq += float(t["net_pnl"])
        if eq > peak:
            peak = eq
        if peak > 0.0:
            max_dd = max(max_dd, ((peak - eq) / peak) * 100.0)

    yp: dict[str, float] = {f[0]: 0.0 for f in US_FOLDS}
    yn: dict[str, int] = {f[0]: 0 for f in US_FOLDS}
    for t in trades:
        yk = t["entry_year"]
        if yk in yp:
            yp[yk] = round(yp[yk] + float(t["net_pnl"]), 2)
            yn[yk] += 1

    ex = Counter(t["exit_reason"] for t in trades)
    return {
        "trades": n,
        "trades_per_mo": round(n / TOTAL_MONTHS, 2),
        "win_rate_pct": round((len(wins) / n) * 100.0, 1),
        "net_pf": round(pos_sum / neg_sum, 3) if neg_sum > 0.0 else (round(pos_sum, 3) if pos_sum > 0 else 0.0),
        "net_exp_r": round(sum(float(t["net_r"]) for t in trades) / n, 4),
        "net_exp_pct": round(sum(float(t["net_pct_slot"]) for t in trades) / n, 3),
        "total_gross_pnl": round(tot_gross, 2),
        "total_net_pnl": round(tot_net, 2),
        "total_cost": round(tot_cost, 2),
        "fee_drag_pct": round((tot_cost / tot_gross) * 100.0, 1) if tot_gross > 0.0 else None,
        "avg_win_usd": round(sum(wins) / len(wins), 2) if wins else 0.0,
        "avg_loss_usd": round(sum(losses) / len(losses), 2) if losses else 0.0,
        "avg_tp_win_usd": round(sum(tp_wins) / len(tp_wins), 2) if tp_wins else 0.0,
        "max_dd_pct": round(max_dd, 1),
        "avg_bars_held": round(sum(t["bars_held"] for t in trades) / n, 1),
        "free_legs": sum(int(t.get("free_legs") or 0) for t in trades),
        "yearly_pnl": yp,
        "yearly_n": yn,
        "exit_mix": {
            "TP_HIT": ex.get("TP_HIT", 0),
            "SL_HIT": ex.get("SL_HIT", 0),
            "BE_SCRATCH": ex.get("BE_SCRATCH", 0),
            "TIME_STOP": ex.get("TIME_STOP", 0),
        },
    }


def compute_mono(trades: list[dict[str, Any]], ranker: str) -> dict[str, Any]:
    n = len(trades)
    if n < 9:
        return {"insufficient_n": True, "trades": n}
    pairs = sorted(((float(t["scores"][ranker]), float(t["net_r"])) for t in trades), key=lambda x: x[0])
    t1, t2 = n // 3, (2 * n) // 3
    lr = sum(x[1] for x in pairs[:t1]) / t1
    mr = sum(x[1] for x in pairs[t1:t2]) / (t2 - t1)
    tr = sum(x[1] for x in pairs[t2:]) / (n - t2)
    return {
        "trades": n,
        "low_r": round(lr, 4),
        "mid_r": round(mr, 4),
        "top_r": round(tr, 4),
        "top_minus_low": round(tr - lr, 4),
        "strict": bool(tr > mr > lr),
        "rho": spearman_rank_corr([x[0] for x in pairs], [x[1] for x in pairs]),
    }


def eval_us_gate(
    *,
    freeq_m: dict[str, Any],
    stress_m: dict[str, Any],
    all_sig_r: float,
    rand_r: float,
) -> dict[str, Any]:
    yp = freeq_m["yearly_pnl"]
    pos_all = sum(1 for v in yp.values() if v > 0.0)
    pos_post22 = sum(1 for k in ("2023", "2024", "2025", "2026") if yp[k] > 0.0)
    yearly_ok = (pos_all >= 4) or (pos_post22 >= 3 and yp["2022H2"] >= -18.40)
    drag = freeq_m["fee_drag_pct"]
    gates = {
        "pf_freeq_ge_1_30": bool(freeq_m["net_pf"] >= 1.30),
        "stress_060_positive": bool(stress_m["total_net_pnl"] > 0.0 and stress_m["net_exp_r"] > 0.0),
        "yearly_consistency": bool(yearly_ok),
        "trades_ge_25": bool(freeq_m["trades"] >= 25),
        "max_dd_le_25pct": bool(freeq_m["max_dd_pct"] <= 25.0),
        "fee_drag_freeq_le_25pct": bool(drag is not None and drag <= 25.0),
        "positive_top1_lift": bool(freeq_m["net_exp_r"] > all_sig_r and freeq_m["net_exp_r"] > rand_r),
    }
    passed = sum(1 for v in gates.values() if v)
    if all(gates.values()):
        verdict = "GO"
    elif passed >= 5 and gates["stress_060_positive"] and freeq_m["net_pf"] >= 1.25:
        verdict = "CONDITIONAL-GO"
    else:
        verdict = "NO-GO"
    return {
        "verdict": verdict,
        "gates_passed": passed,
        "gates_total": len(gates),
        "pos_years_all": pos_all,
        "pos_years_post22": pos_post22,
        "gates": gates,
    }


def run_study() -> dict[str, Any]:
    raw = json.loads(CACHE_V090B_PATH.read_text(encoding="utf-8"))
    us_all = raw["us_1d"]
    us_uni = {k: v for k, v in us_all.items() if k in DEFAULT_US_WATCHLIST}
    spy_ctx = build_benchmark_context("US", us_all["SPY"])

    signals, filtered_counts = precompute_us_signals(us_uni, spy_ctx)

    # 1. Watchlist Concentration Audit
    conc_audit: dict[str, Any] = {}
    for arch in ARCHETYPES:
        sm = signals[arch]
        total_days = len(sm)
        multi_days = sum(1 for v in sm.values() if len(v) >= 2)
        avg_c = (sum(len(v) for v in sm.values()) / total_days) if total_days else 0.0
        sample_tr = run_1slot(
            sig_map=sm, us_uni=us_uni, ranker="V2_REGIME_VOL_ONLY",
            cost=DIME_FREEQ, max_trading_days=15, breakeven_r=None, risk_cap_pct=None,
        )
        sym_counts = Counter(t["symbol"] for t in sample_tr)
        top5 = sym_counts.most_common(5)
        top5_share = round((sum(c for _, c in top5) / len(sample_tr)) * 100.0, 1) if sample_tr else 0.0
        conc_audit[arch] = {
            "signal_days": total_days,
            "multi_cand_days_pct": round((multi_days / total_days) * 100.0, 1) if total_days else 0.0,
            "avg_concurrent": round(avg_c, 2),
            "unique_traded_1slot": len(sym_counts),
            "top5_symbols": top5,
            "top5_share_pct": top5_share,
        }

    # 2. Focused Evaluation: Horizon (10/15/25) x BE (OFF/1R) x Ranker (3) x RiskCap (NONE/8%/6%)
    configs: list[dict[str, Any]] = []
    # Precompute All-Signals cache keyed by (arch, horizon, be_label, cap_label)
    all_sig_cache: dict[tuple[str, int, str, str], tuple[list[dict[str, Any]], float]] = {}
    rand_cache: dict[tuple[str, int, str, str], float] = {}

    for arch in ARCHETYPES:
        sm = signals[arch]
        for h in HORIZONS:
            for be_lbl, be_val in BE_MODES:
                for cap_lbl, cap_val in RISK_CAPS:
                    key = (arch, h, be_lbl, cap_lbl)
                    as_tr = run_all_signals_us(
                        sig_map=sm, us_uni=us_uni, cost=DIME_FREEQ,
                        max_trading_days=h, breakeven_r=be_val, risk_cap_pct=cap_val,
                    )
                    as_r = round(sum(t["net_r"] for t in as_tr) / len(as_tr), 4) if as_tr else 0.0
                    all_sig_cache[key] = (as_tr, as_r)
                    # Run random baseline for CAP_NONE only to save compute; reuse for caps where ranker order is identical
                    if cap_lbl == "CAP_NONE":
                        rand_cache[(arch, h, be_lbl)] = run_random_1slot_us(
                            sig_map=sm, us_uni=us_uni, cost=DIME_FREEQ,
                            max_trading_days=h, breakeven_r=be_val, risk_cap_pct=None,
                            n_trials=50, seed=42,
                        )

                    for ranker in RANKERS:
                        tr_base = run_1slot(
                            sig_map=sm, us_uni=us_uni, ranker=ranker, cost=DIME_BASE,
                            max_trading_days=h, breakeven_r=be_val, risk_cap_pct=cap_val,
                        )
                        tr_freeq = run_1slot(
                            sig_map=sm, us_uni=us_uni, ranker=ranker, cost=DIME_FREEQ,
                            max_trading_days=h, breakeven_r=be_val, risk_cap_pct=cap_val,
                        )
                        tr_stress = run_1slot(
                            sig_map=sm, us_uni=us_uni, ranker=ranker, cost=DIME_STRESS,
                            max_trading_days=h, breakeven_r=be_val, risk_cap_pct=cap_val,
                        )
                        m_base = compute_metrics(tr_base)
                        m_freeq = compute_metrics(tr_freeq)
                        m_stress = compute_metrics(tr_stress)
                        rand_r = rand_cache[(arch, h, be_lbl)]
                        gate = eval_us_gate(
                            freeq_m=m_freeq, stress_m=m_stress, all_sig_r=as_r, rand_r=rand_r,
                        )
                        configs.append(
                            {
                                "archetype": arch,
                                "ranker": ranker,
                                "horizon_td": h,
                                "be_mode": be_lbl,
                                "risk_cap": cap_lbl,
                                "base": m_base,
                                "freeq": m_freeq,
                                "stress": m_stress,
                                "all_sig_r": as_r,
                                "rand_r": rand_r,
                                "gate": gate,
                            }
                        )

    # 3. Ranker Monotonicity Summary at 15d BE_OFF CAP_NONE
    mono_table: list[dict[str, Any]] = []
    for arch in ARCHETYPES:
        as_tr, _ = all_sig_cache[(arch, 15, "BE_OFF", "CAP_NONE")]
        for ranker in RANKERS:
            mono_table.append({"archetype": arch, "ranker": ranker, **compute_mono(as_tr, ranker)})

    # Sort best overall by (GO/COND/NO-GO, gates_passed, freeq PF, freeq PnL)
    rank_order = {"GO": 3, "CONDITIONAL-GO": 2, "NO-GO": 1}
    sorted_cfgs = sorted(
        configs,
        key=lambda c: (
            rank_order[c["gate"]["verdict"]],
            c["gate"]["gates_passed"],
            c["freeq"]["net_pf"],
            c["freeq"]["total_net_pnl"],
        ),
        reverse=True,
    )

    # Target-size economics on $184 slot (Dime! 0.421% RT = $0.775)
    target_econ = {
        "slot_usd": SLOT_USD,
        "dime_base_rt_pct": 0.421,
        "dime_base_rt_usd": round(SLOT_USD * 0.00421, 2),
        "min_target_pct_for_8_usd": round(((8.0 / SLOT_USD) + 0.00421) * 100.0, 2),
        "min_target_pct_for_15_usd": round(((15.0 / SLOT_USD) + 0.00421) * 100.0, 2),
        "min_target_pct_for_8_usd_freeq_1leg": round(((8.0 / SLOT_USD) + 0.002605) * 100.0, 2),
        "min_target_pct_for_15_usd_freeq_1leg": round(((15.0 / SLOT_USD) + 0.002605) * 100.0, 2),
    }

    results = {
        "filtered_below_667": filtered_counts,
        "concentration_audit": conc_audit,
        "target_economics": target_econ,
        "monotonicity_15d": mono_table,
        "top_configs": sorted_cfgs[:15],
        "all_configs": configs,
    }
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS_JSON_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")
    REPORT_MD_PATH.write_text(build_report_md(results), encoding="utf-8")
    return results


def _fmt_drag(v: float | None) -> str:
    return "N/A" if v is None else f"{v:.1f}%"


def _fmt_ex(m: dict[str, Any]) -> str:
    e = m["exit_mix"]
    return f"TP:{e['TP_HIT']}/SL:{e['SL_HIT']}/BE:{e['BE_SCRATCH']}/TS:{e['TIME_STOP']}"


def build_report_md(res: dict[str, Any]) -> str:
    top = res["top_configs"]
    best = top[0]
    g = best["gate"]
    fq = best["freeq"]
    bs = best["base"]
    st = best["stress"]
    te = res["target_economics"]

    lines: list[str] = []
    lines.append("# Release v0.9.0 Wave 1c (US-Only Lock-In R&D) — Dime! Spot LONG Conviction Desk")
    lines.append("")
    lines.append("## 1. Executive Verdict")
    lines.append(
        f"- **Best US Configuration:** `{best['archetype']}` | Ranker=`{best['ranker']}` | "
        f"Time-Stop=`{best['horizon_td']}td` | `{best['be_mode']}` | `{best['risk_cap']}` -> "
        f"**{g['verdict']} ({g['gates_passed']}/7 gates)**"
    )
    lines.append(
        f"- **Dime! Free-Quota Effective ($184 slot):** N={fq['trades']} ({fq['trades_per_mo']}/mo), "
        f"PF={fq['net_pf']:.3f}, Net ExpR={fq['net_exp_r']:+.4f}R ({fq['net_exp_pct']:+.2f}%), "
        f"Net PnL=${fq['total_net_pnl']:+.2f}, Fee Drag={_fmt_drag(fq['fee_drag_pct'])} "
        f"(Base Drag={_fmt_drag(bs['fee_drag_pct'])}), MaxDD={fq['max_dd_pct']:.1f}%, "
        f"Stress 0.60%=${st['total_net_pnl']:+.2f}"
    )
    lines.append(
        f"- **Win/Loss & Exits:** WR={fq['win_rate_pct']:.1f}%, Avg Win=${fq['avg_win_usd']:+.2f} "
        f"(Avg TP=${fq['avg_tp_win_usd']:+.2f} / ~{int(fq['avg_tp_win_usd']*THB_PER_USD)} THB), "
        f"Avg Loss=${fq['avg_loss_usd']:+.2f}, Avg Hold={fq['avg_bars_held']:.1f}td, {_fmt_ex(fq)}"
    )
    lines.append("")

    # Gate breakdown for top 5
    lines.append("### Top 5 Configurations — Gate-by-Gate Scorecard (Dime! Free-Quota Effective)")
    lines.append("")
    lines.append("| Archetype | Ranker | Horizon | BE | RiskCap | Verdict | Gates | N | PF(FQ) | PnL$(FQ) | Stress$ | Drag%(FQ) | MaxDD% | Top1-AllR | Top1-RandR | PosYrs |")
    lines.append("| :--- | :--- | ---: | :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |")
    for c in top[:10]:
        cg, cf, cs = c["gate"], c["freeq"], c["stress"]
        lines.append(
            f"| `{c['archetype']}` | `{c['ranker']}` | {c['horizon_td']}td | {c['be_mode']} | {c['risk_cap']} | "
            f"**{cg['verdict']}** | {cg['gates_passed']}/7 | {cf['trades']} | {cf['net_pf']:.2f} | "
            f"${cf['total_net_pnl']:+.2f} | ${cs['total_net_pnl']:+.2f} | {_fmt_drag(cf['fee_drag_pct'])} | "
            f"{cf['max_dd_pct']:.1f}% | {cf['net_exp_r']-c['all_sig_r']:+.3f} | {cf['net_exp_r']-c['rand_r']:+.3f} | "
            f"{cg['pos_years_all']}/5 ({cg['pos_years_post22']}/4) |"
        )
    lines.append("")

    # Section 2: Horizon & BE_OFF vs BE_1R (CAP_NONE, V2_REGIME_VOL_ONLY)
    lines.append("## 2. Horizon (`10td` / `15td` / `25td`) & `BE_OFF` vs `BE_1R` Comparison (Dime! Free-Quota, `CAP_NONE`, `V2_REGIME_VOL_ONLY`)")
    lines.append("")
    lines.append("| Archetype | Horizon | BE | N | WR% | PF(FQ) | NetR(FQ) | PnL$(FQ) | PnL$(Base) | Drag%(FQ/Base) | MaxDD% | Exits |")
    lines.append("| :--- | ---: | :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- | ---: | :--- |")
    lookup = {(c["archetype"], c["ranker"], c["horizon_td"], c["be_mode"], c["risk_cap"]): c for c in res["all_configs"]}
    for arch in ARCHETYPES:
        for h in HORIZONS:
            for be_lbl, _ in BE_MODES:
                c = lookup[(arch, "V2_REGIME_VOL_ONLY", h, be_lbl, "CAP_NONE")]
                cf, cb = c["freeq"], c["base"]
                lines.append(
                    f"| `{arch}` | {h}td | {be_lbl} | {cf['trades']} | {cf['win_rate_pct']:.1f}% | "
                    f"{cf['net_pf']:.2f} | {cf['net_exp_r']:+.3f}R | ${cf['total_net_pnl']:+.2f} | "
                    f"${cb['total_net_pnl']:+.2f} | {_fmt_drag(cf['fee_drag_pct'])}/{_fmt_drag(cb['fee_drag_pct'])} | "
                    f"{cf['max_dd_pct']:.1f}% | {_fmt_ex(cf)} |"
                )
    lines.append("")

    # Section 3: Risk-Cap Audit for each archetype's best horizon/BE with V2_REGIME_VOL_ONLY
    lines.append("## 3. Drawdown & Risk-Cap Audit (`CAP_NONE` vs `CAP_RISK_8PCT` vs `CAP_RISK_6PCT`, Dime! Free-Quota)")
    lines.append("")
    lines.append("| Archetype | Ranker | Horizon | BE | RiskCap | PF(FQ) | Net PnL$(FQ) | MaxDD% | AvgWin$ | AvgLoss$ | Stress$ |")
    lines.append("| :--- | :--- | ---: | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for arch in ARCHETYPES:
        best_c = max(
            (c for c in res["all_configs"] if c["archetype"] == arch and c["risk_cap"] == "CAP_NONE"),
            key=lambda x: (x["gate"]["gates_passed"], x["freeq"]["net_pf"]),
        )
        for cap_lbl, _ in RISK_CAPS:
            cc = lookup[(arch, best_c["ranker"], best_c["horizon_td"], best_c["be_mode"], cap_lbl)]
            cf, cs = cc["freeq"], cc["stress"]
            lines.append(
                f"| `{arch}` | `{best_c['ranker']}` | {best_c['horizon_td']}td | {best_c['be_mode']} | {cap_lbl} | "
                f"{cf['net_pf']:.2f} | ${cf['total_net_pnl']:+.2f} | {cf['max_dd_pct']:.1f}% | "
                f"${cf['avg_win_usd']:+.2f} | ${cf['avg_loss_usd']:+.2f} | ${cs['total_net_pnl']:+.2f} |"
            )
    lines.append("")

    # Section 4: Year-by-Year Breakdown of Top 3 Distinct Archetypes
    lines.append("## 4. Year-by-Year Net PnL ($) Breakdown — Best Config per Archetype (Dime! Free-Quota)")
    lines.append("")
    lines.append("| Archetype | Spec | 2022H2 | 2023 | 2024 | 2025 | 2026 | Total |")
    lines.append("| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for arch in ARCHETYPES:
        bc = max(
            (c for c in res["all_configs"] if c["archetype"] == arch),
            key=lambda x: (x["gate"]["gates_passed"], x["freeq"]["net_pf"], x["freeq"]["total_net_pnl"]),
        )
        yp = bc["freeq"]["yearly_pnl"]
        yn = bc["freeq"]["yearly_n"]
        spec = f"{bc['ranker']} / {bc['horizon_td']}td / {bc['be_mode']} / {bc['risk_cap']}"
        cells = [f"${yp[y]:+.2f} ({yn[y]})" for y in ("2022H2", "2023", "2024", "2025", "2026")]
        lines.append(f"| `{arch}` | {spec} | " + " | ".join(cells) + f" | ${bc['freeq']['total_net_pnl']:+.2f} |")
    lines.append("")

    # Section 5: Ranker Monotonicity (15td, BE_OFF, All-Signals)
    lines.append("## 5. US Conviction Ranker Monotonicity (All-Signals, `15td`, `BE_OFF`, Dime! Free-Quota)")
    lines.append("")
    lines.append("| Archetype | Ranker | N | Low R | Mid R | Top R | Top - Low | Spearman Rho | Strict? |")
    lines.append("| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | :---: |")
    for m in res["monotonicity_15d"]:
        if m.get("insufficient_n"):
            continue
        lines.append(
            f"| `{m['archetype']}` | `{m['ranker']}` | {m['trades']} | {m['low_r']:+.4f} | "
            f"{m['mid_r']:+.4f} | {m['top_r']:+.4f} | {m['top_minus_low']:+.4f} | {m['rho']:+.4f} | "
            f"{'YES' if m['strict'] else 'NO'} |"
        )
    lines.append("")

    # Section 6: Watchlist Concentration & Target Economics
    lines.append("## 6. Empowered Engineer Diagnostics: Watchlist Breadth & THB Target Economics")
    lines.append(f"- **Minimum target % on `$184` slot to clear `$8` (~272 THB) net:** **{te['min_target_pct_for_8_usd']:.2f}%** (Base 0.421% RT) | **{te['min_target_pct_for_8_usd_freeq_1leg']:.2f}%** (1 free leg)")
    lines.append(f"- **Minimum target % on `$184` slot to clear `$15` (~510 THB) net:** **{te['min_target_pct_for_15_usd']:.2f}%** (Base 0.421% RT) | **{te['min_target_pct_for_15_usd_freeq_1leg']:.2f}%** (1 free leg)")
    lines.append("")
    lines.append("| Archetype | Signal Days | Multi-Cand Days % | Avg Concurrent | Unique Syms Traded (1-Slot) | Top-5 Share % | Top-5 Symbols |")
    lines.append("| :--- | ---: | ---: | ---: | ---: | ---: | :--- |")
    for arch, ca in res["concentration_audit"].items():
        t5 = ", ".join(f"{s}({n})" for s, n in ca["top5_symbols"])
        lines.append(
            f"| `{arch}` | {ca['signal_days']} | {ca['multi_cand_days_pct']:.1f}% | {ca['avg_concurrent']:.2f} | "
            f"{ca['unique_traded_1slot']}/35 | {ca['top5_share_pct']:.1f}% | {t5} |"
        )
    lines.append("")

    if g["verdict"] == "GO":
        lines.append("## 7. Frozen Wave 2 US Specification (Ready for Handoff)")
        lines.append(f"- **Sleeve ID:** `US_DESK_{best['archetype']}` (strictly isolated from live `V0_BASELINE` until shadow parity confirms)")
        lines.append(f"- **Ranker:** `{best['ranker']}`")
        lines.append(f"- **Eligibility:** `US` equities, `close >= $6.67` (Dime! $0-minimum Smart Commission)")
        lines.append(f"- **Time-Stop:** `{best['horizon_td']}` US trading days")
        lines.append(f"- **Breakeven Stop:** `{best['be_mode']}`")
        lines.append(f"- **Risk-Cap Sizing:** `{best['risk_cap']}` on `$184` slot")
        lines.append("")

    lines.append("## Artifacts")
    lines.append(f"- JSON: `{RESULTS_JSON_PATH}`")
    lines.append(f"- Report: `{REPORT_MD_PATH}`")
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    res = run_study()
    b = res["top_configs"][0]
    g, fq, st = b["gate"], b["freeq"], b["stress"]
    print("\n=== v0.9.0 WAVE 1c US-ONLY LOCK-IN COMPLETE ===")
    print(
        f"BEST: {b['archetype']} | {b['ranker']} | {b['horizon_td']}td | {b['be_mode']} | {b['risk_cap']} "
        f"-> {g['verdict']} ({g['gates_passed']}/7)"
    )
    print(
        f"  FQ: N={fq['trades']} PF={fq['net_pf']:.3f} NetR={fq['net_exp_r']:+.4f} "
        f"PnL=${fq['total_net_pnl']:+.2f} Drag={_fmt_drag(fq['fee_drag_pct'])} MaxDD={fq['max_dd_pct']:.1f}% "
        f"Stress=${st['total_net_pnl']:+.2f}"
    )
    print(f"Report: {REPORT_MD_PATH}")


if __name__ == "__main__":
    main()
