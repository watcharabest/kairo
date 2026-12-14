from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app.engine.candles import format_chart_candles
from app.engine.meta_labeling import (
    FEATURE_NAMES,
    LabeledSignal,
    MetaLabelingModel,
    build_meta_dataset,
    generate_synthetic_meta_candles,
)
from app.main import app
from app.routers import picks as picks_module
from app.services import market_data


def _make_daily_candles(count: int = 120, start_price: float = 100.0) -> list[dict[str, Any]]:
    base_dt = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)
    candles: list[dict[str, Any]] = []
    price = start_price
    for i in range(count):
        ts = (base_dt + timedelta(days=i)).isoformat()
        open_p = round(price, 4)
        close_p = round(price * (1.003 if i % 3 != 0 else 0.998), 4)
        high_p = round(max(open_p, close_p) * 1.005, 4)
        low_p = round(min(open_p, close_p) * 0.995, 4)
        candles.append(
            {
                "timestamp": ts,
                "open": open_p,
                "high": high_p,
                "low": low_p,
                "close": close_p,
                "volume": 1_000_000.0 + i * 1000.0,
            }
        )
        price = close_p
    return candles


# ---------------------------------------------------------------------------
# 1. LightGBM Native SHAP (pred_contrib=True) Tests
# ---------------------------------------------------------------------------


def test_lightgbm_native_shap_returns_sorted_contributions_and_base_value() -> None:
    candles = generate_synthetic_meta_candles(n_cycles=36)
    samples = build_meta_dataset(candles, symbol="NVDA", market="US")
    assert len(samples) >= 20

    model = MetaLabelingModel(threshold=0.55)
    assert model.fit_for_inference(samples) is True

    pred = model.predict(samples[-1].features)
    assert pred.status == "ok"
    assert pred.meta_prob is not None
    assert pred.shap_base_value is not None
    assert math.isfinite(pred.shap_base_value)

    contribs = pred.feature_contributions
    assert 1 <= len(contribs) <= 5
    # Verify sorted descending by abs(contribution)
    abs_vals = [abs(c.contribution) for c in contribs]
    assert abs_vals == sorted(abs_vals, reverse=True)
    for item in contribs:
        assert item.feature in FEATURE_NAMES
        assert math.isfinite(item.value)
        assert math.isfinite(item.contribution)


def test_lightgbm_native_shap_fallback_when_insufficient_samples() -> None:
    few_samples = [
        LabeledSignal(
            entry_bar_idx=10 + i * 5,
            exit_bar_idx=13 + i * 5,
            label=i % 2,
            realized_r=2.0 if i % 2 else -1.0,
            features={name: 0.1 * i for name in FEATURE_NAMES},
        )
        for i in range(12)
    ]

    model = MetaLabelingModel(threshold=0.55)
    assert model.fit_for_inference(few_samples) is False

    pred = model.predict(few_samples[0].features)
    assert pred.status == "fallback_insufficient_data"
    assert pred.meta_prob is None
    assert pred.feature_contributions == []
    assert pred.shap_base_value is None


# ---------------------------------------------------------------------------
# 2. Pure Candles Formatter & GET /api/market/candles Tests
# ---------------------------------------------------------------------------


def test_format_chart_candles_deduplicates_sorts_and_computes_emas() -> None:
    raw = _make_daily_candles(count=80, start_price=120.0)
    # Shuffle order and inject a duplicate timestamp
    shuffled = list(reversed(raw)) + [dict(raw[10], close=raw[10]["close"] + 0.5)]
    formatted = format_chart_candles(shuffled, limit=40)

    assert len(formatted) == 40
    times = [bar["time"] for bar in formatted]
    assert all(isinstance(t, int) for t in times)
    # Strictly ascending and deduplicated
    assert times == sorted(set(times))
    # Because 80 total bars were fed before slicing to 40, bar[0] is index 40 (>= 19),
    # so ema20 is non-null from the start and ema50 becomes non-null by index 9.
    assert formatted[0]["ema20"] is not None
    assert formatted[-1]["ema20"] is not None
    assert formatted[-1]["ema50"] is not None


def test_get_market_candles_endpoint_and_ttl_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    market_data.clear_candles_cache()
    us_calls = {"count": 0}
    crypto_calls = {"count": 0}
    sample_us = _make_daily_candles(count=120, start_price=135.0)
    sample_crypto = _make_daily_candles(count=120, start_price=90_000.0)

    def _fake_us(symbol: str, period: str = "1y", interval: str = "1d", **_kw: Any) -> list[dict[str, Any]]:
        us_calls["count"] += 1
        assert symbol == "NVDA"
        assert interval == "1d"
        return sample_us

    def _fake_crypto(symbol: str, interval: str = "4h", limit: int = 260, **_kw: Any) -> list[dict[str, Any]]:
        crypto_calls["count"] += 1
        assert symbol == "BTCUSDT"
        assert interval == "4h"
        return sample_crypto

    monkeypatch.setattr(market_data, "fetch_us_candles", _fake_us)
    monkeypatch.setattr(market_data, "fetch_crypto_candles", _fake_crypto)

    client = TestClient(app)

    # First US request -> cache miss
    r1 = client.get("/api/market/candles?symbol=nvda&market=US&limit=90")
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["status"] == "ok"
    assert d1["symbol"] == "NVDA"
    assert d1["market"] == "US"
    assert d1["timeframe"] == "1d"
    assert d1["cached"] is False
    assert len(d1["candles"]) == 90
    times = [c["time"] for c in d1["candles"]]
    assert times == sorted(set(times))
    assert d1["candles"][-1]["ema20"] is not None
    assert d1["candles"][-1]["ema50"] is not None
    assert us_calls["count"] == 1

    # Second US request -> TTL cache hit (upstream NOT called again)
    r2 = client.get("/api/market/candles?symbol=NVDA&market=US&limit=60")
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["cached"] is True
    assert len(d2["candles"]) == 60
    assert us_calls["count"] == 1

    # Crypto request -> 4h timeframe
    r3 = client.get("/api/market/candles?symbol=BTCUSDT&market=CRYPTO&limit=50")
    assert r3.status_code == 200
    d3 = r3.json()
    assert d3["timeframe"] == "4h"
    assert d3["cached"] is False
    assert len(d3["candles"]) == 50
    assert crypto_calls["count"] == 1


def test_get_market_candles_validation_errors() -> None:
    client = TestClient(app)

    # Invalid market
    r_bad_mkt = client.get("/api/market/candles?symbol=NVDA&market=FOREX&limit=90")
    assert r_bad_mkt.status_code == 422

    # Limit below min (20)
    r_low = client.get("/api/market/candles?symbol=NVDA&market=US&limit=10")
    assert r_low.status_code == 422

    # Limit above max (200)
    r_high = client.get("/api/market/candles?symbol=NVDA&market=US&limit=250")
    assert r_high.status_code == 422


def test_picks_exposes_meta_feature_contributions_in_calculation_trace() -> None:
    row = {
        "id": "pick-shap-1",
        "symbol": "NVDA",
        "market": "US",
        "strategy_name": "EMA20/50 Pullback",
        "win_prob": 71.5,
        "entry_low": 130.0,
        "entry_high": 132.0,
        "stop_loss": 125.0,
        "target_price": 148.0,
        "rr_ratio": 2.5,
        "meta_prob": 0.72,
        "meta_tier": "HIGH",
        "catalyst_report": {
            "status": "ok",
            "calculation_trace": {
                "meta": {
                    "threshold": 0.55,
                    "status": "ok",
                    "shap_base_value": 0.1425,
                    "feature_contributions": [
                        {"feature": "rsi_14", "value": 51.2, "contribution": 0.4123},
                        {"feature": "ema_spread_atr", "value": 1.85, "contribution": 0.2215},
                    ],
                }
            },
        },
    }
    trace = picks_module._build_calculation_trace(row)
    assert trace["meta"]["shap_base_value"] == 0.1425
    assert len(trace["meta"]["feature_contributions"]) == 2
    assert trace["meta"]["feature_contributions"][0]["feature"] == "rsi_14"
