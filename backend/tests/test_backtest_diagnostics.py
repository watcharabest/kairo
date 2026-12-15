from __future__ import annotations

from scripts.walk_forward_backtest import (
    R_BUCKETS,
    bucket_r_multiple,
    build_diagnostic_report,
    classify_diagnostic_exit_reason,
    compute_trade_excursions,
    format_diagnostic_tables,
    run_walk_forward_backtest,
)


def test_compute_trade_excursions_long_and_short() -> None:
    candles_long = [
        {"timestamp": "2025-01-02", "high": 108.0, "low": 98.0},
        {"timestamp": "2025-01-03", "high": 115.0, "low": 95.0},
        {"timestamp": "2025-01-04", "high": 130.0, "low": 80.0},  # after trigger
    ]
    mfe_l, mae_l, bars_l = compute_trade_excursions(
        entry_price=100.0,
        initial_stop_loss=90.0,
        side="LONG",
        candles=candles_long,
        trigger_timestamp="2025-01-03",
    )
    assert mfe_l == 1.5
    assert mae_l == 0.5
    assert bars_l == 2

    candles_short = [
        {"timestamp": "2025-02-02", "high": 104.0, "low": 88.0},
        {"timestamp": "2025-02-03", "high": 106.0, "low": 85.0},
    ]
    mfe_s, mae_s, bars_s = compute_trade_excursions(
        entry_price=100.0,
        initial_stop_loss=110.0,
        side="SHORT",
        candles=candles_short,
        trigger_timestamp="2025-02-03",
    )
    assert mfe_s == 1.5
    assert mae_s == 0.6
    assert bars_s == 2


def test_classify_diagnostic_exit_reason() -> None:
    assert classify_diagnostic_exit_reason("TP_HIT", False) == "TP"
    assert classify_diagnostic_exit_reason("SL_HIT", False) == "SL"
    assert classify_diagnostic_exit_reason("SL_HIT", True) == "BREAKEVEN"
    assert classify_diagnostic_exit_reason("TIME_STOP", False) == "TIME_STOP"
    assert classify_diagnostic_exit_reason(None, False) == "END_OF_DATA"


def test_bucket_r_multiple_all_buckets() -> None:
    assert bucket_r_multiple(-1.25) == "< -1.2R"
    assert bucket_r_multiple(-1.2) == "-1.2R to -0.8R"
    assert bucket_r_multiple(-0.85) == "-1.2R to -0.8R"
    assert bucket_r_multiple(-0.8) == "-0.8R to -0.05R"
    assert bucket_r_multiple(-0.06) == "-0.8R to -0.05R"
    assert bucket_r_multiple(-0.05) == "-0.05R to +0.05R"
    assert bucket_r_multiple(0.05) == "-0.05R to +0.05R"
    assert bucket_r_multiple(0.25) == "+0.05R to +0.5R"
    assert bucket_r_multiple(0.75) == "+0.5R to +1.0R"
    assert bucket_r_multiple(1.25) == "+1.0R to +1.5R"
    assert bucket_r_multiple(2.4) == "> +1.5R"


def test_build_diagnostic_report_aggregation() -> None:
    trades = [
        {
            "symbol": "SPY",
            "side": "LONG",
            "entry_date": "2025-01-02",
            "exit_date": "2025-01-05",
            "entry": 100.0,
            "sl": 95.0,
            "tp": 112.5,
            "exit_price": 112.4,
            "realized_pnl": 248.0,
            "gross_pnl": 250.0,
            "realized_r": 2.48,
            "mfe_r": 2.5,
            "mae_r": 0.2,
            "diagnostic_exit_reason": "TP",
            "entry_fee_usd": 0.5,
            "exit_fee_usd": 0.5,
            "entry_slippage_usd": 0.5,
            "exit_slippage_usd": 0.5,
            "total_drag_usd": 2.0,
            "initial_risk_usd": 100.0,
        },
        {
            "symbol": "NVDA",
            "side": "SHORT",
            "entry_date": "2025-02-01",
            "exit_date": "2025-02-03",
            "entry": 100.0,
            "sl": 105.0,
            "tp": 90.0,
            "exit_price": 105.0,
            "realized_pnl": -102.0,
            "gross_pnl": -100.0,
            "realized_r": -1.02,
            "mfe_r": 0.3,
            "mae_r": 1.0,
            "diagnostic_exit_reason": "SL",
            "entry_fee_usd": 0.5,
            "exit_fee_usd": 0.5,
            "entry_slippage_usd": 0.5,
            "exit_slippage_usd": 0.5,
            "total_drag_usd": 2.0,
            "initial_risk_usd": 100.0,
        },
        {
            "symbol": "SPY",
            "side": "LONG",
            "entry_date": "2025-03-01",
            "exit_date": "2025-03-04",
            "entry": 100.0,
            "sl": 95.0,
            "tp": 112.5,
            "exit_price": 100.1,
            "realized_pnl": 1.0,
            "gross_pnl": 2.0,
            "realized_r": 0.01,
            "mfe_r": 1.1,
            "mae_r": 0.1,
            "diagnostic_exit_reason": "BREAKEVEN",
            "entry_fee_usd": 0.25,
            "exit_fee_usd": 0.25,
            "entry_slippage_usd": 0.25,
            "exit_slippage_usd": 0.25,
            "total_drag_usd": 1.0,
            "initial_risk_usd": 100.0,
        },
    ]

    diag = build_diagnostic_report(trades, unsettled_dropped_trades=4)
    s = diag["overall_summary"]
    assert s["total_trades"] == 3
    assert s["unsettled_dropped_trades"] == 4
    assert s["profit_factor_gross"] == 2.52
    assert s["profit_factor_net"] == 2.441
    assert s["total_drag_usd"] == 5.0
    assert s["total_drag_r"] == 0.05
    assert len(diag["r_distribution"]) == len(R_BUCKETS)
    assert diag["anomalies"]["top_5_worst_losses"][0]["symbol"] == "NVDA"
    assert diag["anomalies"]["top_5_smallest_wins"][0]["realized_r"] == 2.48

    table_str = format_diagnostic_tables(diag)
    assert "OVERALL DIAGNOSTIC SUMMARY" in table_str
    assert "BREAKEVEN" in table_str
    assert table_str.isascii()


def test_walk_forward_backtest_synthetic_diagnostic_flag() -> None:
    report = run_walk_forward_backtest(
        symbols=["SPY", "BTC-USD"],
        years=2,
        synthetic=True,
        diagnostic=True,
    )
    assert "diagnostic" in report
    diag = report["diagnostic"]
    assert diag["overall_summary"]["total_trades"] == report["total_trades"]
    assert len(diag["r_distribution"]) == 8
