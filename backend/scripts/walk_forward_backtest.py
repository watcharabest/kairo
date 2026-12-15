from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from statistics import median
import sys
from typing import Any, Literal

import pandas as pd
import yfinance as yf

# Ensure backend/ is on sys.path when executed as a standalone script
_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.engine.position_sizer import (  # noqa: E402
    apply_execution_costs,
    calculate_position_size,
    get_round_trip_fee_buffer,
)
from app.engine.regime_gate import evaluate_macro_regime  # noqa: E402
from app.engine.rules.ema_pullback import (  # noqa: E402
    evaluate_ema_pullback,
    evaluate_ema_pullback_short,
)
from app.services.settlement import (  # noqa: E402
    _parse_iso_ts,
    evaluate_position_settlement,
)

AblationVariant = Literal[
    "A0_BASELINE",
    "A1_NO_BE",
    "A2_BE_15R",
    "A3_PARTIAL_1R",
    "A4_TRAIL_1R",
]

ABLATION_VARIANTS: tuple[AblationVariant, ...] = (
    "A0_BASELINE",
    "A1_NO_BE",
    "A2_BE_15R",
    "A3_PARTIAL_1R",
    "A4_TRAIL_1R",
)

R_BUCKETS: tuple[str, ...] = (
    "< -1.2R",
    "-1.2R to -0.8R",
    "-0.8R to -0.05R",
    "-0.05R to +0.05R",
    "+0.05R to +0.5R",
    "+0.5R to +1.0R",
    "+1.0R to +1.5R",
    "> +1.5R",
)


def _generate_synthetic_candles(symbol: str, total_bars: int = 560) -> list[dict[str, Any]]:
    """Deterministic multi-regime synthetic OHLCV generator for offline testing."""
    candles: list[dict[str, Any]] = []
    price = 100.0 if not symbol.endswith("USD") else 30000.0
    base_dt = datetime(2025, 1, 1, tzinfo=timezone.utc)
    for i in range(total_bars):
        phase = (i // 140) % 4
        if phase == 0:
            drift = 0.004 if (i % 7) not in (4, 5) else -0.005
        elif phase == 1:
            drift = -0.004 if (i % 7) not in (4, 5) else 0.005
        elif phase == 2:
            drift = 0.0035 if (i % 6) != 4 else -0.0045
        else:
            drift = -0.0035 if (i % 6) != 4 else 0.0045

        open_p = price
        close_p = max(5.0, open_p * (1.0 + drift))
        high_p = max(open_p, close_p) * 1.012
        low_p = min(open_p, close_p) * 0.988
        candles.append(
            {
                "timestamp": (base_dt + timedelta(days=i)).isoformat(),
                "open": round(open_p, 4),
                "high": round(high_p, 4),
                "low": round(low_p, 4),
                "close": round(close_p, 4),
                "volume": 1_500_000.0,
            }
        )
        price = close_p
    return candles


def _download_yfinance_candles(symbol: str, years: int) -> list[dict[str, Any]]:
    df = yf.download(
        tickers=symbol,
        period=f"{max(1, years)}y",
        interval="1d",
        auto_adjust=True,
        progress=False,
    )
    if df is None or getattr(df, "empty", True):
        return []
    if isinstance(df.columns, pd.MultiIndex):
        df = df.copy()
        df.columns = [col[0] for col in df.columns]
    rows: list[dict[str, Any]] = []
    for idx, rec in df.iterrows():
        try:
            o = float(rec["Open"])
            h = float(rec["High"])
            l = float(rec["Low"])
            c = float(rec["Close"])
            v = float(rec.get("Volume", 0.0))
        except (KeyError, TypeError, ValueError):
            continue
        if c <= 0.0 or h <= 0.0 or l <= 0.0:
            continue
        rows.append(
            {
                "timestamp": str(idx),
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": max(0.0, v),
            }
        )
    return rows


def find_realistic_entry_fill(
    *,
    signal_idx: int,
    side: Literal["LONG", "SHORT"],
    entry_low: float,
    entry_high: float,
    stop_loss: float,
    candles: list[dict[str, Any]],
    max_wait_bars: int = 3,
) -> tuple[int, float] | None:
    """Find first realistic entry fill within [signal_idx + 1, signal_idx + max_wait_bars].

    Ensures the bar's [low, high] actually trades through the trigger and never fills
    outside the bar's OHLC range. Returns (fill_idx, raw_entry_price) or None.
    """
    last_allowed = min(len(candles) - 2, signal_idx + max_wait_bars)
    for f in range(signal_idx + 1, last_allowed + 1):
        bar = candles[f]
        try:
            bar_open = float(bar["open"])
            bar_high = float(bar["high"])
            bar_low = float(bar["low"])
        except (KeyError, TypeError, ValueError):
            continue
        if bar_high < bar_low or bar_open <= 0.0:
            continue

        if side == "LONG":
            if bar_low <= entry_high:
                if bar_open <= entry_high:
                    if bar_open <= stop_loss:
                        return None
                    return f, bar_open
                return f, entry_high
        else:
            if bar_high >= entry_low:
                if bar_open >= entry_low:
                    if bar_open >= stop_loss:
                        return None
                    return f, bar_open
                return f, entry_low
    return None


def compute_trade_excursions(
    *,
    entry_price: float,
    initial_stop_loss: float,
    side: str,
    candles: list[dict[str, Any]],
    trigger_timestamp: str | None,
) -> tuple[float, float, int]:
    """Compute Max Favorable Excursion (MFE in R), Max Adverse Excursion (MAE in R), and bars held."""
    initial_risk = abs(float(entry_price) - float(initial_stop_loss))
    if initial_risk <= 0.0 or not candles:
        return 0.0, 0.0, 0

    side_norm = "SHORT" if str(side).upper().strip() == "SHORT" else "LONG"
    max_fav = 0.0
    max_adv = 0.0
    bars_held = 0

    for bar in candles:
        try:
            high_val = float(bar["high"])
            low_val = float(bar["low"])
        except (KeyError, TypeError, ValueError):
            continue
        bars_held += 1
        if side_norm == "SHORT":
            fav = max(0.0, (entry_price - low_val) / initial_risk)
            adv = max(0.0, (high_val - entry_price) / initial_risk)
        else:
            fav = max(0.0, (high_val - entry_price) / initial_risk)
            adv = max(0.0, (entry_price - low_val) / initial_risk)
        max_fav = max(max_fav, fav)
        max_adv = max(max_adv, adv)
        if trigger_timestamp and str(bar.get("timestamp") or "") == trigger_timestamp:
            break

    return round(max_fav, 4), round(max_adv, 4), bars_held


def classify_diagnostic_exit_reason(
    exit_reason: str | None,
    breakeven_triggered: bool,
) -> str:
    """Classify settlement exit_reason into TP, SL, BREAKEVEN, TIME_STOP, or END_OF_DATA."""
    if exit_reason == "TP_HIT":
        return "TP"
    if exit_reason == "SL_HIT":
        return "BREAKEVEN" if breakeven_triggered else "SL"
    if exit_reason == "TIME_STOP":
        return "TIME_STOP"
    return str(exit_reason or "END_OF_DATA")


def bucket_r_multiple(r: float) -> str:
    """Assign a realized R-multiple into one of 8 diagnostic distribution buckets."""
    if r < -1.2:
        return "< -1.2R"
    if r < -0.8:
        return "-1.2R to -0.8R"
    if r < -0.05:
        return "-0.8R to -0.05R"
    if r <= 0.05:
        return "-0.05R to +0.05R"
    if r <= 0.5:
        return "+0.05R to +0.5R"
    if r <= 1.0:
        return "+0.5R to +1.0R"
    if r <= 1.5:
        return "+1.0R to +1.5R"
    return "> +1.5R"


def _close_leg_with_costs(
    *,
    entry_price: float,
    raw_exit_price: float,
    quantity: float,
    side: Literal["LONG", "SHORT"],
    asset_class: str,
    entry_fee_usd: float,
) -> tuple[float, float, float, float]:
    costs = apply_execution_costs(
        price=raw_exit_price,
        side="BUY" if side == "SHORT" else "SELL",
        asset_class=asset_class,
        quantity=quantity,
    )
    fill_exit = float(costs["fill_price"])
    exit_fee = float(costs["fee_usd"])
    exit_slip = float(costs["slippage_usd"])
    gross_pnl = (
        (entry_price - fill_exit) * quantity
        if side == "SHORT"
        else (fill_exit - entry_price) * quantity
    )
    net_pnl = round(gross_pnl - entry_fee_usd - exit_fee, 4)
    return fill_exit, net_pnl, exit_fee, exit_slip


def simulate_trade_with_variant(
    *,
    symbol: str,
    market: str,
    side: Literal["LONG", "SHORT"],
    window: int,
    entry_idx: int,
    raw_entry: float,
    fill_entry: float,
    entry_fee: float,
    entry_slip: float,
    sl: float,
    tp: float,
    qty: float,
    candles: list[dict[str, Any]],
    variant: AblationVariant = "A0_BASELINE",
    max_hold_hours_override: float | None = None,
) -> tuple[dict[str, Any], int]:
    """Simulate a single trade bar-by-bar from entry_idx+1 until exit or END_OF_DATA."""
    entry_ts = str(candles[entry_idx].get("timestamp") or "")
    initial_risk_dist = abs(fill_entry - sl)
    initial_risk_usd = round(initial_risk_dist * qty, 6)
    fee_buffer = get_round_trip_fee_buffer(market)
    max_hold_hours = (
        float(max_hold_hours_override)
        if max_hold_hours_override is not None
        else (72.0 if market == "CRYPTO" else 168.0)
    )

    active_sl = float(sl)
    be_armed = False
    exit_idx = len(candles) - 1
    exit_ts = str(candles[exit_idx].get("timestamp") or "")
    exit_price = float(candles[exit_idx]["close"])
    net_pnl = 0.0
    exit_fee = 0.0
    exit_slip = 0.0
    diag_reason = "END_OF_DATA"
    raw_exit_reason = "END_OF_DATA"

    if variant in ("A0_BASELINE", "A1_NO_BE", "A2_BE_15R"):
        be_mult: float | None = 1.0 if variant == "A0_BASELINE" else (1.5 if variant == "A2_BE_15R" else None)
        settled = False
        for k in range(entry_idx + 1, len(candles)):
            bar = candles[k]
            bar_dt = _parse_iso_ts(str(bar.get("timestamp") or ""))
            decision = evaluate_position_settlement(
                entry_price=fill_entry,
                stop_loss=active_sl,
                target_price=tp,
                quantity=qty,
                candles=[bar],
                opened_at=entry_ts,
                asset_class=market,
                initial_stop_loss=sl,
                entry_fee_usd=entry_fee,
                breakeven_armed=be_armed,
                max_hold_hours=max_hold_hours,
                now=bar_dt,
                apply_costs=True,
                side=side,
                breakeven_r_multiple=be_mult,
            )
            if decision.breakeven_triggered and decision.new_stop_loss is not None:
                active_sl = float(decision.new_stop_loss)
                be_armed = True
            if decision.should_settle and decision.realized_pnl is not None:
                exit_idx = k
                exit_ts = str(decision.trigger_timestamp or bar.get("timestamp") or "")
                exit_price = float(decision.exit_price or 0.0)
                net_pnl = float(decision.realized_pnl)
                exit_fee = float(decision.exit_fee_usd)
                exit_slip = float(decision.slippage_usd)
                raw_exit_reason = str(decision.exit_reason or "END_OF_DATA")
                diag_reason = classify_diagnostic_exit_reason(decision.exit_reason, be_armed)
                settled = True
                break
        if not settled:
            final_bar = candles[-1]
            exit_idx = len(candles) - 1
            exit_ts = str(final_bar.get("timestamp") or "")
            exit_price, net_pnl, exit_fee, exit_slip = _close_leg_with_costs(
                entry_price=fill_entry,
                raw_exit_price=float(final_bar["close"]),
                quantity=qty,
                side=side,
                asset_class=market,
                entry_fee_usd=entry_fee,
            )
            raw_exit_reason = "END_OF_DATA"
            diag_reason = "END_OF_DATA"

    elif variant == "A3_PARTIAL_1R":
        half_qty = qty * 0.5
        leg1_entry_fee = entry_fee * 0.5
        leg2_entry_fee = entry_fee - leg1_entry_fee
        partial_taken = False
        leg1_pnl = 0.0
        leg1_fee = 0.0
        leg1_slip = 0.0
        partial_target = (
            fill_entry - initial_risk_dist if side == "SHORT" else fill_entry + initial_risk_dist
        )
        opened_dt = _parse_iso_ts(entry_ts)
        settled = False

        for k in range(entry_idx + 1, len(candles)):
            bar = candles[k]
            bar_open = float(bar["open"])
            bar_high = float(bar["high"])
            bar_low = float(bar["low"])
            bar_close = float(bar["close"])
            bar_ts = str(bar.get("timestamp") or "")

            hit_sl = (bar_high >= active_sl) if side == "SHORT" else (bar_low <= active_sl)
            if hit_sl:
                sl_fill = (
                    bar_open
                    if ((side == "SHORT" and bar_open >= active_sl) or (side == "LONG" and bar_open <= active_sl))
                    else active_sl
                )
                rem_qty = half_qty if partial_taken else qty
                rem_entry_fee = leg2_entry_fee if partial_taken else entry_fee
                exit_price, leg2_pnl, leg2_fee, leg2_slip = _close_leg_with_costs(
                    entry_price=fill_entry,
                    raw_exit_price=sl_fill,
                    quantity=rem_qty,
                    side=side,
                    asset_class=market,
                    entry_fee_usd=rem_entry_fee,
                )
                net_pnl = round(leg1_pnl + leg2_pnl, 4)
                exit_fee = round(leg1_fee + leg2_fee, 6)
                exit_slip = round(leg1_slip + leg2_slip, 6)
                exit_idx = k
                exit_ts = bar_ts
                raw_exit_reason = "SL_HIT"
                diag_reason = "PARTIAL_BE" if partial_taken else "SL"
                settled = True
                break

            if not partial_taken:
                hit_partial = (bar_low <= partial_target) if side == "SHORT" else (bar_high >= partial_target)
                if hit_partial:
                    _, leg1_pnl, leg1_fee, leg1_slip = _close_leg_with_costs(
                        entry_price=fill_entry,
                        raw_exit_price=partial_target,
                        quantity=half_qty,
                        side=side,
                        asset_class=market,
                        entry_fee_usd=leg1_entry_fee,
                    )
                    partial_taken = True
                    be_armed = True
                    active_sl = round(
                        fill_entry * (1.0 - fee_buffer if side == "SHORT" else 1.0 + fee_buffer),
                        6,
                    )

            hit_tp = (bar_low <= tp) if side == "SHORT" else (bar_high >= tp)
            if hit_tp:
                rem_qty = half_qty if partial_taken else qty
                rem_entry_fee = leg2_entry_fee if partial_taken else entry_fee
                exit_price, leg2_pnl, leg2_fee, leg2_slip = _close_leg_with_costs(
                    entry_price=fill_entry,
                    raw_exit_price=tp,
                    quantity=rem_qty,
                    side=side,
                    asset_class=market,
                    entry_fee_usd=rem_entry_fee,
                )
                net_pnl = round(leg1_pnl + leg2_pnl, 4)
                exit_fee = round(leg1_fee + leg2_fee, 6)
                exit_slip = round(leg1_slip + leg2_slip, 6)
                exit_idx = k
                exit_ts = bar_ts
                raw_exit_reason = "TP_HIT"
                diag_reason = "TP"
                settled = True
                break

            bar_dt = _parse_iso_ts(bar_ts)
            if opened_dt is not None and bar_dt is not None:
                held_h = (bar_dt - opened_dt).total_seconds() / 3600.0
                not_in_profit = (bar_close >= fill_entry) if side == "SHORT" else (bar_close <= fill_entry)
                if held_h > max_hold_hours and not_in_profit:
                    rem_qty = half_qty if partial_taken else qty
                    rem_entry_fee = leg2_entry_fee if partial_taken else entry_fee
                    exit_price, leg2_pnl, leg2_fee, leg2_slip = _close_leg_with_costs(
                        entry_price=fill_entry,
                        raw_exit_price=bar_close,
                        quantity=rem_qty,
                        side=side,
                        asset_class=market,
                        entry_fee_usd=rem_entry_fee,
                    )
                    net_pnl = round(leg1_pnl + leg2_pnl, 4)
                    exit_fee = round(leg1_fee + leg2_fee, 6)
                    exit_slip = round(leg1_slip + leg2_slip, 6)
                    exit_idx = k
                    exit_ts = bar_ts
                    raw_exit_reason = "TIME_STOP"
                    diag_reason = "TIME_STOP"
                    settled = True
                    break

        if not settled:
            final_bar = candles[-1]
            rem_qty = half_qty if partial_taken else qty
            rem_entry_fee = leg2_entry_fee if partial_taken else entry_fee
            exit_idx = len(candles) - 1
            exit_ts = str(final_bar.get("timestamp") or "")
            exit_price, leg2_pnl, leg2_fee, leg2_slip = _close_leg_with_costs(
                entry_price=fill_entry,
                raw_exit_price=float(final_bar["close"]),
                quantity=rem_qty,
                side=side,
                asset_class=market,
                entry_fee_usd=rem_entry_fee,
            )
            net_pnl = round(leg1_pnl + leg2_pnl, 4)
            exit_fee = round(leg1_fee + leg2_fee, 6)
            exit_slip = round(leg1_slip + leg2_slip, 6)
            raw_exit_reason = "END_OF_DATA"
            diag_reason = "END_OF_DATA"

    else:  # A4_TRAIL_1R: pure 1.0R trailing stop once >= +1.0R reached, no fixed TP cap
        best_price = fill_entry
        trail_armed = False
        opened_dt = _parse_iso_ts(entry_ts)
        settled = False

        for k in range(entry_idx + 1, len(candles)):
            bar = candles[k]
            bar_open = float(bar["open"])
            bar_high = float(bar["high"])
            bar_low = float(bar["low"])
            bar_close = float(bar["close"])
            bar_ts = str(bar.get("timestamp") or "")

            hit_sl = (bar_high >= active_sl) if side == "SHORT" else (bar_low <= active_sl)
            if hit_sl:
                sl_fill = (
                    bar_open
                    if ((side == "SHORT" and bar_open >= active_sl) or (side == "LONG" and bar_open <= active_sl))
                    else active_sl
                )
                exit_price, net_pnl, exit_fee, exit_slip = _close_leg_with_costs(
                    entry_price=fill_entry,
                    raw_exit_price=sl_fill,
                    quantity=qty,
                    side=side,
                    asset_class=market,
                    entry_fee_usd=entry_fee,
                )
                exit_idx = k
                exit_ts = bar_ts
                raw_exit_reason = "SL_HIT"
                diag_reason = "TRAIL_STOP" if trail_armed else "SL"
                settled = True
                break

            if side == "SHORT":
                best_price = min(best_price, bar_low)
                if (fill_entry - best_price) >= initial_risk_dist:
                    trail_armed = True
                    be_armed = True
                    cand_sl = round(best_price + initial_risk_dist, 6)
                    if cand_sl < active_sl:
                        active_sl = cand_sl
            else:
                best_price = max(best_price, bar_high)
                if (best_price - fill_entry) >= initial_risk_dist:
                    trail_armed = True
                    be_armed = True
                    cand_sl = round(best_price - initial_risk_dist, 6)
                    if cand_sl > active_sl:
                        active_sl = cand_sl

            bar_dt = _parse_iso_ts(bar_ts)
            if not trail_armed and opened_dt is not None and bar_dt is not None:
                held_h = (bar_dt - opened_dt).total_seconds() / 3600.0
                not_in_profit = (bar_close >= fill_entry) if side == "SHORT" else (bar_close <= fill_entry)
                if held_h > max_hold_hours and not_in_profit:
                    exit_price, net_pnl, exit_fee, exit_slip = _close_leg_with_costs(
                        entry_price=fill_entry,
                        raw_exit_price=bar_close,
                        quantity=qty,
                        side=side,
                        asset_class=market,
                        entry_fee_usd=entry_fee,
                    )
                    exit_idx = k
                    exit_ts = bar_ts
                    raw_exit_reason = "TIME_STOP"
                    diag_reason = "TIME_STOP"
                    settled = True
                    break

        if not settled:
            final_bar = candles[-1]
            exit_idx = len(candles) - 1
            exit_ts = str(final_bar.get("timestamp") or "")
            exit_price, net_pnl, exit_fee, exit_slip = _close_leg_with_costs(
                entry_price=fill_entry,
                raw_exit_price=float(final_bar["close"]),
                quantity=qty,
                side=side,
                asset_class=market,
                entry_fee_usd=entry_fee,
            )
            raw_exit_reason = "END_OF_DATA"
            diag_reason = "END_OF_DATA"

    realized_r = round(net_pnl / initial_risk_usd, 3) if initial_risk_usd > 0.0 else 0.0
    total_drag_usd = round(entry_fee + exit_fee + entry_slip + exit_slip, 6)
    mfe_r, mae_r, bars_held = compute_trade_excursions(
        entry_price=fill_entry,
        initial_stop_loss=sl,
        side=side,
        candles=candles[entry_idx + 1 : exit_idx + 1],
        trigger_timestamp=exit_ts,
    )

    trade_rec = {
        "symbol": symbol,
        "market": market,
        "side": side,
        "window": window,
        "entry_date": entry_ts,
        "exit_date": exit_ts,
        "raw_entry": round(raw_entry, 6),
        "entry": round(fill_entry, 6),
        "sl": round(sl, 6),
        "tp": round(tp, 6),
        "exit_price": round(exit_price, 6),
        "quantity": qty,
        "exit_reason": raw_exit_reason,
        "diagnostic_exit_reason": diag_reason,
        "breakeven_triggered": be_armed,
        "realized_pnl": round(net_pnl, 2),
        "gross_pnl": round(net_pnl + total_drag_usd, 4),
        "realized_r": realized_r,
        "mfe_r": mfe_r,
        "mae_r": mae_r,
        "bars_held": bars_held,
        "entry_fee_usd": entry_fee,
        "exit_fee_usd": exit_fee,
        "entry_slippage_usd": entry_slip,
        "exit_slippage_usd": exit_slip,
        "total_drag_usd": total_drag_usd,
        "initial_risk_usd": initial_risk_usd,
    }
    return trade_rec, exit_idx


def _compute_group_metrics(group: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(group)
    if total == 0:
        return {
            "trades": 0,
            "win_rate_pct": 0.0,
            "true_win_rate_pct": 0.0,
            "breakeven_rate_pct": 0.0,
            "loss_rate_pct": 0.0,
            "profit_factor": 0.0,
            "expectancy_r": 0.0,
            "avg_win_r": 0.0,
            "avg_loss_r": 0.0,
            "net_pnl_usd": 0.0,
        }
    wins = [t for t in group if float(t["realized_pnl"]) > 0.0]
    losses = [t for t in group if float(t["realized_pnl"]) <= 0.0]
    true_wins = [t for t in group if float(t["realized_r"]) > 0.05]
    be_trades = [t for t in group if -0.05 <= float(t["realized_r"]) <= 0.05]
    true_losses = [t for t in group if float(t["realized_r"]) < -0.05]

    gp = sum(float(t["realized_pnl"]) for t in wins)
    gl = abs(sum(float(t["realized_pnl"]) for t in losses))
    pf = round(gp / gl, 3) if gl > 0.0 else (round(gp, 3) if gp > 0.0 else 0.0)
    return {
        "trades": total,
        "win_rate_pct": round((len(wins) / total) * 100.0, 2),
        "true_win_rate_pct": round((len(true_wins) / total) * 100.0, 2),
        "breakeven_rate_pct": round((len(be_trades) / total) * 100.0, 2),
        "loss_rate_pct": round((len(true_losses) / total) * 100.0, 2),
        "profit_factor": pf,
        "expectancy_r": round(sum(float(t["realized_r"]) for t in group) / total, 3),
        "avg_win_r": round(sum(float(t["realized_r"]) for t in true_wins) / len(true_wins), 3) if true_wins else 0.0,
        "avg_loss_r": round(sum(float(t["realized_r"]) for t in true_losses) / len(true_losses), 3) if true_losses else 0.0,
        "net_pnl_usd": round(sum(float(t["realized_pnl"]) for t in group), 2),
    }


def build_diagnostic_report(
    trades: list[dict[str, Any]],
    *,
    unsettled_dropped_trades: int = 0,
) -> dict[str, Any]:
    """Aggregate deep diagnostic telemetry from settled backtest trades."""
    total = len(trades)
    wins = [t for t in trades if float(t["realized_pnl"]) > 0.0]
    losses = [t for t in trades if float(t["realized_pnl"]) <= 0.0]
    true_wins = [t for t in trades if float(t["realized_r"]) > 0.05]
    be_trades = [t for t in trades if -0.05 <= float(t["realized_r"]) <= 0.05]
    true_losses = [t for t in trades if float(t["realized_r"]) < -0.05]

    net_gp = sum(float(t["realized_pnl"]) for t in wins)
    net_gl = abs(sum(float(t["realized_pnl"]) for t in losses))
    pf_net = round(net_gp / net_gl, 3) if net_gl > 0.0 else (round(net_gp, 3) if net_gp > 0.0 else 0.0)

    gross_wins = [t for t in trades if float(t.get("gross_pnl", t["realized_pnl"])) > 0.0]
    gross_losses = [t for t in trades if float(t.get("gross_pnl", t["realized_pnl"])) <= 0.0]
    gross_gp = sum(float(t.get("gross_pnl", t["realized_pnl"])) for t in gross_wins)
    gross_gl = abs(sum(float(t.get("gross_pnl", t["realized_pnl"])) for t in gross_losses))
    pf_gross = round(gross_gp / gross_gl, 3) if gross_gl > 0.0 else (round(gross_gp, 3) if gross_gp > 0.0 else 0.0)

    win_rs = [float(t["realized_r"]) for t in true_wins]
    loss_rs = [float(t["realized_r"]) for t in true_losses]
    avg_win_r = round(sum(win_rs) / len(win_rs), 3) if win_rs else 0.0
    avg_loss_r = round(sum(loss_rs) / len(loss_rs), 3) if loss_rs else 0.0
    payoff_ratio = round(avg_win_r / abs(avg_loss_r), 3) if avg_loss_r < 0.0 else 0.0

    total_fee_usd = round(sum(float(t.get("entry_fee_usd", 0.0)) + float(t.get("exit_fee_usd", 0.0)) for t in trades), 2)
    total_slip_usd = round(sum(float(t.get("entry_slippage_usd", 0.0)) + float(t.get("exit_slippage_usd", 0.0)) for t in trades), 2)
    total_drag_usd = round(total_fee_usd + total_slip_usd, 2)
    total_drag_r = round(
        sum(
            (float(t.get("total_drag_usd", 0.0)) / float(t["initial_risk_usd"]))
            for t in trades
            if float(t.get("initial_risk_usd", 0.0)) > 0.0
        ),
        3,
    )

    overall_summary = {
        "total_trades": total,
        "unsettled_dropped_trades": unsettled_dropped_trades,
        "win_rate_pct": round((len(wins) / total) * 100.0, 2) if total > 0 else 0.0,
        "true_win_rate_pct": round((len(true_wins) / total) * 100.0, 2) if total > 0 else 0.0,
        "breakeven_rate_pct": round((len(be_trades) / total) * 100.0, 2) if total > 0 else 0.0,
        "loss_rate_pct": round((len(true_losses) / total) * 100.0, 2) if total > 0 else 0.0,
        "profit_factor_gross": pf_gross,
        "profit_factor_net": pf_net,
        "expectancy_r": round(sum(float(t["realized_r"]) for t in trades) / total, 3) if total > 0 else 0.0,
        "realized_payoff_ratio": payoff_ratio,
        "avg_win_r": avg_win_r,
        "median_win_r": round(median(win_rs), 3) if win_rs else 0.0,
        "max_win_r": round(max(win_rs), 3) if win_rs else 0.0,
        "avg_loss_r": avg_loss_r,
        "median_loss_r": round(median(loss_rs), 3) if loss_rs else 0.0,
        "max_loss_r": round(min(loss_rs), 3) if loss_rs else 0.0,
        "total_fee_usd": total_fee_usd,
        "total_slippage_usd": total_slip_usd,
        "total_drag_usd": total_drag_usd,
        "total_drag_r": total_drag_r,
        "gross_pnl_usd": round(sum(float(t.get("gross_pnl", t["realized_pnl"])) for t in trades), 2),
        "net_pnl_usd": round(sum(float(t["realized_pnl"]) for t in trades), 2),
    }

    by_side = {
        side_key: _compute_group_metrics([t for t in trades if t.get("side") == side_key])
        for side_key in ("LONG", "SHORT")
    }

    seen_symbols = list(dict.fromkeys(str(t.get("symbol") or "") for t in trades if t.get("symbol")))
    by_symbol = {
        sym_key: _compute_group_metrics([t for t in trades if t.get("symbol") == sym_key])
        for sym_key in seen_symbols
    }

    base_reasons = ["TP", "SL", "BREAKEVEN", "TIME_STOP", "END_OF_DATA"]
    extra_reasons = [
        r for r in ("PARTIAL_BE", "TRAIL_STOP")
        if any(t.get("diagnostic_exit_reason") == r for t in trades)
    ]
    by_exit_reason: list[dict[str, Any]] = []
    for reason_key in base_reasons + extra_reasons:
        grp = [t for t in trades if t.get("diagnostic_exit_reason") == reason_key]
        cnt = len(grp)
        grp_wins = sum(1 for t in grp if float(t["realized_r"]) > 0.05)
        by_exit_reason.append(
            {
                "exit_reason": reason_key,
                "count": cnt,
                "pct_of_total": round((cnt / total) * 100.0, 2) if total > 0 else 0.0,
                "win_rate_pct": round((grp_wins / cnt) * 100.0, 2) if cnt > 0 else 0.0,
                "avg_realized_r": round(sum(float(t["realized_r"]) for t in grp) / cnt, 3) if cnt > 0 else 0.0,
                "total_r": round(sum(float(t["realized_r"]) for t in grp), 3),
                "avg_mfe_r": round(sum(float(t.get("mfe_r", 0.0)) for t in grp) / cnt, 3) if cnt > 0 else 0.0,
                "avg_mae_r": round(sum(float(t.get("mae_r", 0.0)) for t in grp) / cnt, 3) if cnt > 0 else 0.0,
            }
        )

    bucket_counts = {b: 0 for b in R_BUCKETS}
    for t in trades:
        b = bucket_r_multiple(float(t["realized_r"]))
        bucket_counts[b] += 1
    r_distribution = [
        {
            "bucket": b,
            "count": bucket_counts[b],
            "pct_of_total": round((bucket_counts[b] / total) * 100.0, 2) if total > 0 else 0.0,
        }
        for b in R_BUCKETS
    ]

    def _anomaly_row(t: dict[str, Any]) -> dict[str, Any]:
        return {
            "symbol": t.get("symbol", ""),
            "side": t.get("side", ""),
            "entry_date": str(t.get("entry_date", ""))[:10],
            "exit_date": str(t.get("exit_date", ""))[:10],
            "entry": t.get("entry", 0.0),
            "sl": t.get("sl", 0.0),
            "tp": t.get("tp", 0.0),
            "exit_price": t.get("exit_price", 0.0),
            "realized_r": t.get("realized_r", 0.0),
            "mfe_r": t.get("mfe_r", 0.0),
            "mae_r": t.get("mae_r", 0.0),
            "exit_reason": t.get("diagnostic_exit_reason", ""),
        }

    worst_losses = sorted(true_losses or losses, key=lambda t: float(t["realized_r"]))[:5]
    smallest_wins = sorted(true_wins or wins, key=lambda t: float(t["realized_r"]))[:5]

    return {
        "overall_summary": overall_summary,
        "by_side": by_side,
        "by_symbol": by_symbol,
        "by_exit_reason": by_exit_reason,
        "r_distribution": r_distribution,
        "anomalies": {
            "top_5_worst_losses": [_anomaly_row(t) for t in worst_losses],
            "top_5_smallest_wins": [_anomaly_row(t) for t in smallest_wins],
        },
    }


def format_diagnostic_tables(diag: dict[str, Any], *, title_prefix: str = "") -> str:
    """Format diagnostic report as clean pure-ASCII tables."""
    s = diag["overall_summary"]
    hdr = f"{title_prefix} " if title_prefix else ""
    lines: list[str] = [
        "",
        f"=== {hdr}1. OVERALL DIAGNOSTIC SUMMARY ===",
        f"Total Settled Trades : {s['total_trades']} (Unsettled/Dropped: {s['unsettled_dropped_trades']})",
        f"True Win Rate (>0.05R): {s['true_win_rate_pct']:.2f}% | BE (-0.05..+0.05R): {s['breakeven_rate_pct']:.2f}% | Loss (<-0.05R): {s['loss_rate_pct']:.2f}%",
        f"Profit Factor (Gross): {s['profit_factor_gross']:.3f} | Profit Factor (Net): {s['profit_factor_net']:.3f}",
        f"Expectancy (R)       : {s['expectancy_r']:+.3f}R | Realized Payoff Ratio: {s['realized_payoff_ratio']:.3f}",
        f"TrueWin R (Avg/Med/Max): {s['avg_win_r']:+.3f}R / {s['median_win_r']:+.3f}R / {s['max_win_r']:+.3f}R",
        f"Loss R    (Avg/Med/Max): {s['avg_loss_r']:+.3f}R / {s['median_loss_r']:+.3f}R / {s['max_loss_r']:+.3f}R",
        f"Cost Drag (Fee+Slip) : ${s['total_drag_usd']:.2f} (Fee ${s['total_fee_usd']:.2f} + Slip ${s['total_slippage_usd']:.2f}) | {s['total_drag_r']:.3f}R",
        f"Gross PnL / Net PnL  : ${s['gross_pnl_usd']:+.2f} / ${s['net_pnl_usd']:+.2f}",
        "",
        f"=== {hdr}2. BREAKDOWN BY SIDE ===",
        f"{'Side':<8} | {'Trades':>6} | {'TrueWR%':>7} | {'BE%':>6} | {'PF':>6} | {'Exp(R)':>8} | {'AvgWinR':>8} | {'AvgLossR':>8} | {'NetPnL($)':>10}",
        "-" * 87,
    ]
    for side_key, m in diag["by_side"].items():
        lines.append(
            f"{side_key:<8} | {m['trades']:>6} | {m['true_win_rate_pct']:>6.2f}% | {m['breakeven_rate_pct']:>5.1f}% | {m['profit_factor']:>6.3f} | "
            f"{m['expectancy_r']:>+8.3f} | {m['avg_win_r']:>+8.3f} | {m['avg_loss_r']:>+8.3f} | {m['net_pnl_usd']:>+10.2f}"
        )

    lines.extend(
        [
            "",
            f"=== {hdr}3. BREAKDOWN BY SYMBOL ===",
            f"{'Symbol':<10} | {'Trades':>6} | {'TrueWR%':>7} | {'BE%':>6} | {'PF':>6} | {'Exp(R)':>8} | {'AvgWinR':>8} | {'AvgLossR':>8} | {'NetPnL($)':>10}",
            "-" * 89,
        ]
    )
    for sym_key, m in diag["by_symbol"].items():
        lines.append(
            f"{sym_key:<10} | {m['trades']:>6} | {m['true_win_rate_pct']:>6.2f}% | {m['breakeven_rate_pct']:>5.1f}% | {m['profit_factor']:>6.3f} | "
            f"{m['expectancy_r']:>+8.3f} | {m['avg_win_r']:>+8.3f} | {m['avg_loss_r']:>+8.3f} | {m['net_pnl_usd']:>+10.2f}"
        )

    lines.extend(
        [
            "",
            f"=== {hdr}4. BREAKDOWN BY EXIT REASON ===",
            f"{'Reason':<12} | {'Count':>5} | {'Pct':>7} | {'TrueWR%':>7} | {'AvgR':>8} | {'TotalR':>9} | {'AvgMFE(R)':>9} | {'AvgMAE(R)':>9}",
            "-" * 82,
        ]
    )
    for row in diag["by_exit_reason"]:
        lines.append(
            f"{row['exit_reason']:<12} | {row['count']:>5} | {row['pct_of_total']:>6.2f}% | {row['win_rate_pct']:>6.2f}% | "
            f"{row['avg_realized_r']:>+8.3f} | {row['total_r']:>+9.3f} | {row['avg_mfe_r']:>9.3f} | {row['avg_mae_r']:>9.3f}"
        )

    lines.extend(
        [
            "",
            f"=== {hdr}5. R-MULTIPLE DISTRIBUTION ===",
            f"{'Bucket':<18} | {'Count':>5} | {'Pct':>7}",
            "-" * 36,
        ]
    )
    for row in diag["r_distribution"]:
        lines.append(f"{row['bucket']:<18} | {row['count']:>5} | {row['pct_of_total']:>6.2f}%")

    return "\n".join(lines)


def _compute_portfolio_equity_stats(
    trades: list[dict[str, Any]],
    *,
    num_symbols: int,
    starting_equity: float,
) -> tuple[float, float, float]:
    """Compute equal-weighted portfolio ending equity, net return %, and max drawdown %."""
    if num_symbols <= 0:
        return starting_equity, 0.0, 0.0
    total_net_pnl = sum(float(t["realized_pnl"]) for t in trades)
    avg_pnl = total_net_pnl / num_symbols
    ending_eq = round(starting_equity + avg_pnl, 2)
    net_ret_pct = round((avg_pnl / starting_equity) * 100.0, 2)

    ordered = sorted(trades, key=lambda t: str(t.get("exit_date") or ""))
    eq = float(starting_equity)
    peak = eq
    max_dd = 0.0
    for tr in ordered:
        eq += float(tr["realized_pnl"]) / num_symbols
        peak = max(peak, eq)
        if peak > 0.0:
            max_dd = max(max_dd, ((peak - eq) / peak) * 100.0)
    return ending_eq, net_ret_pct, round(max_dd, 2)


def run_walk_forward_backtest(
    *,
    symbols: list[str],
    years: int = 2,
    train_days: int = 180,
    test_days: int = 90,
    starting_equity: float = 10_000.0,
    synthetic: bool = False,
    diagnostic: bool = False,
    variant: AblationVariant = "A0_BASELINE",
    _captured_entries: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run strictly out-of-sample rolling walk-forward backtest across symbols."""
    all_trades: list[dict[str, Any]] = []
    windows_summary: list[dict[str, Any]] = []
    active_symbols = 0

    for raw_sym in symbols:
        sym = raw_sym.strip().upper()
        if not sym:
            continue
        market = "CRYPTO" if ("-USD" in sym or sym.endswith("USDT")) else "US"
        candles = (
            _generate_synthetic_candles(sym, total_bars=max(420, years * 252))
            if synthetic
            else _download_yfinance_candles(sym, years)
        )
        if len(candles) < train_days + 30:
            continue

        active_symbols += 1
        sym_equity = float(starting_equity)
        start_idx = max(95, train_days)
        win_idx = 0
        while start_idx < len(candles) - 5:
            end_idx = min(len(candles), start_idx + test_days)
            win_trades: list[dict[str, Any]] = []
            t = start_idx
            while t < end_idx - 1:
                history = candles[: t + 1]
                regime_info = evaluate_macro_regime(market, history)
                allow_longs = bool(regime_info.get("allow_longs"))

                if allow_longs:
                    plan = evaluate_ema_pullback(sym, market, history)
                    side: Literal["LONG", "SHORT"] = "LONG"
                    risk_pct = 0.01
                else:
                    plan = evaluate_ema_pullback_short(sym, market, history)
                    side = "SHORT"
                    risk_pct = 0.005

                if plan is None:
                    t += 1
                    continue

                entry_low = float(plan["entry_low"])
                entry_high = float(plan["entry_high"])
                sl = float(plan["stop_loss"])
                tp = float(plan["target_price"])

                fill_info = find_realistic_entry_fill(
                    signal_idx=t,
                    side=side,
                    entry_low=entry_low,
                    entry_high=entry_high,
                    stop_loss=sl,
                    candles=candles,
                )
                if fill_info is None:
                    t += 1
                    continue

                entry_idx, raw_entry = fill_info
                sizing = calculate_position_size(
                    equity=sym_equity,
                    entry_price=raw_entry,
                    stop_loss=sl,
                    risk_pct=risk_pct,
                    max_position_pct=0.20,
                    asset_class=market,
                )
                qty = float(sizing["quantity"])
                if qty <= 0.0:
                    t += 1
                    continue

                entry_costs = apply_execution_costs(
                    price=raw_entry,
                    side="BUY" if side == "LONG" else "SELL",
                    asset_class=market,
                    quantity=qty,
                )
                fill_entry = float(entry_costs["fill_price"])
                entry_fee = float(entry_costs["fee_usd"])
                entry_slip = float(entry_costs["slippage_usd"])

                if _captured_entries is not None:
                    _captured_entries.append(
                        {
                            "symbol": sym,
                            "market": market,
                            "side": side,
                            "window": win_idx,
                            "entry_idx": entry_idx,
                            "raw_entry": raw_entry,
                            "fill_entry": fill_entry,
                            "entry_fee": entry_fee,
                            "entry_slip": entry_slip,
                            "sl": sl,
                            "tp": tp,
                            "qty": qty,
                            "candles": candles,
                        }
                    )

                trade_rec, exit_idx = simulate_trade_with_variant(
                    symbol=sym,
                    market=market,
                    side=side,
                    window=win_idx,
                    entry_idx=entry_idx,
                    raw_entry=raw_entry,
                    fill_entry=fill_entry,
                    entry_fee=entry_fee,
                    entry_slip=entry_slip,
                    sl=sl,
                    tp=tp,
                    qty=qty,
                    candles=candles,
                    variant=variant,
                )
                sym_equity += float(trade_rec["realized_pnl"])
                win_trades.append(trade_rec)
                all_trades.append(trade_rec)
                t = exit_idx + 1

            windows_summary.append(
                {
                    "symbol": sym,
                    "window": win_idx,
                    "trades": len(win_trades),
                    "net_pnl": round(sum(tr["realized_pnl"] for tr in win_trades), 2),
                }
            )
            win_idx += 1
            start_idx = end_idx

    total = len(all_trades)
    wins = [t for t in all_trades if t["realized_pnl"] > 0]
    losses = [t for t in all_trades if t["realized_pnl"] <= 0]
    gross_profit = sum(t["realized_pnl"] for t in wins)
    gross_loss = abs(sum(t["realized_pnl"] for t in losses))
    profit_factor = round(gross_profit / gross_loss, 3) if gross_loss > 0 else (round(gross_profit, 3) if gross_profit > 0 else 0.0)
    win_rate = round((len(wins) / total) * 100.0, 2) if total > 0 else 0.0
    expectancy_r = round(sum(t["realized_r"] for t in all_trades) / total, 3) if total > 0 else 0.0
    ending_equity, net_return_pct, max_drawdown_pct = _compute_portfolio_equity_stats(
        all_trades,
        num_symbols=active_symbols,
        starting_equity=starting_equity,
    )

    report: dict[str, Any] = {
        "symbols": [s.strip().upper() for s in symbols if s.strip()],
        "years": years,
        "train_days": train_days,
        "test_days": test_days,
        "total_trades": total,
        "long_trades": sum(1 for t in all_trades if t["side"] == "LONG"),
        "short_trades": sum(1 for t in all_trades if t["side"] == "SHORT"),
        "win_rate_pct": win_rate,
        "profit_factor": profit_factor,
        "expectancy_r": expectancy_r,
        "max_drawdown_pct": max_drawdown_pct,
        "net_return_pct": net_return_pct,
        "ending_equity": ending_equity,
        "windows": windows_summary,
    }
    if diagnostic:
        report["diagnostic"] = build_diagnostic_report(
            all_trades,
            unsettled_dropped_trades=0,
        )
    return report


def run_exit_ablation(
    *,
    symbols: list[str],
    years: int = 2,
    train_days: int = 180,
    test_days: int = 90,
    starting_equity: float = 10_000.0,
    synthetic: bool = False,
) -> dict[str, Any]:
    """Run controlled 5-variant exit-rule ablation on identical filled entry signals."""
    captured_entries: list[dict[str, Any]] = []
    baseline_report = run_walk_forward_backtest(
        symbols=symbols,
        years=years,
        train_days=train_days,
        test_days=test_days,
        starting_equity=starting_equity,
        synthetic=synthetic,
        diagnostic=True,
        variant="A0_BASELINE",
        _captured_entries=captured_entries,
    )

    num_symbols = max(1, len({e["symbol"] for e in captured_entries}))
    variants_out: dict[str, Any] = {
        "A0_BASELINE": {
            "diagnostic": baseline_report["diagnostic"],
            "max_drawdown_pct": baseline_report["max_drawdown_pct"],
            "net_return_pct": baseline_report["net_return_pct"],
            "ending_equity": baseline_report["ending_equity"],
        }
    }

    for var in ABLATION_VARIANTS[1:]:
        var_trades: list[dict[str, Any]] = []
        for entry in captured_entries:
            tr, _ = simulate_trade_with_variant(
                symbol=entry["symbol"],
                market=entry["market"],
                side=entry["side"],
                window=entry["window"],
                entry_idx=entry["entry_idx"],
                raw_entry=entry["raw_entry"],
                fill_entry=entry["fill_entry"],
                entry_fee=entry["entry_fee"],
                entry_slip=entry["entry_slip"],
                sl=entry["sl"],
                tp=entry["tp"],
                qty=entry["qty"],
                candles=entry["candles"],
                variant=var,
            )
            var_trades.append(tr)
        ending_eq, net_ret_pct, max_dd_pct = _compute_portfolio_equity_stats(
            var_trades,
            num_symbols=num_symbols,
            starting_equity=starting_equity,
        )
        variants_out[var] = {
            "diagnostic": build_diagnostic_report(var_trades, unsettled_dropped_trades=0),
            "max_drawdown_pct": max_dd_pct,
            "net_return_pct": net_ret_pct,
            "ending_equity": ending_eq,
        }

    comparison_rows: list[dict[str, Any]] = []
    for var in ABLATION_VARIANTS:
        v_data = variants_out[var]
        s = v_data["diagnostic"]["overall_summary"]
        comparison_rows.append(
            {
                "variant": var,
                "trades": s["total_trades"],
                "true_win_rate_pct": s["true_win_rate_pct"],
                "breakeven_rate_pct": s["breakeven_rate_pct"],
                "loss_rate_pct": s["loss_rate_pct"],
                "profit_factor_net": s["profit_factor_net"],
                "expectancy_r": s["expectancy_r"],
                "avg_win_r": s["avg_win_r"],
                "avg_loss_r": s["avg_loss_r"],
                "max_drawdown_pct": v_data["max_drawdown_pct"],
                "net_return_pct": v_data["net_return_pct"],
            }
        )

    best_row = max(
        comparison_rows,
        key=lambda r: (r["expectancy_r"], r["profit_factor_net"]),
    )

    return {
        "symbols": baseline_report["symbols"],
        "years": years,
        "best_variant": best_row["variant"],
        "comparison": comparison_rows,
        "variants": variants_out,
    }


def format_ablation_table(ablation: dict[str, Any]) -> str:
    """Format side-by-side 5-variant exit-rule ablation comparison table."""
    lines: list[str] = [
        "",
        "=== EXIT-RULE ABLATION COMPARISON (IDENTICAL ENTRY SIGNALS) ===",
        f"{'Variant':<14} | {'Trades':>6} | {'TrueWR%':>7} | {'BE%':>6} | {'Loss%':>6} | {'PF(Net)':>7} | {'Exp(R)':>8} | {'AvgWinR':>8} | {'AvgLossR':>8} | {'MaxDD%':>7} | {'NetRet%':>8}",
        "-" * 112,
    ]
    for r in ablation["comparison"]:
        lines.append(
            f"{r['variant']:<14} | {r['trades']:>6} | {r['true_win_rate_pct']:>6.2f}% | {r['breakeven_rate_pct']:>5.1f}% | "
            f"{r['loss_rate_pct']:>5.1f}% | {r['profit_factor_net']:>7.3f} | {r['expectancy_r']:>+8.3f} | "
            f"{r['avg_win_r']:>+8.3f} | {r['avg_loss_r']:>+8.3f} | {r['max_drawdown_pct']:>6.2f}% | {r['net_return_pct']:>+7.2f}%"
        )
    lines.append(f"Best Variant (by Exp(R), PF): {ablation['best_variant']}")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Kairo Walk-Forward Out-of-Sample Backtester")
    parser.add_argument("--symbols", default="SPY,QQQ,NVDA,AAPL,MSFT,BTC-USD,ETH-USD")
    parser.add_argument("--years", type=int, default=2)
    parser.add_argument("--train-days", type=int, default=180)
    parser.add_argument("--test-days", type=int, default=90)
    parser.add_argument("--output-json", default="")
    parser.add_argument("--synthetic", action="store_true")
    parser.add_argument("--diagnostic", action="store_true")
    parser.add_argument(
        "--diagnostic-json",
        default=str(Path(__file__).resolve().parent / "output" / "diagnostic_v051.json"),
    )
    parser.add_argument("--ablation", action="store_true")
    parser.add_argument(
        "--ablation-json",
        default=str(Path(__file__).resolve().parent / "output" / "ablation_v051_clean.json"),
    )
    args = parser.parse_args()

    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]

    if args.ablation:
        ablation = run_exit_ablation(
            symbols=symbols,
            years=args.years,
            train_days=args.train_days,
            test_days=args.test_days,
            synthetic=args.synthetic,
        )
        print(format_diagnostic_tables(ablation["variants"]["A0_BASELINE"]["diagnostic"], title_prefix="[A0_BASELINE]"))
        print(format_ablation_table(ablation))
        best_var = ablation["best_variant"]
        print(format_diagnostic_tables(ablation["variants"][best_var]["diagnostic"], title_prefix=f"[{best_var}]"))
        out_path = Path(args.ablation_json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(ablation, indent=2), encoding="utf-8")
        print(f"\nSaved ablation JSON report to {out_path}")
        return

    report = run_walk_forward_backtest(
        symbols=symbols,
        years=args.years,
        train_days=args.train_days,
        test_days=args.test_days,
        synthetic=args.synthetic,
        diagnostic=args.diagnostic,
    )

    print("=== Kairo Walk-Forward Backtest (Out-of-Sample) ===")
    print(f"Symbols:        {', '.join(report['symbols'])}")
    print(f"Total Trades:   {report['total_trades']} (LONG={report['long_trades']}, SHORT={report['short_trades']})")
    print(f"Win Rate:       {report['win_rate_pct']:.2f}%")
    print(f"Profit Factor:  {report['profit_factor']:.3f}")
    print(f"Expectancy (R): {report['expectancy_r']:+.3f}R")
    print(f"Max Drawdown:   {report['max_drawdown_pct']:.2f}%")
    print(f"Net Return:     {report['net_return_pct']:+.2f}% (Ending Equity: ${report['ending_equity']:.2f})")

    if args.diagnostic and "diagnostic" in report:
        print(format_diagnostic_tables(report["diagnostic"]))
        diag_path = Path(args.diagnostic_json)
        diag_path.parent.mkdir(parents=True, exist_ok=True)
        diag_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"\nSaved diagnostic JSON report to {diag_path}")

    if args.output_json:
        out_path = Path(args.output_json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"Saved JSON report to {out_path}")


if __name__ == "__main__":
    main()
