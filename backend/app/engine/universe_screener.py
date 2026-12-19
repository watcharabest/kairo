from __future__ import annotations

import logging
import math
import threading
import time
from typing import Any, Callable, Literal, Sequence

import httpx
import pandas as pd
import yfinance as yf
from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.engine.universe_data import (
    get_us_baseline_universe,
    is_excluded_crypto_symbol,
)
from app.services.market_data import (
    DEFAULT_CRYPTO_WATCHLIST,
    DEFAULT_US_WATCHLIST,
    _parse_watchlist_override,
)

logger = logging.getLogger(__name__)

BINANCE_TICKER_24HR_URL = "https://api.binance.com/api/v3/ticker/24hr"
BINANCE_VISION_TICKER_24HR_URL = "https://data-api.binance.vision/api/v3/ticker/24hr"

_UNIVERSE_CACHE_LOCK = threading.Lock()
_UNIVERSE_CACHE: dict[str, tuple[float, ScreenerResult]] = {}


class ScreenedAsset(BaseModel):
    symbol: str
    asset_class: Literal["US", "CRYPTO"]
    score: float
    rel_vol: float
    roc_5d: float
    squeeze_ratio: float
    reason: str


class ScreenerResult(BaseModel):
    market: Literal["US", "CRYPTO"]
    symbols: list[str]
    assets: list[ScreenedAsset]
    universe_scanned_count: int
    shortlist_count: int
    screener_mode: Literal[
        "dynamic",
        "fallback_static",
        "static_disabled",
        "env_override",
        "decommissioned",
    ]
    duration_ms: float
    cache_hit: bool = False
    warning: str | None = None


def clear_universe_cache() -> None:
    """Clear the in-memory dynamic universe TTL cache (useful for tests)."""
    with _UNIVERSE_CACHE_LOCK:
        _UNIVERSE_CACHE.clear()


def _clamp01(value: float) -> float:
    if not math.isfinite(value):
        return 0.0
    return max(0.0, min(1.0, value))


def _extract_ticker_df(df: pd.DataFrame, symbol: str, chunk_len: int) -> pd.DataFrame | None:
    """Extract a single ticker OHLCV DataFrame from yfinance batch output."""
    if df is None or getattr(df, "empty", True):
        return None
    if not isinstance(df.columns, pd.MultiIndex):
        return df if chunk_len == 1 else None

    lvl0 = df.columns.get_level_values(0)
    if symbol in lvl0:
        sub = df[symbol]
        return sub.dropna(how="all") if hasattr(sub, "dropna") else sub

    lvl1 = df.columns.get_level_values(1)
    if symbol in lvl1:
        sub = df.xs(symbol, axis=1, level=1)
        return sub.dropna(how="all") if hasattr(sub, "dropna") else sub

    return None


def _score_us_ticker(
    symbol: str,
    df: pd.DataFrame,
    *,
    min_bars: int,
    min_price: float,
    min_avg_dollar_volume: float,
) -> tuple[ScreenedAsset, float, float, bool] | None:
    """Filter and score a single US equity DataFrame. Returns (ScreenedAsset, avg_dollar_vol) or None."""
    if df is None or getattr(df, "empty", True):
        return None

    required_cols = {"Open", "High", "Low", "Close", "Volume"}
    if not required_cols.issubset(set(df.columns)):
        return None

    clean = df[["Open", "High", "Low", "Close", "Volume"]].dropna()
    if len(clean) < min_bars:
        return None

    closes = clean["Close"].astype(float).tolist()
    highs = clean["High"].astype(float).tolist()
    lows = clean["Low"].astype(float).tolist()
    volumes = clean["Volume"].astype(float).tolist()

    last_close = closes[-1]
    if not math.isfinite(last_close) or last_close < min_price:
        return None

    window_closes = closes[-20:]
    window_vols = volumes[-20:]
    dollar_vols = [c * max(0.0, v) for c, v in zip(window_closes, window_vols)]
    avg_dollar_vol = sum(dollar_vols) / len(dollar_vols)
    if not math.isfinite(avg_dollar_vol) or avg_dollar_vol < min_avg_dollar_volume:
        return None

    avg_vol_20d = sum(max(0.0, v) for v in window_vols) / len(window_vols)
    vol_today = max(0.0, volumes[-1])
    rel_vol = (vol_today / avg_vol_20d) if avg_vol_20d > 0.0 else 1.0

    roc_5d = ((last_close / closes[-6]) - 1.0) if len(closes) >= 6 and closes[-6] > 0.0 else 0.0
    roc_20d = ((last_close / closes[-20]) - 1.0) if closes[-20] > 0.0 else 0.0
    sma_20 = sum(window_closes) / len(window_closes)
    above_sma20 = last_close > sma_20

    # True range contraction: ATR_5 / ATR_20 (lower ratio = tighter squeeze)
    true_ranges: list[float] = []
    start_idx = max(1, len(closes) - 20)
    for idx in range(start_idx, len(closes)):
        prev_close = closes[idx - 1]
        tr = max(
            highs[idx] - lows[idx],
            abs(highs[idx] - prev_close),
            abs(lows[idx] - prev_close),
        )
        true_ranges.append(max(0.0, tr))

    if len(true_ranges) >= 5:
        atr_20 = sum(true_ranges) / len(true_ranges)
        atr_5 = sum(true_ranges[-5:]) / 5.0
        squeeze_ratio = (atr_5 / atr_20) if atr_20 > 0.0 else 1.0
    else:
        squeeze_ratio = 1.0

    # Composite score on 0-100 scale:
    # 35% liquidity / relative volume + 40% momentum & trend + 25% squeeze compression
    rel_vol_norm = _clamp01((rel_vol - 0.5) / 2.0)
    mom_norm = _clamp01(((roc_5d * 0.6 + roc_20d * 0.4) + 0.05) / 0.20)
    if above_sma20:
        mom_norm = _clamp01(mom_norm * 0.85 + 0.15)
    squeeze_norm = _clamp01(1.15 - squeeze_ratio)

    score = round((0.35 * rel_vol_norm + 0.40 * mom_norm + 0.25 * squeeze_norm) * 100.0, 2)

    reasons: list[str] = []
    if rel_vol >= 1.3:
        reasons.append(f"rel_vol={rel_vol:.2f}x")
    if roc_5d >= 0.02:
        reasons.append(f"roc5d={roc_5d * 100:.1f}%")
    if squeeze_ratio <= 0.85:
        reasons.append(f"squeeze={squeeze_ratio:.2f}")
    if above_sma20:
        reasons.append("above_sma20")
    reason_str = ", ".join(reasons) if reasons else f"liquid_momentum(roc5d={roc_5d * 100:.1f}%)"

    # Bear downtrend-pullback score (0-100): favors close < sma20, negative roc_20d, mild bounce/stabilization
    bear_trend = _clamp01((-roc_20d) / 0.15)
    bear_bounce = _clamp01(1.0 - abs(roc_5d - 0.01) / 0.08)
    bear_mom = _clamp01(0.55 * bear_trend + 0.45 * bear_bounce)
    if not above_sma20:
        bear_mom = _clamp01(bear_mom * 0.80 + 0.20)
    bear_score = round((0.30 * rel_vol_norm + 0.45 * bear_mom + 0.25 * squeeze_norm) * 100.0, 2)

    asset = ScreenedAsset(
        symbol=symbol,
        asset_class="US",
        score=score,
        rel_vol=round(rel_vol, 3),
        roc_5d=round(roc_5d, 4),
        squeeze_ratio=round(squeeze_ratio, 3),
        reason=reason_str,
    )
    return asset, avg_dollar_vol, bear_score, (not above_sma20)


def screen_us_universe(
    tickers: Sequence[str] | None = None,
    *,
    top_n: int = 30,
    chunk_size: int = 100,
    period: str = "25d",
    interval: str = "1d",
    timeout: float = 20.0,
    min_bars: int = 20,
    min_price: float = 5.0,
    min_avg_dollar_volume: float = 20_000_000.0,
    downloader: Callable[..., Any] | None = None,
    regime: Literal["BULL", "BEAR"] = "BULL",
) -> tuple[list[ScreenedAsset], int]:
    """Screen US equity universe in chunks via yfinance bulk download and return Top N."""
    raw_tickers = list(tickers) if tickers is not None else get_us_baseline_universe()
    clean_tickers = list(dict.fromkeys(str(t).strip().upper() for t in raw_tickers if str(t).strip()))
    if not clean_tickers or top_n <= 0:
        return [], len(clean_tickers)

    dl_fn = downloader or yf.download
    step = max(1, int(chunk_size))
    scored: list[tuple[ScreenedAsset, float, float, bool]] = []

    for i in range(0, len(clean_tickers), step):
        chunk = clean_tickers[i : i + step]
        try:
            try:
                df_chunk = dl_fn(
                    tickers=" ".join(chunk),
                    period=period,
                    interval=interval,
                    group_by="ticker",
                    threads=True,
                    progress=False,
                    auto_adjust=True,
                    timeout=timeout,
                )
            except TypeError:
                df_chunk = dl_fn(
                    tickers=" ".join(chunk),
                    period=period,
                    interval=interval,
                    group_by="ticker",
                    threads=True,
                    progress=False,
                    auto_adjust=True,
                )
        except Exception as exc:
            logger.warning("US universe chunk %d-%d download failed: %s", i, i + len(chunk), exc)
            continue

        if df_chunk is None or getattr(df_chunk, "empty", True):
            continue

        for sym in chunk:
            sub_df = _extract_ticker_df(df_chunk, sym, len(chunk))
            if sub_df is None:
                continue
            item = _score_us_ticker(
                sym,
                sub_df,
                min_bars=min_bars,
                min_price=min_price,
                min_avg_dollar_volume=min_avg_dollar_volume,
            )
            if item is not None:
                scored.append(item)

    if str(regime).upper() == "BEAR" and scored:
        bear_quota = int(round(top_n * 0.7))
        bear_ranked = sorted(
            scored,
            key=lambda tup: (tup[3], tup[2], tup[1], tup[0].symbol),
            reverse=True,
        )
        bull_ranked = sorted(
            scored,
            key=lambda tup: (tup[0].score, tup[1], tup[0].symbol),
            reverse=True,
        )
        selected: list[ScreenedAsset] = []
        seen_syms: set[str] = set()
        for tup in bear_ranked:
            if len(selected) >= bear_quota:
                break
            asset = tup[0].model_copy(
                update={
                    "score": tup[2],
                    "reason": f"bear_cohort({tup[0].reason})",
                }
            )
            selected.append(asset)
            seen_syms.add(asset.symbol)
        for tup in bull_ranked:
            if len(selected) >= top_n:
                break
            if tup[0].symbol in seen_syms:
                continue
            selected.append(tup[0])
            seen_syms.add(tup[0].symbol)
        return selected[:top_n], len(clean_tickers)

    scored.sort(key=lambda tup: (tup[0].score, tup[1], tup[0].symbol), reverse=True)
    return [tup[0] for tup in scored[:top_n]], len(clean_tickers)


def _fetch_binance_24hr_tickers(
    *,
    timeout: float = 10.0,
    transport: httpx.BaseTransport | None = None,
) -> list[dict[str, Any]]:
    """Fetch all 24hr tickers from Binance with automatic fallback to data-api.binance.vision."""
    urls = (BINANCE_TICKER_24HR_URL, BINANCE_VISION_TICKER_24HR_URL)
    last_exc: Exception | None = None

    with httpx.Client(timeout=timeout, transport=transport) as client:
        for idx, url in enumerate(urls):
            try:
                resp = client.get(url)
                if resp.status_code in (403, 451) and idx == 0:
                    logger.warning(
                        "Binance primary 24hr endpoint returned HTTP %s; falling back to data-api.binance.vision.",
                        resp.status_code,
                    )
                    continue
                resp.raise_for_status()
                payload = resp.json()
                if isinstance(payload, list):
                    return [row for row in payload if isinstance(row, dict)]
                return []
            except httpx.HTTPError as exc:
                last_exc = exc
                if idx == 0:
                    logger.warning(
                        "Binance primary 24hr endpoint failed (%s); falling back to data-api.binance.vision.",
                        exc,
                    )
                    continue
                raise

    if last_exc is not None:
        raise last_exc
    return []


def screen_crypto_universe(
    *,
    top_n: int = 25,
    liquid_pool_size: int = 150,
    min_quote_volume: float = 25_000_000.0,
    timeout: float = 10.0,
    transport: httpx.BaseTransport | None = None,
    regime: Literal["BULL", "BEAR"] = "BULL",
) -> tuple[list[ScreenedAsset], int]:
    """Screen Binance USDT pairs in 1 HTTP call and return Top N liquid/momentum symbols."""
    if top_n <= 0:
        return [], 0

    rows = _fetch_binance_24hr_tickers(timeout=timeout, transport=transport)
    eligible: list[dict[str, Any]] = []

    for row in rows:
        sym = str(row.get("symbol") or "").strip().upper()
        if is_excluded_crypto_symbol(sym):
            continue
        try:
            last_price = float(row["lastPrice"])
            open_price = float(row["openPrice"])
            high_price = float(row["highPrice"])
            low_price = float(row["lowPrice"])
            quote_vol = float(row["quoteVolume"])
            pct_change = float(row.get("priceChangePercent", 0.0))
        except (KeyError, TypeError, ValueError):
            continue

        if not all(
            math.isfinite(v)
            for v in (last_price, open_price, high_price, low_price, quote_vol, pct_change)
        ):
            continue
        if last_price <= 0.0 or open_price <= 0.0 or quote_vol < min_quote_volume:
            continue

        eligible.append(
            {
                "symbol": sym,
                "quote_volume": quote_vol,
                "pct_change": pct_change,
                "range_pct": max(0.0, (high_price - low_price) / open_price),
            }
        )

    if not eligible:
        return [], 0

    eligible.sort(key=lambda item: item["quote_volume"], reverse=True)
    pool = eligible[: max(1, int(liquid_pool_size))]

    log_vols = [math.log10(max(1.0, item["quote_volume"])) for item in pool]
    min_lv = min(log_vols)
    max_lv = max(log_vols)
    lv_span = (max_lv - min_lv) if max_lv > min_lv else 1.0

    scored: list[tuple[ScreenedAsset, float, float, bool]] = []
    for item, lv in zip(pool, log_vols):
        liq_norm = _clamp01((lv - min_lv) / lv_span)
        capped_pct = max(-10.0, min(15.0, item["pct_change"]))
        mom_norm = _clamp01((capped_pct + 5.0) / 20.0)
        capped_range = min(item["range_pct"], 0.10)
        range_norm = _clamp01(capped_range / 0.10)

        score = round((0.65 * liq_norm + 0.20 * mom_norm + 0.15 * range_norm) * 100.0, 2)
        # Bear cohort favors liquid pairs in pullback/downtrend (-8% <= pct_change <= +2%)
        bear_mom_norm = _clamp01(1.0 - abs(item["pct_change"] - (-3.0)) / 8.0)
        bear_score = round((0.55 * liq_norm + 0.30 * bear_mom_norm + 0.15 * range_norm) * 100.0, 2)
        is_bear_cohort = item["pct_change"] <= 2.0

        reason = (
            f"qvol=${item['quote_volume'] / 1_000_000:.1f}M, "
            f"chg24h={item['pct_change']:.1f}%, "
            f"range={item['range_pct'] * 100:.1f}%"
        )
        asset = ScreenedAsset(
            symbol=item["symbol"],
            asset_class="CRYPTO",
            score=score,
            rel_vol=round(liq_norm, 3),
            roc_5d=round(item["pct_change"] / 100.0, 4),
            squeeze_ratio=round(1.0 - range_norm, 3),
            reason=reason,
        )
        scored.append((asset, float(item["quote_volume"]), bear_score, is_bear_cohort))

    if str(regime).upper() == "BEAR" and scored:
        bear_quota = int(round(top_n * 0.7))
        bear_ranked = sorted(
            scored,
            key=lambda tup: (tup[3], tup[2], tup[1], tup[0].symbol),
            reverse=True,
        )
        bull_ranked = sorted(
            scored,
            key=lambda tup: (tup[0].score, tup[1], tup[0].symbol),
            reverse=True,
        )
        selected: list[ScreenedAsset] = []
        seen_syms: set[str] = set()
        for tup in bear_ranked:
            if len(selected) >= bear_quota:
                break
            asset = tup[0].model_copy(
                update={
                    "score": tup[2],
                    "reason": f"bear_cohort({tup[0].reason})",
                }
            )
            selected.append(asset)
            seen_syms.add(asset.symbol)
        for tup in bull_ranked:
            if len(selected) >= top_n:
                break
            if tup[0].symbol in seen_syms:
                continue
            selected.append(tup[0])
            seen_syms.add(tup[0].symbol)
        return selected[:top_n], len(eligible)

    scored.sort(key=lambda tup: (tup[0].score, tup[1], tup[0].symbol), reverse=True)
    return [tup[0] for tup in scored[:top_n]], len(eligible)


def _static_fallback_result(
    market: Literal["US", "CRYPTO"],
    *,
    mode: Literal["fallback_static", "static_disabled", "env_override"],
    started: float,
    symbols: list[str] | None = None,
    warning: str | None = None,
) -> ScreenerResult:
    static_syms = list(
        symbols
        if symbols is not None
        else (DEFAULT_US_WATCHLIST if market == "US" else DEFAULT_CRYPTO_WATCHLIST)
    )
    return ScreenerResult(
        market=market,
        symbols=static_syms,
        assets=[],
        universe_scanned_count=len(static_syms),
        shortlist_count=len(static_syms),
        screener_mode=mode,
        duration_ms=round((time.monotonic() - started) * 1000.0, 2),
        cache_hit=False,
        warning=warning,
    )


def screen_market_watchlist(
    market: Literal["US", "CRYPTO"],
    *,
    force_refresh: bool = False,
    settings: Settings | None = None,
    top_n: int | None = None,
    min_threshold: int | None = None,
    us_downloader: Callable[..., Any] | None = None,
    crypto_transport: httpx.BaseTransport | None = None,
    regime: Literal["BULL", "BEAR"] = "BULL",
) -> ScreenerResult:
    """Return Stage-2 shortlisted watchlist for US or CRYPTO with TTL cache and static fallback."""
    started = time.monotonic()
    cfg = settings or get_settings()
    if market == "CRYPTO" and not cfg.enable_crypto_market:
        return ScreenerResult(
            market="CRYPTO",
            symbols=[],
            assets=[],
            universe_scanned_count=0,
            shortlist_count=0,
            screener_mode="decommissioned",
            duration_ms=round((time.monotonic() - started) * 1000.0, 2),
            cache_hit=False,
            warning="Crypto market is decommissioned in v0.9.0; Kairo is US-equities only.",
        )
    effective_regime: Literal["BULL", "BEAR"] = (
        "BEAR"
        if (str(regime).upper() == "BEAR" and cfg.enable_bear_short_playbook)
        else "BULL"
    )
    cache_key = f"{market}:{effective_regime}"

    raw_override = cfg.us_watchlist if market == "US" else cfg.crypto_watchlist
    override = _parse_watchlist_override(raw_override)
    if override:
        return _static_fallback_result(
            market,
            mode="env_override",
            started=started,
            symbols=override,
        )

    if not cfg.enable_dynamic_universe:
        return _static_fallback_result(
            market,
            mode="static_disabled",
            started=started,
        )

    ttl_seconds = max(0.0, float(cfg.dynamic_universe_cache_ttl_minutes) * 60.0)
    if not force_refresh and ttl_seconds > 0.0:
        with _UNIVERSE_CACHE_LOCK:
            cached = _UNIVERSE_CACHE.get(cache_key)
            if cached is not None and (time.monotonic() - cached[0]) <= ttl_seconds:
                return cached[1].model_copy(
                    update={
                        "cache_hit": True,
                        "duration_ms": round((time.monotonic() - started) * 1000.0, 2),
                    }
                )

    effective_top_n = (
        int(top_n)
        if top_n is not None
        else (int(cfg.dynamic_us_top_n) if market == "US" else int(cfg.dynamic_crypto_top_n))
    )
    effective_min_threshold = (
        int(min_threshold)
        if min_threshold is not None
        else int(cfg.dynamic_min_shortlist_threshold)
    )

    try:
        if market == "US":
            assets, scanned_count = screen_us_universe(
                top_n=effective_top_n,
                downloader=us_downloader,
                regime=effective_regime,
            )
        else:
            assets, scanned_count = screen_crypto_universe(
                top_n=effective_top_n,
                transport=crypto_transport,
                regime=effective_regime,
            )
    except Exception as exc:
        msg = f"Dynamic {market} universe screener failed ({exc}); falling back to static watchlist."
        logger.warning(msg)
        return _static_fallback_result(
            market,
            mode="fallback_static",
            started=started,
            warning=msg,
        )

    if len(assets) < effective_min_threshold:
        msg = (
            f"Dynamic {market} universe screener returned {len(assets)} symbols "
            f"(< {effective_min_threshold} minimum); falling back to static watchlist."
        )
        logger.warning(msg)
        return _static_fallback_result(
            market,
            mode="fallback_static",
            started=started,
            warning=msg,
        )

    result = ScreenerResult(
        market=market,
        symbols=[a.symbol for a in assets],
        assets=assets,
        universe_scanned_count=scanned_count,
        shortlist_count=len(assets),
        screener_mode="dynamic",
        duration_ms=round((time.monotonic() - started) * 1000.0, 2),
        cache_hit=False,
        warning=None,
    )

    if ttl_seconds > 0.0:
        with _UNIVERSE_CACHE_LOCK:
            _UNIVERSE_CACHE[cache_key] = (time.monotonic(), result)

    return result


def get_dynamic_watchlist(
    market: Literal["ALL", "US", "CRYPTO"] = "ALL",
    *,
    force_refresh: bool = False,
    settings: Settings | None = None,
    us_top_n: int | None = None,
    crypto_top_n: int | None = None,
    min_threshold: int | None = None,
    us_downloader: Callable[..., Any] | None = None,
    crypto_transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Orchestrate Stage-1/Stage-2 dynamic watchlist discovery for US, CRYPTO, or ALL."""
    started = time.monotonic()
    us_res = (
        screen_market_watchlist(
            "US",
            force_refresh=force_refresh,
            settings=settings,
            top_n=us_top_n,
            min_threshold=min_threshold,
            us_downloader=us_downloader,
        )
        if market in ("ALL", "US")
        else None
    )
    cfg = settings or get_settings()
    crypto_res = (
        screen_market_watchlist(
            "CRYPTO",
            force_refresh=force_refresh,
            settings=cfg,
            top_n=crypto_top_n,
            min_threshold=min_threshold,
            crypto_transport=crypto_transport,
        )
        if (market == "CRYPTO" or (market == "ALL" and cfg.enable_crypto_market))
        else None
    )

    us_syms = us_res.symbols if us_res is not None else []
    crypto_syms = crypto_res.symbols if crypto_res is not None else []
    return {
        "us": us_syms,
        "crypto": crypto_syms,
        "us_result": us_res.model_dump() if us_res is not None else None,
        "crypto_result": crypto_res.model_dump() if crypto_res is not None else None,
        "us_count": len(us_syms),
        "crypto_count": len(crypto_syms),
        "total_shortlist_count": len(us_syms) + len(crypto_syms),
        "duration_ms": round((time.monotonic() - started) * 1000.0, 2),
    }
