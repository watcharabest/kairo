from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Literal

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.engine.position_sizer import (  # noqa: E402
    apply_execution_costs,
    calculate_position_size,
)
from app.engine.regime_gate import evaluate_macro_regime  # noqa: E402
from app.engine.rules.ema_pullback import (  # noqa: E402
    compute_atr,
    compute_ema,
    evaluate_ema_pullback,
    evaluate_ema_pullback_short,
)
from scripts.walk_forward_backtest import (  # noqa: E402
    AblationVariant,
    _compute_portfolio_equity_stats,
    _download_yfinance_candles,
    _generate_synthetic_candles,
    build_diagnostic_report,
    find_realistic_entry_fill,
    simulate_trade_with_variant,
)

HypothesisId = Literal[
    "H0_BASELINE",
    "H1_TREND_REGIME",
    "H2_PULLBACK_BREAKOUT",
    "H3_PROX_BULL_OPEN",
    "H4_TIME_STOP_CAL",
    "H5_REGIME_PLUS_BREAKOUT",
]

HYPOTHESES: tuple[HypothesisId, ...] = (
    "H0_BASELINE",
    "H1_TREND_REGIME",
    "H2_PULLBACK_BREAKOUT",
    "H3_PROX_BULL_OPEN",
    "H4_TIME_STOP_CAL",
    "H5_REGIME_PLUS_BREAKOUT",
)

EXIT_VARIANTS: tuple[AblationVariant, ...] = (
    "A0_BASELINE",
    "A3_PARTIAL_1R",
    "A4_TRAIL_1R",
)


def compute_adx(candles: list[dict[str, Any]], period: int = 14) -> float | None:
    """Compute Wilder's ADX(period) for the latest bar."""
    if period <= 0 or len(candles) < period * 2 + 1:
        return None
    trs: list[float] = []
    plus_dms: list[float] = []
    minus_dms: list[float] = []
    for i in range(1, len(candles)):
        h = float(candles[i]["high"])
        l = float(candles[i]["low"])
        pc = float(candles[i - 1]["close"])
        ph = float(candles[i - 1]["high"])
        pl = float(candles[i - 1]["low"])
        tr = max(h - l, abs(h - pc), abs(l - pc))
        up = h - ph
        dn = pl - l
        pdm = up if (up > dn and up > 0.0) else 0.0
        mdm = dn if (dn > up and dn > 0.0) else 0.0
        trs.append(tr)
        plus_dms.append(pdm)
        minus_dms.append(mdm)

    atr = sum(trs[:period]) / period
    pdm_s = sum(plus_dms[:period]) / period
    mdm_s = sum(minus_dms[:period]) / period
    dxs: list[float] = []
    for i in range(period, len(trs)):
        atr = (atr * (period - 1) + trs[i]) / period
        pdm_s = (pdm_s * (period - 1) + plus_dms[i]) / period
        mdm_s = (mdm_s * (period - 1) + minus_dms[i]) / period
        if atr > 0.0:
            pdi = 100.0 * pdm_s / atr
            mdi = 100.0 * mdm_s / atr
            dx = 100.0 * abs(pdi - mdi) / (pdi + mdi) if (pdi + mdi) > 0.0 else 0.0
            dxs.append(dx)

    if len(dxs) < period:
        return None
    adx = sum(dxs[:period]) / period
    for dx in dxs[period:]:
        adx = (adx * (period - 1) + dx) / period
    return adx


def _find_stop_buy_fill(
    *,
    signal_idx: int,
    trigger_price: float,
    atr14: float,
    candles: list[dict[str, Any]],
    max_wait_bars: int = 3,
) -> tuple[int, float] | None:
    """Fill a LONG stop-buy breakout order within [signal_idx+1, signal_idx+max_wait_bars]."""
    last_allowed = min(len(candles) - 2, signal_idx + max_wait_bars)
    for f in range(signal_idx + 1, last_allowed + 1):
        bar = candles[f]
        bar_open = float(bar["open"])
        bar_high = float(bar["high"])
        bar_low = float(bar["low"])
        if bar_high < bar_low or bar_open <= 0.0:
            continue
        if bar_open >= trigger_price:
            if (bar_open - trigger_price) > 1.0 * atr14:
                return None
            return f, bar_open
        if bar_high >= trigger_price:
            return f, trigger_price
    return None


def _evaluate_long_hypothesis(
    *,
    hypothesis: HypothesisId,
    sym: str,
    market: str,
    t: int,
    candles: list[dict[str, Any]],
) -> tuple[int, float, float, float] | None:
    """Return (entry_idx, raw_entry, sl, tp) for a LONG hypothesis, or None."""
    history = candles[: t + 1]
    plan = evaluate_ema_pullback(sym, market, history)
    if plan is None:
        return None

    if hypothesis in ("H0_BASELINE", "H4_TIME_STOP_CAL"):
        sl = float(plan["stop_loss"])
        tp = float(plan["target_price"])
        fill = find_realistic_entry_fill(
            signal_idx=t,
            side="LONG",
            entry_low=float(plan["entry_low"]),
            entry_high=float(plan["entry_high"]),
            stop_loss=sl,
            candles=candles,
        )
        if fill is None:
            return None
        return fill[0], fill[1], sl, tp

    closes = [float(c["close"]) for c in history]
    lows = [float(c["low"]) for c in history]
    ema20_s = compute_ema(closes, 20)
    ema50_s = compute_ema(closes, 50)
    atr14 = compute_atr(history, 14)
    if not ema20_s or not ema50_s or atr14 is None or atr14 <= 0.0:
        return None

    ema20 = ema20_s[-1]
    ema50 = ema50_s[-1]
    close = closes[-1]
    decimals = 4 if close < 10.0 else 2

    if hypothesis in ("H1_TREND_REGIME", "H5_REGIME_PLUS_BREAKOUT"):
        spread_atr = (ema20 - ema50) / atr14
        adx14 = compute_adx(history, 14)
        ema50_rising = len(ema50_s) >= 11 and ema50 > ema50_s[-11]
        if spread_atr < 0.75 or adx14 is None or adx14 < 18.0 or not ema50_rising:
            return None

        if hypothesis == "H1_TREND_REGIME":
            sl = float(plan["stop_loss"])
            tp = float(plan["target_price"])
            fill = find_realistic_entry_fill(
                signal_idx=t,
                side="LONG",
                entry_low=float(plan["entry_low"]),
                entry_high=float(plan["entry_high"]),
                stop_loss=sl,
                candles=candles,
            )
            if fill is None:
                return None
            return fill[0], fill[1], sl, tp

    if hypothesis in ("H2_PULLBACK_BREAKOUT", "H5_REGIME_PLUS_BREAKOUT"):
        sig_bar = candles[t]
        if float(sig_bar["low"]) > ema20 + 0.5 * atr14:
            return None
        trigger = float(sig_bar["high"])
        fill = _find_stop_buy_fill(
            signal_idx=t,
            trigger_price=trigger,
            atr14=atr14,
            candles=candles,
        )
        if fill is None:
            return None
        entry_idx, raw_entry = fill
        swing_low_10 = min(lows[-10:])
        sl = round(min(swing_low_10, raw_entry - 1.5 * atr14), decimals)
        if raw_entry <= sl:
            return None
        tp = round(raw_entry + 2.5 * (raw_entry - sl), decimals)
        return entry_idx, raw_entry, sl, tp

    # H3_PROX_BULL_OPEN
    sig_bar = candles[t]
    dist20_atr = (close - ema20) / atr14
    if not (0.0 < dist20_atr <= 0.75):
        return None
    if close <= float(sig_bar["open"]):
        return None
    if t + 1 >= len(candles) - 1:
        return None
    next_open = float(candles[t + 1]["open"])
    sl = float(plan["stop_loss"])
    if next_open <= sl or next_open > close + 1.0 * atr14:
        return None
    tp = round(next_open + 2.5 * (next_open - sl), decimals)
    return t + 1, next_open, sl, tp


def run_hypothesis(
    *,
    hypothesis: HypothesisId,
    variant: AblationVariant,
    candles_by_symbol: dict[str, list[dict[str, Any]]],
    train_days: int = 180,
    test_days: int = 90,
    starting_equity: float = 10_000.0,
) -> dict[str, Any]:
    all_trades: list[dict[str, Any]] = []
    active_symbols = 0

    for sym, candles in candles_by_symbol.items():
        if len(candles) < train_days + 30:
            continue
        active_symbols += 1
        market = "CRYPTO" if ("-USD" in sym or sym.endswith("USDT")) else "US"
        max_hold_override = (
            (240.0 if market == "CRYPTO" else 336.0)
            if hypothesis == "H4_TIME_STOP_CAL"
            else None
        )
        sym_equity = float(starting_equity)
        start_idx = max(95, train_days)

        while start_idx < len(candles) - 5:
            end_idx = min(len(candles), start_idx + test_days)
            t = start_idx
            while t < end_idx - 1:
                history = candles[: t + 1]
                regime_info = evaluate_macro_regime(market, history)
                allow_longs = bool(regime_info.get("allow_longs"))

                if allow_longs:
                    side: Literal["LONG", "SHORT"] = "LONG"
                    risk_pct = 0.01
                    res = _evaluate_long_hypothesis(
                        hypothesis=hypothesis,
                        sym=sym,
                        market=market,
                        t=t,
                        candles=candles,
                    )
                    if res is None:
                        t += 1
                        continue
                    entry_idx, raw_entry, sl, tp = res
                else:
                    side = "SHORT"
                    risk_pct = 0.005
                    plan = evaluate_ema_pullback_short(sym, market, history)
                    if plan is None:
                        t += 1
                        continue
                    sl = float(plan["stop_loss"])
                    tp = float(plan["target_price"])
                    fill = find_realistic_entry_fill(
                        signal_idx=t,
                        side="SHORT",
                        entry_low=float(plan["entry_low"]),
                        entry_high=float(plan["entry_high"]),
                        stop_loss=sl,
                        candles=candles,
                    )
                    if fill is None:
                        t += 1
                        continue
                    entry_idx, raw_entry = fill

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
                trade_rec, exit_idx = simulate_trade_with_variant(
                    symbol=sym,
                    market=market,
                    side=side,
                    window=0,
                    entry_idx=entry_idx,
                    raw_entry=raw_entry,
                    fill_entry=float(entry_costs["fill_price"]),
                    entry_fee=float(entry_costs["fee_usd"]),
                    entry_slip=float(entry_costs["slippage_usd"]),
                    sl=sl,
                    tp=tp,
                    qty=qty,
                    candles=candles,
                    variant=variant,
                    max_hold_hours_override=max_hold_override,
                )
                sym_equity += float(trade_rec["realized_pnl"])
                all_trades.append(trade_rec)
                t = exit_idx + 1

            start_idx = end_idx

    diag = build_diagnostic_report(all_trades, unsettled_dropped_trades=0)
    _, net_ret_pct, max_dd_pct = _compute_portfolio_equity_stats(
        all_trades,
        num_symbols=active_symbols,
        starting_equity=starting_equity,
    )
    overall = diag["overall_summary"]
    by_side = diag["by_side"]
    ts_row = next(
        (r for r in diag["by_exit_reason"] if r["exit_reason"] == "TIME_STOP"),
        {"pct_of_total": 0.0},
    )
    sl_row = next(
        (r for r in diag["by_exit_reason"] if r["exit_reason"] == "SL"),
        {"pct_of_total": 0.0},
    )

    return {
        "hypothesis": hypothesis,
        "variant": variant,
        "trades": overall["total_trades"],
        "long_trades": by_side["LONG"]["trades"],
        "short_trades": by_side["SHORT"]["trades"],
        "long_pf": by_side["LONG"]["profit_factor"],
        "short_pf": by_side["SHORT"]["profit_factor"],
        "overall_pf": overall["profit_factor_net"],
        "expectancy_r": overall["expectancy_r"],
        "long_exp_r": by_side["LONG"]["expectancy_r"],
        "short_exp_r": by_side["SHORT"]["expectancy_r"],
        "max_drawdown_pct": max_dd_pct,
        "net_return_pct": net_ret_pct,
        "time_stop_pct": ts_row["pct_of_total"],
        "sl_pct": sl_row["pct_of_total"],
        "by_symbol": diag["by_symbol"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Kairo Task 11.2B LONG Entry Calibration")
    parser.add_argument("--symbols", default="SPY,NVDA,BTC-USD")
    parser.add_argument("--years", type=int, default=2)
    parser.add_argument("--synthetic", action="store_true")
    parser.add_argument(
        "--output-json",
        default=str(Path(__file__).resolve().parent / "output" / "long_calibration_v051.json"),
    )
    args = parser.parse_args()

    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    candles_by_symbol: dict[str, list[dict[str, Any]]] = {}
    for sym in symbols:
        candles = (
            _generate_synthetic_candles(sym, total_bars=max(420, args.years * 252))
            if args.synthetic
            else _download_yfinance_candles(sym, args.years)
        )
        if not candles:
            raise RuntimeError(f"Failed to load candles for {sym}")
        candles_by_symbol[sym] = candles

    results: list[dict[str, Any]] = []
    for hyp in HYPOTHESES:
        for var in EXIT_VARIANTS:
            results.append(
                run_hypothesis(
                    hypothesis=hyp,
                    variant=var,
                    candles_by_symbol=candles_by_symbol,
                )
            )

    print("")
    print("=== TASK 11.2B: LONG ENTRY & TIME_STOP CALIBRATION (OOS WALK-FORWARD) ===")
    hdr = (
        f"{'Hypothesis':<23} | {'Exit':<13} | {'Trd':>3} | {'L':>2}/{'S':>2} | "
        f"{'L_PF':>5} | {'S_PF':>5} | {'AllPF':>5} | {'Exp(R)':>7} | {'L_Exp':>6} | "
        f"{'MaxDD%':>6} | {'NetRet%':>7} | {'TS%':>5} | {'SL%':>5}"
    )
    print(hdr)
    print("-" * len(hdr))
    for r in results:
        print(
            f"{r['hypothesis']:<23} | {r['variant']:<13} | {r['trades']:>3} | "
            f"{r['long_trades']:>2}/{r['short_trades']:>2} | {r['long_pf']:>5.3f} | "
            f"{r['short_pf']:>5.3f} | {r['overall_pf']:>5.3f} | {r['expectancy_r']:>+7.3f} | "
            f"{r['long_exp_r']:>+6.3f} | {r['max_drawdown_pct']:>5.2f}% | "
            f"{r['net_return_pct']:>+6.2f}% | {r['time_stop_pct']:>4.1f}% | {r['sl_pct']:>4.1f}%"
        )

    out_path = Path(args.output_json)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({"symbols": symbols, "years": args.years, "results": results}, indent=2), encoding="utf-8")
    print(f"\nSaved calibration JSON to {out_path}")


if __name__ == "__main__":
    main()
