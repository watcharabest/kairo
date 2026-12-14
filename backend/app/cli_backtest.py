from __future__ import annotations

import argparse
from typing import Literal

from app.engine.backtest import run_backtest
from app.services.market_data import (
    fetch_crypto_candles,
    fetch_us_candles,
)
from app.services.skill_loader import build_default_skill_registry


def _fetch_for_backtest(
    symbol: str,
    market: Literal["US", "CRYPTO"],
    period: str,
    use_regime_gate: bool,
) -> tuple[list[dict], list[dict] | None]:
    if market == "US":
        candles = fetch_us_candles(symbol, period=period, interval="1d")
        bench = fetch_us_candles("SPY", period=period, interval="1d") if use_regime_gate else None
        return candles, bench

    candles = fetch_crypto_candles(symbol, interval="4h", limit=500)
    bench = fetch_crypto_candles("BTCUSDT", interval="1d", limit=365) if use_regime_gate else None
    return candles, bench


def main() -> None:
    parser = argparse.ArgumentParser(description="Kairo Phase-2 Zero-Look-Ahead Rule Backtester")
    parser.add_argument("--symbol", required=True, help="Ticker symbol (e.g. NVDA, BTCUSDT)")
    parser.add_argument("--market", required=True, choices=["US", "CRYPTO"], help="Market type")
    parser.add_argument("--period", default="2y", help="US yfinance history period (default: 2y)")
    parser.add_argument("--no-regime-gate", action="store_true", help="Disable SPY/BTC macro regime filter")
    parser.add_argument("--capital", type=float, default=10_000.0, help="Initial capital (default: 10000)")
    parser.add_argument("--strategy-id", default="ema_pullback", help="Registered skill_id (default: ema_pullback)")
    args = parser.parse_args()

    registry = build_default_skill_registry()
    skill = registry.get(args.strategy_id)

    use_regime = not args.no_regime_gate
    candles, bench = _fetch_for_backtest(args.symbol, args.market, args.period, use_regime)
    result = run_backtest(
        symbol=args.symbol,
        market=args.market,
        candles=candles,
        benchmark_candles=bench,
        initial_capital=args.capital,
        strategy_skill=skill,
    )

    print(f"=== Kairo Backtest: {result['symbol']} ({result['market']}) | Skill: {skill.metadata.skill_id} ===")
    print(f"Bars loaded     : {len(candles)} | Regime Gate: {'ON' if use_regime else 'OFF'}")
    print(f"Trades          : {result['total_trades']} (Wins: {result['wins']}, Losses: {result['losses']}, Skipped Gaps: {result['skipped_gaps']})")
    print(f"Win Rate        : {result['win_rate_pct']:.2f}%")
    print(f"Profit Factor   : {result['profit_factor']:.2f}")
    print(f"Expectancy (R)  : {result['expectancy_r']:+.3f}R")
    print(f"Total Return    : {result['total_return_pct']:+.2f}%  (Buy & Hold: {result['buy_and_hold_return_pct']:+.2f}%)")
    print(f"Max Drawdown    : {result['max_drawdown_pct']:.2f}%")


if __name__ == "__main__":
    main()
