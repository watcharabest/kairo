from __future__ import annotations

import math
from typing import Any

import numpy as np

DIME_RT_FEE = 0.00421
FCD_ANNUAL_RATE = 0.045
MIN_MC_BARS = 60


def _compute_wilder_atr14(
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    period: int = 14,
) -> float:
    prev_closes = np.roll(closes, 1)
    prev_closes[0] = closes[0]
    tr = np.maximum(
        highs - lows,
        np.maximum(np.abs(highs - prev_closes), np.abs(lows - prev_closes)),
    )
    if tr.size <= period:
        return float(np.mean(tr))
    atr = float(np.mean(tr[:period]))
    alpha = 1.0 / float(period)
    for val in tr[period:]:
        atr = (1.0 - alpha) * atr + alpha * float(val)
    return atr


def run_time_machine_monte_carlo(
    bars: list[dict[str, Any]],
    *,
    n_replays: int = 10_000,
    horizon_td: int = 25,
    sl_atr_mult: float = 2.0,
    tp_atr_mult: float = 5.0,
    fee_rt: float = DIME_RT_FEE,
    fcd_annual_rate: float = FCD_ANNUAL_RATE,
    block_size: int = 5,
    seed: int = 42,
) -> dict[str, Any]:
    """Run vectorized moving-block bootstrap Time Machine Monte Carlo net of 0.421% RT fee."""
    sample_bars = len(bars)
    if sample_bars < MIN_MC_BARS:
        return {
            "status": "insufficient_history",
            "sample_bars": sample_bars,
            "n_replays": 0,
            "horizon_td": horizon_td,
        }

    opens = np.array([float(b["open"]) for b in bars], dtype=np.float64)
    highs = np.array([float(b["high"]) for b in bars], dtype=np.float64)
    lows = np.array([float(b["low"]) for b in bars], dtype=np.float64)
    closes = np.array([float(b["close"]) for b in bars], dtype=np.float64)

    if not (
        np.all(np.isfinite(opens))
        and np.all(np.isfinite(highs))
        and np.all(np.isfinite(lows))
        and np.all(np.isfinite(closes))
    ):
        return {
            "status": "invalid_data",
            "sample_bars": sample_bars,
            "n_replays": 0,
            "horizon_td": horizon_td,
        }

    entry_price = float(closes[-1])
    atr14 = _compute_wilder_atr14(highs, lows, closes, period=14)
    if entry_price <= 0.0 or not math.isfinite(atr14) or atr14 <= 0.0:
        return {
            "status": "invalid_atr",
            "sample_bars": sample_bars,
            "n_replays": 0,
            "horizon_td": horizon_td,
        }

    sl_price = entry_price - sl_atr_mult * atr14
    tp_price = entry_price + tp_atr_mult * atr14
    risk_per_share = entry_price - sl_price
    if sl_price <= 0.0 or risk_per_share <= 0.0:
        return {
            "status": "invalid_stops",
            "sample_bars": sample_bars,
            "n_replays": 0,
            "horizon_td": horizon_td,
        }

    prev_closes = closes[:-1]
    rel_open = opens[1:] / prev_closes
    rel_high = highs[1:] / prev_closes
    rel_low = lows[1:] / prev_closes
    rel_close = closes[1:] / prev_closes
    n_transitions = rel_close.size

    eff_block = max(1, min(block_size, n_transitions))
    n_blocks = int(math.ceil(horizon_td / eff_block))
    max_start = n_transitions - eff_block

    rng = np.random.default_rng(seed)
    starts = rng.integers(0, max_start + 1, size=(n_replays, n_blocks))
    offsets = np.arange(eff_block, dtype=np.int64)
    idx = (starts[:, :, None] + offsets[None, None, :]).reshape(n_replays, n_blocks * eff_block)[:, :horizon_td]

    curr_close = np.full(n_replays, entry_price, dtype=np.float64)
    active = np.ones(n_replays, dtype=bool)
    exit_prices = np.empty(n_replays, dtype=np.float64)
    outcomes = np.zeros(n_replays, dtype=np.int8)  # 0=TIME_STOP, 1=TP, -1=SL

    for day in range(horizon_td):
        day_idx = idx[:, day]
        day_open = curr_close * rel_open[day_idx]
        day_high = curr_close * rel_high[day_idx]
        day_low = curr_close * rel_low[day_idx]
        day_close = curr_close * rel_close[day_idx]

        # Conservative causal order: gap-down open SL -> intrabar SL -> intrabar TP
        gap_sl = active & (day_open <= sl_price)
        if np.any(gap_sl):
            exit_prices[gap_sl] = day_open[gap_sl]
            outcomes[gap_sl] = -1
            active[gap_sl] = False

        hit_sl = active & (day_low <= sl_price)
        if np.any(hit_sl):
            exit_prices[hit_sl] = sl_price
            outcomes[hit_sl] = -1
            active[hit_sl] = False

        hit_tp = active & (day_high >= tp_price)
        if np.any(hit_tp):
            exit_prices[hit_tp] = tp_price
            outcomes[hit_tp] = 1
            active[hit_tp] = False

        curr_close[active] = day_close[active]

    if np.any(active):
        exit_prices[active] = curr_close[active]
        outcomes[active] = 0

    net_returns = (exit_prices / entry_price) * (1.0 - fee_rt) - 1.0
    r_multiples = (net_returns * entry_price) / risk_per_share
    fcd_hurdle = (1.0 + fcd_annual_rate) ** (float(horizon_td) / 252.0) - 1.0

    pct_vals = np.percentile(net_returns, [10, 25, 50, 75, 90])

    return {
        "status": "ok",
        "n_replays": int(n_replays),
        "horizon_td": int(horizon_td),
        "block_size": int(eff_block),
        "fee_rt_pct": round(fee_rt * 100.0, 4),
        "entry_price": round(entry_price, 4),
        "atr14": round(atr14, 4),
        "sl_price": round(sl_price, 4),
        "tp_price": round(tp_price, 4),
        "tp_hit_prob": round(float(np.mean(outcomes == 1)), 4),
        "sl_hit_prob": round(float(np.mean(outcomes == -1)), 4),
        "time_stop_prob": round(float(np.mean(outcomes == 0)), 4),
        "win_prob": round(float(np.mean(net_returns > 0.0)), 4),
        "beats_fcd_prob": round(float(np.mean(net_returns > fcd_hurdle)), 4),
        "expected_net_return_pct": round(float(np.mean(net_returns)) * 100.0, 4),
        "median_net_return_pct": round(float(pct_vals[2]) * 100.0, 4),
        "p10_net_return_pct": round(float(pct_vals[0]) * 100.0, 4),
        "p25_net_return_pct": round(float(pct_vals[1]) * 100.0, 4),
        "p75_net_return_pct": round(float(pct_vals[3]) * 100.0, 4),
        "p90_net_return_pct": round(float(pct_vals[4]) * 100.0, 4),
        "expected_r": round(float(np.mean(r_multiples)), 4),
        "fcd_hurdle_pct": round(fcd_hurdle * 100.0, 4),
        "sample_bars": int(sample_bars),
    }
