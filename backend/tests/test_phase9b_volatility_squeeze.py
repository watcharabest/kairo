from __future__ import annotations

import copy
from typing import Any

import pytest

from app.engine.meta_labeling import FEATURE_NAMES, extract_signal_features
from app.engine.risk_gate import validate_trade_plan
from app.engine.rules import strategist as strategist_module
from app.engine.rules.strategist import evaluate_strategist_candidates
from app.engine.rules.volatility_squeeze import evaluate_volatility_squeeze


def _make_squeeze_breakout_candles(total_bars: int = 80) -> list[dict[str, Any]]:
    """Deterministic OHLCV: uptrend, tight volatility squeeze, then high-volume Donchian breakout."""
    candles: list[dict[str, Any]] = []
    price = 100.0
    for i in range(total_bars):
        ts = f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}T00:00:00+00:00"
        if i < 45:
            open_p = price
            close_p = round(price + 0.45, 4)
            high_p = round(close_p + 0.6, 4)
            low_p = round(open_p - 0.5, 4)
            vol = 1_000_000.0
            price = close_p
        elif i < total_bars - 1:
            # Tight squeeze: narrow range around 120.25 - 120.85
            open_p = 120.4
            close_p = 120.55 if i % 2 == 0 else 120.45
            high_p = 120.85
            low_p = 120.15
            vol = 850_000.0
            price = close_p
        else:
            # Clean Donchian breakout above 120.85 with > 1.2x volume
            open_p = 120.7
            close_p = 122.4
            high_p = 122.7
            low_p = 120.5
            vol = 2_100_000.0
            price = close_p
        candles.append(
            {
                "timestamp": ts,
                "open": open_p,
                "high": high_p,
                "low": low_p,
                "close": close_p,
                "volume": vol,
            }
        )
    return candles


def _make_chop_candles(total_bars: int = 80) -> list[dict[str, Any]]:
    candles: list[dict[str, Any]] = []
    for i in range(total_bars):
        base = 100.0 + (1.5 if i % 2 == 0 else -1.5)
        candles.append(
            {
                "timestamp": f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}T00:00:00+00:00",
                "open": base - 0.3,
                "high": base + 1.2,
                "low": base - 1.2,
                "close": base,
                "volume": 900_000.0,
            }
        )
    return candles


def test_volatility_squeeze_fires_on_textbook_breakout_and_rejects_chop() -> None:
    chop = _make_chop_candles(80)
    assert evaluate_volatility_squeeze("CHOP", "US", chop) is None

    candles = _make_squeeze_breakout_candles(80)
    plan = evaluate_volatility_squeeze("NVDA", "US", candles)
    assert plan is not None
    assert plan["symbol"] == "NVDA"
    assert plan["market"] == "US"
    assert plan["strategy"] == "VOLATILITY_SQUEEZE"
    assert plan["strategy_name"] == "Volatility Squeeze Breakout"
    assert plan["stop_loss"] < plan["entry_low"] < plan["entry_high"] < plan["target_price"]
    assert plan["rr_ratio"] >= 2.0

    passed, reason = validate_trade_plan(plan, min_rr=2.0)
    assert passed is True, reason


def test_strategist_deduplicates_when_both_strategies_qualify(monkeypatch: pytest.MonkeyPatch) -> None:
    plan_a = {
        "symbol": "NVDA",
        "market": "US",
        "strategy": "EMA_PULLBACK",
        "strategy_name": "EMA20/50 Pullback",
        "trigger_price": 120.0,
        "win_prob": 66.0,
        "entry_low": 118.0,
        "entry_high": 120.0,
        "stop_loss": 114.0,
        "target_price": 135.0,
        "rr_ratio": 2.5,
        "catalyst_summary": "EMA pullback",
        "indicators": {"close": 119.5, "atr14": 2.0},
    }
    plan_b = {
        "symbol": "NVDA",
        "market": "US",
        "strategy": "VOLATILITY_SQUEEZE",
        "strategy_name": "Volatility Squeeze Breakout",
        "trigger_price": 121.0,
        "win_prob": 70.0,
        "entry_low": 120.5,
        "entry_high": 122.0,
        "stop_loss": 117.0,
        "target_price": 136.0,
        "rr_ratio": 2.8,
        "catalyst_summary": "Squeeze breakout",
        "indicators": {"close": 121.5, "atr14": 2.0},
    }
    monkeypatch.setattr(strategist_module, "evaluate_ema_pullback", lambda *_a, **_k: dict(plan_a))
    monkeypatch.setattr(strategist_module, "evaluate_volatility_squeeze", lambda *_a, **_k: dict(plan_b))

    winner, rejected = evaluate_strategist_candidates("NVDA", "US", [], min_rr=2.0)
    assert rejected == []
    assert winner is not None
    assert winner["strategy"] == "VOLATILITY_SQUEEZE"
    assert winner["secondary_strategy"] == "EMA_PULLBACK"
    assert "EMA_PULLBACK" in winner["catalyst_summary"]


def test_meta_features_include_is_volatility_squeeze_and_remain_scale_invariant() -> None:
    candles = _make_squeeze_breakout_candles(80)
    scaled = copy.deepcopy(candles)
    for bar in scaled:
        bar["open"] *= 10.0
        bar["high"] *= 10.0
        bar["low"] *= 10.0
        bar["close"] *= 10.0

    plan_squeeze = {"rr_ratio": 2.5, "market": "US", "strategy": "VOLATILITY_SQUEEZE"}
    f1 = extract_signal_features(candles, plan_squeeze, market="US", macro_regime_bull=True)
    f2 = extract_signal_features(scaled, plan_squeeze, market="US", macro_regime_bull=True)
    assert set(f1.keys()) == set(FEATURE_NAMES)
    assert f1["is_volatility_squeeze"] == 1.0
    assert f1 == f2
