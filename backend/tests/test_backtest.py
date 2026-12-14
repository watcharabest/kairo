from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app.engine.backtest import run_backtest
from app.engine.rules.ema_pullback import evaluate_ema_pullback
from app.main import app
from app.routers import backtest as backtest_router
from app.routers.jobs import _generate_uptrend_pullback_candles


def _attach_timestamps(
    candles: list[dict[str, float]],
    start_date: datetime | None = None,
) -> list[dict[str, Any]]:
    base = start_date or datetime(2025, 1, 1, tzinfo=timezone.utc)
    out: list[dict[str, Any]] = []
    for i, c in enumerate(candles):
        row = dict(c)
        row["timestamp"] = (base + timedelta(days=i)).isoformat()
        out.append(row)
    return out


def _make_signal_base() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Build a 65-bar series whose final bar (index 64) triggers a valid EMA pullback."""
    base = _attach_timestamps(
        _generate_uptrend_pullback_candles(115.0, step_pct=0.005, pullback_bars=4, total_bars=65)
    )
    plan = evaluate_ema_pullback("NVDA", "US", base)
    assert plan is not None, "Fixture must produce a valid EMA pullback signal at bar 64"
    return base, plan


def test_backtest_zero_lookahead_bias() -> None:
    """Mutating candles after index k must not change any entries/trades occurring up to k."""
    base, plan = _make_signal_base()
    # Add 5 follow-up bars where bar 65 fills and bar 67 hits target
    entry_h = float(plan["entry_high"])
    sl = float(plan["stop_loss"])
    tp = float(plan["target_price"])

    t0 = datetime.fromisoformat(base[-1]["timestamp"])
    extra = [
        # Bar 65 (t+1): fills cleanly at entry_h
        {
            "timestamp": (t0 + timedelta(days=1)).isoformat(),
            "open": entry_h - 0.1,
            "high": entry_h + 1.0,
            "low": sl + 1.0,
            "close": entry_h + 0.5,
            "volume": 1_200_000.0,
        },
        # Bar 66: holds inside range
        {
            "timestamp": (t0 + timedelta(days=2)).isoformat(),
            "open": entry_h + 0.5,
            "high": tp - 1.0,
            "low": sl + 1.5,
            "close": entry_h + 2.0,
            "volume": 1_200_000.0,
        },
        # Bar 67: hits target cleanly
        {
            "timestamp": (t0 + timedelta(days=3)).isoformat(),
            "open": entry_h + 2.0,
            "high": tp + 1.0,
            "low": entry_h + 1.0,
            "close": tp,
            "volume": 1_500_000.0,
        },
    ]
    # Add 10 trailing bars after k=67
    for j in range(4, 14):
        extra.append(
            {
                "timestamp": (t0 + timedelta(days=j)).isoformat(),
                "open": tp,
                "high": tp + 1.0,
                "low": tp - 1.0,
                "close": tp,
                "volume": 1_000_000.0,
            }
        )

    series_a = base + extra
    series_b = deepcopy(series_a)
    # Wildly mutate candles strictly after k=67
    for idx in range(68, len(series_b)):
        series_b[idx]["open"] = 5.0
        series_b[idx]["high"] = 6.0
        series_b[idx]["low"] = 4.0
        series_b[idx]["close"] = 5.0

    res_a = run_backtest("NVDA", "US", series_a)
    res_b = run_backtest("NVDA", "US", series_b)

    trades_a_up_to_k = [t for t in res_a["trades"] if t["exit_bar"] <= 67]
    trades_b_up_to_k = [t for t in res_b["trades"] if t["exit_bar"] <= 67]
    assert len(trades_a_up_to_k) >= 1
    assert trades_a_up_to_k == trades_b_up_to_k


def test_backtest_same_bar_sl_tp_resolves_as_stop_loss() -> None:
    """When a bar touches both stop_loss and target_price, conservatively resolve as STOP_LOSS."""
    base, plan = _make_signal_base()
    # Keep only bars up to first valid signal so bar+1 is our crafted tie-breaker bar
    first_sig_idx = next(
        i
        for i in range(54, len(base))
        if evaluate_ema_pullback("NVDA", "US", base[: i + 1]) is not None
    )
    prefix = base[: first_sig_idx + 1]
    sig = evaluate_ema_pullback("NVDA", "US", prefix)
    assert sig is not None

    t0 = datetime.fromisoformat(prefix[-1]["timestamp"])
    # Bar t+1 opens inside entry zone (fills) AND wicks past BOTH stop_loss and target_price
    tie_bar = {
        "timestamp": (t0 + timedelta(days=1)).isoformat(),
        "open": float(sig["entry_high"]) - 0.05,
        "high": float(sig["target_price"]) + 5.0,
        "low": float(sig["stop_loss"]) - 5.0,
        "close": float(sig["target_price"]),
        "volume": 2_000_000.0,
    }

    res = run_backtest("NVDA", "US", prefix + [tie_bar])
    assert res["total_trades"] == 1
    assert res["wins"] == 0
    assert res["losses"] == 1
    assert res["trades"][0]["exit_reason"] == "STOP_LOSS"
    assert res["trades"][0]["net_pnl"] < 0


def test_backtest_gap_guardrail_skips_entry() -> None:
    """If open[t+1] > entry_high, skip trade and increment skipped_gaps."""
    base, _ = _make_signal_base()
    first_sig_idx = next(
        i
        for i in range(54, len(base))
        if evaluate_ema_pullback("NVDA", "US", base[: i + 1]) is not None
    )
    prefix = base[: first_sig_idx + 1]
    sig = evaluate_ema_pullback("NVDA", "US", prefix)
    assert sig is not None

    t0 = datetime.fromisoformat(prefix[-1]["timestamp"])
    gap_up_bar = {
        "timestamp": (t0 + timedelta(days=1)).isoformat(),
        "open": float(sig["entry_high"]) + 2.5,
        "high": float(sig["entry_high"]) + 4.0,
        "low": float(sig["entry_high"]) + 1.5,
        "close": float(sig["entry_high"]) + 3.0,
        "volume": 2_000_000.0,
    }

    res = run_backtest("NVDA", "US", prefix + [gap_up_bar])
    assert res["skipped_gaps"] == 1
    assert res["total_trades"] == 0


def test_backtest_us_normal_overnight_open_fills_within_atr_chase() -> None:
    """Normal US overnight open slightly above entry_high (within 0.85 ATR & RR>=1.5) should fill."""
    base, _ = _make_signal_base()
    first_sig_idx = next(
        i
        for i in range(54, len(base))
        if evaluate_ema_pullback("NVDA", "US", base[: i + 1]) is not None
    )
    prefix = base[: first_sig_idx + 1]
    sig = evaluate_ema_pullback("NVDA", "US", prefix)
    assert sig is not None

    atr14 = float(sig["indicators"]["atr14"])
    entry_h = float(sig["entry_high"])
    tp = float(sig["target_price"])
    sl = float(sig["stop_loss"])
    t0 = datetime.fromisoformat(prefix[-1]["timestamp"])

    # Open +0.4 ATR above entry_high (within 0.85 ATR US chase cap), then hit target next bar
    open_fill = round(entry_h + 0.4 * atr14, 2)
    bars = [
        {
            "timestamp": (t0 + timedelta(days=1)).isoformat(),
            "open": open_fill,
            "high": open_fill + 0.5,
            "low": max(sl + 0.5, open_fill - 0.3),
            "close": open_fill + 0.3,
            "volume": 1_500_000.0,
        },
        {
            "timestamp": (t0 + timedelta(days=2)).isoformat(),
            "open": open_fill + 0.3,
            "high": tp + 0.5,
            "low": open_fill,
            "close": tp,
            "volume": 1_800_000.0,
        },
    ]

    res = run_backtest("NVDA", "US", prefix + bars)
    assert res["skipped_gaps"] == 0
    assert res["total_trades"] == 1
    assert res["wins"] == 1
    assert res["trades"][0]["entry_price"] == open_fill


def test_backtest_metrics_and_api_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify full metric calculations and POST /api/backtest response schema."""
    base, _ = _make_signal_base()
    first_sig_idx = next(
        i
        for i in range(54, len(base))
        if evaluate_ema_pullback("NVDA", "US", base[: i + 1]) is not None
    )
    prefix = base[: first_sig_idx + 1]
    sig = evaluate_ema_pullback("NVDA", "US", prefix)
    assert sig is not None

    t0 = datetime.fromisoformat(prefix[-1]["timestamp"])
    win_bars = [
        {
            "timestamp": (t0 + timedelta(days=1)).isoformat(),
            "open": float(sig["entry_high"]) - 0.1,
            "high": float(sig["entry_high"]) + 1.0,
            "low": float(sig["stop_loss"]) + 1.0,
            "close": float(sig["entry_high"]) + 0.8,
            "volume": 1_500_000.0,
        },
        {
            "timestamp": (t0 + timedelta(days=2)).isoformat(),
            "open": float(sig["entry_high"]) + 0.8,
            "high": float(sig["target_price"]) + 1.0,
            "low": float(sig["entry_high"]),
            "close": float(sig["target_price"]),
            "volume": 1_800_000.0,
        },
    ]
    candles = prefix + win_bars

    res = run_backtest("NVDA", "US", candles)
    assert res["total_trades"] == 1
    assert res["wins"] == 1
    assert res["losses"] == 0
    assert res["win_rate_pct"] == 100.0
    assert res["profit_factor"] > 0.0
    assert res["expectancy_r"] > 0.0
    assert res["total_return_pct"] > 0.0
    assert res["max_drawdown_pct"] >= 0.0
    assert res["buy_and_hold_return_pct"] > 0.0

    # Test POST /api/backtest with mocked yfinance fetcher
    monkeypatch.setattr(
        backtest_router,
        "fetch_us_candles",
        lambda _sym, period="2y", interval="1d": candles,
    )
    client = TestClient(app)
    api_resp = client.post(
        "/api/backtest",
        json={"symbol": "NVDA", "market": "US", "period": "2y", "use_regime_gate": False},
    )
    assert api_resp.status_code == 200
    payload = api_resp.json()
    assert payload["status"] == "ok"
    assert payload["symbol"] == "NVDA"
    assert payload["total_trades"] == 1
    assert payload["win_rate_pct"] == 100.0
