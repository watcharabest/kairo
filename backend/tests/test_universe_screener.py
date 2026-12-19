from __future__ import annotations

from typing import Any

import httpx
import pandas as pd

from app.core.config import Settings
from app.engine.universe_data import (
    SP500_AND_NASDAQ100_US_UNIVERSE,
    STABLECOIN_AND_EXCLUDED_CRYPTO,
    get_us_baseline_universe,
    is_excluded_crypto_symbol,
)
from app.engine.universe_screener import (
    BINANCE_TICKER_24HR_URL,
    BINANCE_VISION_TICKER_24HR_URL,
    clear_universe_cache,
    get_dynamic_watchlist,
    screen_crypto_universe,
    screen_market_watchlist,
    screen_us_universe,
)
from app.services.market_data import DEFAULT_CRYPTO_WATCHLIST, DEFAULT_US_WATCHLIST


def _make_ohlcv_df(
    tickers: list[str],
    *,
    bars: int = 25,
    price_map: dict[str, float] | None = None,
    volume_map: dict[str, float] | None = None,
    bars_map: dict[str, int] | None = None,
) -> pd.DataFrame:
    """Build a MultiIndex (ticker, field) DataFrame matching yfinance group_by='ticker'."""
    idx = pd.date_range("2026-01-01", periods=bars, freq="D", tz="UTC")
    cols: dict[tuple[str, str], list[float | None]] = {}
    for sym in tickers:
        base_price = (price_map or {}).get(sym, 100.0)
        base_vol = (volume_map or {}).get(sym, 1_000_000.0)
        valid_bars = (bars_map or {}).get(sym, bars)
        opens: list[float | None] = []
        highs: list[float | None] = []
        lows: list[float | None] = []
        closes: list[float | None] = []
        vols: list[float | None] = []
        for i in range(bars):
            if i >= valid_bars:
                opens.append(None)
                highs.append(None)
                lows.append(None)
                closes.append(None)
                vols.append(None)
                continue
            c = base_price * (1.0 + 0.004 * i)
            v = base_vol * (1.8 if i == valid_bars - 1 else 1.0)
            opens.append(c * 0.995)
            highs.append(c * 1.01)
            lows.append(c * 0.99)
            closes.append(c)
            vols.append(v)
        cols[(sym, "Open")] = opens
        cols[(sym, "High")] = highs
        cols[(sym, "Low")] = lows
        cols[(sym, "Close")] = closes
        cols[(sym, "Volume")] = vols

    df = pd.DataFrame(cols, index=idx)
    df.columns = pd.MultiIndex.from_tuples(df.columns)
    return df


def test_baseline_universe_integrity_and_crypto_exclusions() -> None:
    us = get_us_baseline_universe()
    assert len(us) >= 480
    assert len(us) == len(set(us))
    assert "BRK-B" in SP500_AND_NASDAQ100_US_UNIVERSE
    assert "BF-B" in SP500_AND_NASDAQ100_US_UNIVERSE
    assert all("." not in sym and sym == sym.upper() for sym in us)

    for stable in ("USDCUSDT", "FDUSDUSDT", "TUSDUSDT", "DAIUSDT"):
        assert stable in STABLECOIN_AND_EXCLUDED_CRYPTO
        assert is_excluded_crypto_symbol(stable) is True
    for lev in ("BTCUPUSDT", "BTCDOWNUSDT", "ETHBULLUSDT", "ETHBEARUSDT"):
        assert is_excluded_crypto_symbol(lev) is True
    assert is_excluded_crypto_symbol("BTCUSDT") is False
    assert is_excluded_crypto_symbol("BTC/USDT") is False
    assert is_excluded_crypto_symbol("ETHBTC") is True

    # Tokenized stock/ETF perpetuals must be excluded, while genuine crypto *BUSDT pairs stay eligible
    for tokenized in (
        "NVDABUSDT",
        "SOXLBUSDT",
        "TSLABUSDT",
        "AAPLBUSDT",
        "COINBUSDT",
        "SPYBUSDT",
        "QQQBUSDT",
    ):
        assert is_excluded_crypto_symbol(tokenized) is True
    for genuine_crypto in ("BNBUSDT", "ARBUSDT", "SHIBUSDT", "ETHUSDT", "SOLUSDT"):
        assert is_excluded_crypto_symbol(genuine_crypto) is False


def test_screen_us_universe_chunking_filters_and_top_30_cap() -> None:
    tickers = [f"SYM{i:03d}" for i in range(105)]
    tickers[0] = "LOWPX"
    tickers[1] = "LOWVOL"
    tickers[2] = "SHORTBAR"

    chunks_seen: list[int] = []

    def _fake_download(**kwargs: Any) -> pd.DataFrame:
        chunk_syms = str(kwargs["tickers"]).split()
        chunks_seen.append(len(chunk_syms))
        return _make_ohlcv_df(
            chunk_syms,
            bars=25,
            price_map={"LOWPX": 3.5, "LOWVOL": 20.0},
            volume_map={"LOWVOL": 100_000.0},
            bars_map={"SHORTBAR": 10},
        )

    assets, scanned = screen_us_universe(
        tickers,
        top_n=30,
        chunk_size=50,
        downloader=_fake_download,
    )
    assert scanned == 105
    assert chunks_seen == [50, 50, 5]
    assert len(assets) == 30
    out_syms = {a.symbol for a in assets}
    assert "LOWPX" not in out_syms
    assert "LOWVOL" not in out_syms
    assert "SHORTBAR" not in out_syms
    assert all(a.asset_class == "US" and a.score > 0.0 for a in assets)


def test_screen_crypto_universe_451_fallback_exclusions_and_top_25_cap() -> None:
    urls_called: list[str] = []
    payload: list[dict[str, Any]] = [
        {
            "symbol": "USDCUSDT",
            "lastPrice": "1.0",
            "openPrice": "1.0",
            "highPrice": "1.001",
            "lowPrice": "0.999",
            "quoteVolume": "9000000000",
            "priceChangePercent": "0.01",
        },
        {
            "symbol": "BTCUPUSDT",
            "lastPrice": "10.0",
            "openPrice": "9.5",
            "highPrice": "10.5",
            "lowPrice": "9.4",
            "quoteVolume": "50000000",
            "priceChangePercent": "5.2",
        },
        {
            "symbol": "ETHBTC",
            "lastPrice": "0.05",
            "openPrice": "0.049",
            "highPrice": "0.051",
            "lowPrice": "0.048",
            "quoteVolume": "1000000",
            "priceChangePercent": "2.0",
        },
        {
            "symbol": "LOWVOLUSDT",
            "lastPrice": "1.0",
            "openPrice": "0.95",
            "highPrice": "1.2",
            "lowPrice": "0.9",
            "quoteVolume": "5000000",
            "priceChangePercent": "20.0",
        },
    ]
    for i in range(40):
        payload.append(
            {
                "symbol": f"COIN{i:02d}USDT",
                "lastPrice": "100.0",
                "openPrice": "95.0",
                "highPrice": "104.0",
                "lowPrice": "94.0",
                "quoteVolume": str(30_000_000.0 + i * 2_000_000.0),
                "priceChangePercent": str(1.0 + i * 0.25),
            }
        )

    def _handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        urls_called.append(url)
        if url == BINANCE_TICKER_24HR_URL:
            return httpx.Response(451, json={"msg": "restricted"})
        if url == BINANCE_VISION_TICKER_24HR_URL:
            return httpx.Response(200, json=payload)
        return httpx.Response(404)

    assets, scanned = screen_crypto_universe(
        top_n=25,
        transport=httpx.MockTransport(_handler),
    )
    assert urls_called == [BINANCE_TICKER_24HR_URL, BINANCE_VISION_TICKER_24HR_URL]
    assert scanned == 40
    assert len(assets) == 25
    assert all(a.symbol.endswith("USDT") and "/" not in a.symbol for a in assets)
    assert all(a.symbol not in ("USDCUSDT", "BTCUPUSDT", "ETHBTC", "LOWVOLUSDT") for a in assets)


def test_crypto_screener_prevents_low_vol_and_extreme_pump_from_outranking_majors() -> None:
    payload = [
        {
            "symbol": "BTCUSDT",
            "lastPrice": "95000.0",
            "openPrice": "92200.0",
            "highPrice": "96000.0",
            "lowPrice": "92000.0",
            "quoteVolume": "2500000000.0",
            "priceChangePercent": "3.0",
        },
        {
            "symbol": "ETHUSDT",
            "lastPrice": "3400.0",
            "openPrice": "3317.0",
            "highPrice": "3440.0",
            "lowPrice": "3320.0",
            "quoteVolume": "1500000000.0",
            "priceChangePercent": "2.5",
        },
        {
            "symbol": "SOLUSDT",
            "lastPrice": "210.0",
            "openPrice": "201.9",
            "highPrice": "214.0",
            "lowPrice": "203.9",
            "quoteVolume": "800000000.0",
            "priceChangePercent": "4.0",
        },
        {
            "symbol": "MEMEPUMPUSDT",
            "lastPrice": "0.185",
            "openPrice": "0.10",
            "highPrice": "0.195",
            "lowPrice": "0.15",
            "quoteVolume": "30000000.0",
            "priceChangePercent": "85.0",
        },
        {
            "symbol": "LOWVOLPUMPUSDT",
            "lastPrice": "0.25",
            "openPrice": "0.10",
            "highPrice": "0.26",
            "lowPrice": "0.21",
            "quoteVolume": "5000000.0",
            "priceChangePercent": "150.0",
        },
    ]

    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    assets, scanned = screen_crypto_universe(
        top_n=10,
        transport=httpx.MockTransport(_handler),
    )
    assert scanned == 4
    syms = [a.symbol for a in assets]
    assert "LOWVOLPUMPUSDT" not in syms
    assert syms[:3] == ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
    assert syms.index("MEMEPUMPUSDT") > syms.index("SOLUSDT")


def test_graceful_fallback_on_failure_and_below_threshold() -> None:
    clear_universe_cache()
    cfg = Settings(_env_file=None, enable_dynamic_universe=True, enable_crypto_market=True, dynamic_min_shortlist_threshold=5)  # type: ignore[call-arg]

    def _failing_dl(**_kwargs: Any) -> pd.DataFrame:
        raise RuntimeError("yfinance down")

    us_res = screen_market_watchlist("US", force_refresh=True, settings=cfg, us_downloader=_failing_dl)
    assert us_res.screener_mode == "fallback_static"
    assert us_res.symbols == DEFAULT_US_WATCHLIST
    assert us_res.warning is not None

    def _empty_crypto(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[])

    crypto_res = screen_market_watchlist(
        "CRYPTO",
        force_refresh=True,
        settings=cfg,
        crypto_transport=httpx.MockTransport(_empty_crypto),
    )
    assert crypto_res.screener_mode == "fallback_static"
    assert crypto_res.symbols == DEFAULT_CRYPTO_WATCHLIST
    clear_universe_cache()


def test_ttl_cache_hit_and_feature_flags() -> None:
    clear_universe_cache()
    cfg = Settings(
        _env_file=None,  # type: ignore[call-arg]
        enable_dynamic_universe=True,
        enable_crypto_market=True,
        dynamic_universe_cache_ttl_minutes=60.0,
        dynamic_min_shortlist_threshold=2,
    )
    calls = {"count": 0}

    def _crypto_ok(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(
            200,
            json=[
                {
                    "symbol": f"ALT{i}USDT",
                    "lastPrice": "10.0",
                    "openPrice": "9.5",
                    "highPrice": "10.5",
                    "lowPrice": "9.4",
                    "quoteVolume": str(50_000_000 + i * 1_000_000),
                    "priceChangePercent": "4.0",
                }
                for i in range(6)
            ],
        )

    transport = httpx.MockTransport(_crypto_ok)
    first = screen_market_watchlist("CRYPTO", settings=cfg, crypto_transport=transport)
    assert first.screener_mode == "dynamic"
    assert first.cache_hit is False
    assert calls["count"] == 1

    second = screen_market_watchlist("CRYPTO", settings=cfg, crypto_transport=transport)
    assert second.screener_mode == "dynamic"
    assert second.cache_hit is True
    assert calls["count"] == 1

    refreshed = screen_market_watchlist("CRYPTO", force_refresh=True, settings=cfg, crypto_transport=transport)
    assert refreshed.cache_hit is False
    assert calls["count"] == 2

    cfg_disabled = Settings(_env_file=None, enable_dynamic_universe=False, enable_crypto_market=True)  # type: ignore[call-arg]
    disabled_res = get_dynamic_watchlist("CRYPTO", settings=cfg_disabled)
    assert disabled_res["crypto"] == DEFAULT_CRYPTO_WATCHLIST
    assert disabled_res["crypto_result"]["screener_mode"] == "static_disabled"

    cfg_override = Settings(_env_file=None, us_watchlist="nvda,aapl")  # type: ignore[call-arg]
    override_res = screen_market_watchlist("US", settings=cfg_override)
    assert override_res.screener_mode == "env_override"
    assert override_res.symbols == ["NVDA", "AAPL"]
    clear_universe_cache()
