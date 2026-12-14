from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.core.config import Settings
from app.engine.meta_labeling import build_pooled_meta_dataset, generate_synthetic_meta_candles
from app.services import finnhub_client, market_data


def _sample_candles(base: float = 100.0, count: int = 60) -> list[dict[str, Any]]:
    return [
        {
            "timestamp": f"2026-01-{(i % 28) + 1:02d}T00:00:00+00:00",
            "open": base + i * 0.2,
            "high": base + i * 0.2 + 0.5,
            "low": base + i * 0.2 - 0.5,
            "close": base + i * 0.2 + 0.1,
            "volume": 1_000_000.0,
        }
        for i in range(count)
    ]


def test_watchlist_counts_uniqueness_and_env_override() -> None:
    assert len(market_data.DEFAULT_US_WATCHLIST) == 35
    assert len(set(market_data.DEFAULT_US_WATCHLIST)) == 35
    assert len(market_data.DEFAULT_CRYPTO_WATCHLIST) == 20
    assert len(set(market_data.DEFAULT_CRYPTO_WATCHLIST)) == 20
    assert all(sym.endswith("USDT") for sym in market_data.DEFAULT_CRYPTO_WATCHLIST)

    cfg_default = Settings(_env_file=None)  # type: ignore[call-arg]
    assert market_data.get_watchlist("US", cfg_default) == market_data.DEFAULT_US_WATCHLIST
    assert market_data.get_watchlist("CRYPTO", cfg_default) == market_data.DEFAULT_CRYPTO_WATCHLIST

    cfg_override = Settings(
        _env_file=None,  # type: ignore[call-arg]
        us_watchlist=" nvda , aapl , NVDA ",
        crypto_watchlist="btcusdt, ethusdt",
    )
    assert market_data.get_watchlist("US", cfg_override) == ["NVDA", "AAPL"]
    assert market_data.get_watchlist("CRYPTO", cfg_override) == ["BTCUSDT", "ETHUSDT"]


def test_us_and_crypto_batch_fetchers_isolate_partial_failures() -> None:
    def _fake_us(sym: str) -> list[dict[str, Any]]:
        if sym == "BAD1":
            raise RuntimeError("timeout")
        if sym == "EMPTY1":
            return []
        return _sample_candles(120.0)

    us_universe, us_errors, us_elapsed = market_data.fetch_us_candles_batch(
        ["NVDA", "BAD1", "MSFT", "EMPTY1"],
        single_fetcher=_fake_us,
    )
    assert set(us_universe.keys()) == {"NVDA", "MSFT"}
    assert set(us_errors.keys()) == {"BAD1", "EMPTY1"}
    assert us_elapsed >= 0.0

    def _fake_crypto(sym: str) -> list[dict[str, Any]]:
        if sym == "BADUSDT":
            raise RuntimeError("binance 429")
        return _sample_candles(50_000.0)

    c_universe, c_errors, c_elapsed = market_data.fetch_crypto_candles_batch(
        ["BTCUSDT", "BADUSDT", "SOLUSDT"],
        max_workers=3,
        single_fetcher=_fake_crypto,
    )
    assert set(c_universe.keys()) == {"BTCUSDT", "SOLUSDT"}
    assert "BADUSDT" in c_errors
    assert c_elapsed >= 0.0


def test_finnhub_rate_limiter_blocks_over_45_uncached_calls_but_allows_cache_hits() -> None:
    finnhub_client.clear_finnhub_caches()
    calls = {"count": 0}

    def _handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(200, json={"c": 100.0 + calls["count"], "pc": 99.0})

    transport = httpx.MockTransport(_handler)
    token = "rate-limit-test-token"

    for i in range(45):
        price = finnhub_client.get_us_quote(f"SYM{i}", api_key=token, transport=transport)
        assert price is not None

    assert calls["count"] == 45
    stats = finnhub_client.get_finnhub_rate_limiter_stats()
    assert stats["used"] == 45
    assert stats["remaining"] == 0

    # 46th uncached symbol is cleanly blocked by the client rate-limit guard
    blocked_price = finnhub_client.get_us_quote("SYM45", api_key=token, transport=transport)
    assert blocked_price is None
    assert calls["count"] == 45

    # Cached symbol still returns immediately without consuming rate-limit budget
    cached_price = finnhub_client.get_us_quote("SYM0", api_key=token, transport=transport)
    assert cached_price == 101.0
    assert calls["count"] == 45
    finnhub_client.clear_finnhub_caches()


def test_pooled_meta_dataset_caps_bars_and_total_samples() -> None:
    universe = {
        f"SYM{i}": generate_synthetic_meta_candles(n_cycles=10, base_price=100.0 + i * 5.0)
        for i in range(4)
    }
    capped = build_pooled_meta_dataset(
        universe,
        market="US",
        max_bars_per_symbol=150,
        max_total_samples=15,
    )
    assert len(capped) <= 15
