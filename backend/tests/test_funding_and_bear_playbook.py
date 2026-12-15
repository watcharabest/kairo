from __future__ import annotations

from typing import Any

import httpx

from app.engine.funding_filter import (
    clear_funding_cache,
    evaluate_funding_filter,
    fetch_binance_funding_rates,
)
from app.engine.position_sizer import calculate_position_size
from app.engine.rules.ema_pullback import evaluate_ema_pullback_short
from app.services.settlement import evaluate_position_settlement
from scripts.walk_forward_backtest import run_walk_forward_backtest


def _make_downtrend_pullback_candles(total_bars: int = 70) -> list[dict[str, float]]:
    """Build deterministic downtrend with a mild bounce so close < EMA20 < EMA50 and RSI in [35, 58]."""
    candles: list[dict[str, float]] = []
    price = 200.0
    for i in range(total_bars):
        if i < total_bars - 5:
            price = price * 0.996
        else:
            price = price * 1.006
        candles.append(
            {
                "timestamp": f"2026-01-{(i % 28) + 1:02d}T00:00:00+00:00",
                "open": round(price * 1.003, 4),
                "high": round(price * 1.01, 4),
                "low": round(price * 0.99, 4),
                "close": round(price, 4),
                "volume": 1_000_000.0,
            }
        )
    return candles


def test_fetch_binance_funding_rates_parsing_and_451_fallback() -> None:
    clear_funding_cache()

    def _ok_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=[
                {"symbol": "BTCUSDT", "lastFundingRate": "0.00012"},
                {"symbol": "ETHUSDT", "lastFundingRate": "-0.00065"},
                {"symbol": "BTCBUSD", "lastFundingRate": "0.00050"},
            ],
        )

    rates = fetch_binance_funding_rates(
        force_refresh=True,
        transport=httpx.MockTransport(_ok_handler),
    )
    assert rates == {"BTCUSDT": 0.00012, "ETHUSDT": -0.00065}

    def _err_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(451, json={"msg": "restricted"})

    fallback = fetch_binance_funding_rates(
        force_refresh=True,
        transport=httpx.MockTransport(_err_handler),
    )
    assert fallback == {}
    clear_funding_cache()


def test_evaluate_funding_filter_crowded_long_short_and_neutral() -> None:
    rates = {
        "BTCUSDT": 0.0008,
        "ETHUSDT": -0.0008,
        "SOLUSDT": 0.0001,
    }
    dec_long = evaluate_funding_filter("BTCUSDT", "LONG", rates)
    assert dec_long.action == "BLOCK_CROWDED_LONG"

    dec_short = evaluate_funding_filter("ETHUSDT", "SHORT", rates)
    assert dec_short.action == "BLOCK_CROWDED_SHORT"

    dec_ok = evaluate_funding_filter("SOLUSDT", "LONG", rates)
    assert dec_ok.action == "PASS"


def test_bear_short_signal_sizing_and_short_settlement_math() -> None:
    candles = _make_downtrend_pullback_candles(70)
    plan = evaluate_ema_pullback_short("NVDA", "US", candles)
    assert plan is not None
    assert plan["side"] == "SHORT"
    assert plan["stop_loss"] > plan["entry_high"]
    assert plan["target_price"] < plan["entry_low"]
    assert plan["rr_ratio"] >= 1.5

    sizing = calculate_position_size(
        equity=10_000.0,
        entry_price=float(plan["entry_low"]),
        stop_loss=float(plan["stop_loss"]),
        risk_pct=0.01 * 0.5,
        max_position_pct=0.20 * 0.5,
        asset_class="US",
    )
    assert sizing["quantity"] > 0.0

    # SHORT TP_HIT
    tp_res = evaluate_position_settlement(
        entry_price=100.0,
        stop_loss=105.0,
        target_price=90.0,
        quantity=10.0,
        candles=[{"timestamp": "2026-01-02T00:00:00+00:00", "low": 89.5, "high": 101.0, "close": 90.0}],
        apply_costs=False,
        side="SHORT",
    )
    assert tp_res.should_settle is True
    assert tp_res.exit_reason == "TP_HIT"
    assert tp_res.realized_pnl == 100.0
    assert tp_res.realized_r == 2.0

    # SHORT SL_HIT
    sl_res = evaluate_position_settlement(
        entry_price=100.0,
        stop_loss=105.0,
        target_price=90.0,
        quantity=10.0,
        candles=[{"timestamp": "2026-01-02T00:00:00+00:00", "low": 99.0, "high": 105.5, "close": 105.0}],
        apply_costs=False,
        side="SHORT",
    )
    assert sl_res.should_settle is True
    assert sl_res.exit_reason == "SL_HIT"
    assert sl_res.realized_pnl == -50.0
    assert sl_res.realized_r == -1.0

    # SHORT 1R auto-breakeven
    be_res = evaluate_position_settlement(
        entry_price=100.0,
        stop_loss=105.0,
        target_price=90.0,
        quantity=10.0,
        candles=[{"timestamp": "2026-01-02T00:00:00+00:00", "low": 94.5, "high": 101.0, "close": 96.0}],
        apply_costs=False,
        side="SHORT",
    )
    assert be_res.should_settle is False
    assert be_res.breakeven_triggered is True
    assert be_res.new_stop_loss is not None and be_res.new_stop_loss < 100.0


def test_walk_forward_backtester_synthetic_smoke() -> None:
    report: dict[str, Any] = run_walk_forward_backtest(
        symbols=["SYN_US", "SYN_CRYPTO-USD"],
        years=2,
        train_days=140,
        test_days=90,
        synthetic=True,
    )
    assert report["total_trades"] >= 0
    assert report["max_drawdown_pct"] >= 0.0
    assert len(report["windows"]) >= 2
