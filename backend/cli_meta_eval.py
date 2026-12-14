from __future__ import annotations

import argparse
from pathlib import Path
import sys

# Allow direct execution via `python cli_meta_eval.py` from backend/
_BACKEND_DIR = Path(__file__).resolve().parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.engine.meta_labeling import (
    MetaLabelingModel,
    WalkForwardEvalReport,
    build_meta_dataset,
    build_pooled_meta_dataset,
    generate_synthetic_meta_candles,
)
from app.services.market_data import (
    DEFAULT_CRYPTO_WATCHLIST,
    DEFAULT_US_WATCHLIST,
    fetch_crypto_candles,
    fetch_us_candles,
)


def _format_report_table(
    label: str,
    report: WalkForwardEvalReport,
) -> str:
    base = report.base_test_metrics
    filt = report.meta_filtered_test_metrics
    auc_str = f"{report.roc_auc:.4f}" if report.roc_auc is not None else "N/A"
    top_feats = list(report.feature_importances.items())[:3]
    feat_str = (
        ", ".join(f"{name}={val * 100:.1f}%" for name, val in top_feats)
        if top_feats
        else "N/A"
    )

    lines = [
        f"=== Kairo Phase 4 Walk-Forward Meta-Labeling Eval ({label}) ===",
        (
            f"Signals: {report.total_signals} | Purged Train: {report.train_size} | "
            f"OOS Test: {report.test_size} | Threshold: {report.threshold:.2f} | ROC-AUC: {auc_str}"
        ),
        "",
        f"{'Metric':<18} | {'Base Rule (OOS)':>18} | {'+ LightGBM Filter':>18}",
        "-" * 60,
        f"{'Trades':<18} | {base.trades:>18d} | {filt.trades:>18d}",
        f"{'Win Rate':<18} | {base.win_rate * 100:>17.2f}% | {filt.win_rate * 100:>17.2f}%",
        f"{'Total R':<18} | {base.total_r:>+17.3f}R | {filt.total_r:>+17.3f}R",
        f"{'Avg R / Trade':<18} | {base.avg_r:>+17.3f}R | {filt.avg_r:>+17.3f}R",
        f"{'Max DD (R)':<18} | {base.max_drawdown_r:>17.3f}R | {filt.max_drawdown_r:>17.3f}R",
        "-" * 60,
        f"Top 3 Features: {feat_str}",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Kairo Phase-4 Walk-Forward LightGBM Meta-Labeling Evaluator"
    )
    parser.add_argument(
        "--synthetic",
        action="store_true",
        help="Use deterministic offline multi-regime synthetic OHLCV dataset",
    )
    parser.add_argument(
        "--symbol",
        default="AAPL",
        help="Live symbol when --synthetic is not set (default: AAPL)",
    )
    parser.add_argument(
        "--asset-class",
        default="US_EQUITY",
        choices=["US_EQUITY", "US", "CRYPTO"],
        help="Asset class for live fetch (default: US_EQUITY)",
    )
    parser.add_argument(
        "--period",
        default="2y",
        help="yfinance history period for US equities (default: 2y)",
    )
    parser.add_argument(
        "--pooled",
        action="store_true",
        help="Pool training/eval signals across the entire default US/Crypto watchlist",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=0.55,
        help="Meta-filter probability threshold (default: 0.55)",
    )
    args = parser.parse_args()

    use_synthetic = args.synthetic or (
        not args.pooled
        and "--symbol" not in sys.argv
        and "--asset-class" not in sys.argv
    )

    if use_synthetic:
        candles = generate_synthetic_meta_candles()
        symbol = "SYNTH"
        market = "US"
        label = f"SYNTHETIC ({len(candles)} bars)"
        samples = build_meta_dataset(candles, symbol=symbol, market=market)
    elif args.pooled:
        market = "CRYPTO" if args.asset_class.upper() == "CRYPTO" else "US"
        watchlist = DEFAULT_CRYPTO_WATCHLIST if market == "CRYPTO" else DEFAULT_US_WATCHLIST
        universe = {}
        for sym in watchlist:
            c = (
                fetch_crypto_candles(sym, interval="4h", limit=1000)
                if market == "CRYPTO"
                else fetch_us_candles(sym, period=args.period, interval="1d")
            )
            if c:
                universe[sym] = c
        samples = build_pooled_meta_dataset(universe, market=market)
        label = f"POOLED {market} ({len(universe)} tickers)"
    else:
        symbol = args.symbol.upper().strip()
        market = "CRYPTO" if args.asset_class.upper() == "CRYPTO" else "US"
        candles = (
            fetch_crypto_candles(symbol, interval="4h", limit=1000)
            if market == "CRYPTO"
            else fetch_us_candles(symbol, period=args.period, interval="1d")
        )
        label = f"{symbol} ({market}, {len(candles)} bars)"
        samples = build_meta_dataset(candles, symbol=symbol, market=market)

    model = MetaLabelingModel(threshold=args.threshold)
    report = model.fit_and_evaluate(samples, threshold=args.threshold)
    print(_format_report_table(label, report))


if __name__ == "__main__":
    main()
