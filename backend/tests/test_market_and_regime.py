from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
import httpx
import pandas as pd
import pytest

from app.core.config import get_settings
from app.engine.regime_gate import evaluate_macro_regime
from app.main import app
from app.routers import jobs as jobs_module
from app.services import market_data


def _make_trend_candles(
    count: int,
    start: float,
    step: float,
) -> list[dict[str, float]]:
    candles: list[dict[str, float]] = []
    price = start
    for i in range(count):
        price = max(1.0, price + step)
        candles.append(
            {
                "timestamp": f"2026-01-{(i % 28) + 1:02d}T00:00:00+00:00",
                "open": price - step * 0.5,
                "high": price * 1.01,
                "low": price * 0.99,
                "close": price,
                "volume": 1_000_000.0,
            }
        )
    return candles


def test_fetch_us_candles_normalizes_and_deduplicates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    idx = pd.to_datetime(
        ["2026-01-03", "2026-01-01", "2026-01-02", "2026-01-02"], utc=True
    )
    df = pd.DataFrame(
        {
            "Open": [103.0, 100.0, 101.0, 101.5],
            "High": [105.0, 102.0, 103.0, 103.5],
            "Low": [102.0, 99.0, 100.0, 100.5],
            "Close": [104.0, 101.0, 102.0, 102.5],
            "Volume": [300, 100, 200, 250],
        },
        index=idx,
    )

    class _FakeTicker:
        def __init__(self, _symbol: str) -> None:
            pass

        def history(self, **_kwargs: Any) -> pd.DataFrame:
            return df

    monkeypatch.setattr(market_data.yf, "Ticker", _FakeTicker)

    candles = market_data.fetch_us_candles("AAPL")
    assert len(candles) == 3
    assert [c["close"] for c in candles] == [101.0, 102.5, 104.0]
    assert candles[0]["timestamp"] < candles[1]["timestamp"] < candles[2]["timestamp"]


def test_fetch_us_candles_handles_empty_frame(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _EmptyTicker:
        def __init__(self, _symbol: str) -> None:
            pass

        def history(self, **_kwargs: Any) -> pd.DataFrame:
            return pd.DataFrame()

    monkeypatch.setattr(market_data.yf, "Ticker", _EmptyTicker)
    assert market_data.fetch_us_candles("EMPTY") == []


def test_fetch_crypto_candles_parses_binance_klines() -> None:
    payload = [
        [1700014400000, "36500.0", "37000.0", "36200.0", "36800.0", "120.5"],
        [1700000000000, "36000.0", "36600.0", "35800.0", "36500.0", "98.2"],
        [1700000000000, "36000.0", "36600.0", "35800.0", "36510.0", "99.0"],
    ]

    def _handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["symbol"] == "BTCUSDT"
        assert request.url.params["interval"] == "4h"
        return httpx.Response(200, json=payload)

    candles = market_data.fetch_crypto_candles(
        "BTCUSDT",
        interval="4h",
        limit=10,
        transport=httpx.MockTransport(_handler),
    )
    assert len(candles) == 2
    assert candles[0]["close"] == 36510.0
    assert candles[1]["close"] == 36800.0
    assert candles[0]["timestamp"] < candles[1]["timestamp"]


def test_macro_regime_bull_and_bear() -> None:
    bull_candles = _make_trend_candles(120, start=400.0, step=1.5)
    bull = evaluate_macro_regime("US", bull_candles)
    assert bull["benchmark"] == "SPY"
    assert bull["regime"] == "BULL"
    assert bull["allow_longs"] is True
    assert bull["ema30"] > bull["ema90"]

    bear_candles = _make_trend_candles(120, start=100_000.0, step=-350.0)
    bear = evaluate_macro_regime("CRYPTO", bear_candles)
    assert bear["benchmark"] == "BTCUSDT"
    assert bear["regime"] == "BEAR"
    assert bear["allow_longs"] is False
    assert bear["ema30"] < bear["ema90"]


def test_macro_regime_insufficient_history_defaults_bear() -> None:
    short = _make_trend_candles(40, start=500.0, step=1.0)
    res = evaluate_macro_regime("US", short)
    assert res["regime"] == "BEAR"
    assert res["allow_longs"] is False
    assert res["ema30"] is None
    assert res["ema90"] is None


def test_live_scan_blocks_entries_in_bear_regime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(jobs_module, "get_supabase_admin", lambda: None)
    monkeypatch.setattr(
        jobs_module,
        "fetch_benchmark_candles",
        lambda _market: _make_trend_candles(120, start=550.0, step=-1.8),
    )

    def _should_not_fetch(_symbol: str) -> list[dict[str, Any]]:
        raise AssertionError("Watchlist fetch should not run when BEAR blocks longs")

    monkeypatch.setattr(jobs_module, "fetch_us_candles", _should_not_fetch)

    client = TestClient(app)
    cron_secret = get_settings().cron_secret
    headers = {"X-Cron-Secret": cron_secret} if cron_secret else {}
    resp = client.post(
        "/jobs/scan",
        json={"market": "US", "demo_mode": False},
        headers=headers,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["regime_blocked"] is True
    assert data["regime"]["regime"] == "BEAR"
    assert data["scanned"] == 0
    assert data["picks_created"] == 0


def test_live_scan_scans_watchlist_in_bull_regime_and_handles_symbol_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(jobs_module, "get_supabase_admin", lambda: None)
    monkeypatch.setattr(
        jobs_module,
        "fetch_benchmark_candles",
        lambda _market: _make_trend_candles(120, start=420.0, step=1.4),
    )

    valid_candles = jobs_module._generate_uptrend_pullback_candles(
        130.0, step_pct=0.005, pullback_bars=4
    )

    def _fake_fetch_us(symbol: str) -> list[dict[str, Any]]:
        if symbol == "BADSYM":
            raise RuntimeError("simulated upstream timeout")
        return valid_candles

    monkeypatch.setattr(jobs_module, "fetch_us_candles", _fake_fetch_us)
    monkeypatch.setattr(
        jobs_module, "fetch_news_headlines", lambda _s, _m, max_items=5: []
    )
    monkeypatch.setattr(
        jobs_module,
        "fetch_latest_price",
        lambda _s, _m: float(valid_candles[-1]["close"]),
    )
    monkeypatch.setattr(
        jobs_module,
        "CatalystAgent",
        lambda **_kwargs: jobs_module.CatalystAgent.__new__(jobs_module.CatalystAgent)
        if False
        else type(
            "_MockAgent",
            (),
            {
                "analyze": lambda self, sig, headlines=None: (
                    __import__(
                        "app.engine.catalyst_agent", fromlist=["CatalystAgent"]
                    )
                    .CatalystAgent(api_key="")
                    .analyze(sig, headlines=headlines)
                )
            },
        )(),
    )

    client = TestClient(app)
    cron_secret = get_settings().cron_secret
    headers = {"X-Cron-Secret": cron_secret} if cron_secret else {}
    resp = client.post(
        "/jobs/scan",
        json={
            "market": "US",
            "demo_mode": False,
            "symbols": ["NVDA", "BADSYM"],
        },
        headers=headers,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["regime_blocked"] is False
    assert data["regime"]["regime"] == "BULL"
    assert data["fetch_errors"] == 1
    assert data["scanned"] == 1
    assert data["picks_created"] == 1
    assert data["picks"][0]["symbol"] == "NVDA"
