from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import logging
import math
import threading
import time
from typing import Any, Callable, Literal

import httpx
import pandas as pd
import yfinance as yf

from app.core.config import Settings, get_settings
from app.services.finnhub_client import get_us_quote, is_finnhub_configured

logger = logging.getLogger(__name__)

_US_ASSET_CLASSES = ("US", "US_EQUITY", "EQUITY", "STOCK", "ETF")

_PRICE_CACHE_LOCK = threading.Lock()
_PRICE_CACHE: dict[tuple[str, str], tuple[float, float | None]] = {}
DEFAULT_PRICE_CACHE_TTL_SECONDS = 60.0

_CANDLES_CACHE_LOCK = threading.Lock()
_CANDLES_CACHE: dict[tuple[str, str], tuple[float, list[dict[str, Any]]]] = {}
US_CANDLES_CACHE_TTL_SECONDS = 5.0 * 60.0  # 5 minutes
CRYPTO_CANDLES_CACHE_TTL_SECONDS = 2.0 * 60.0  # 2 minutes

BINANCE_KLINES_URL = "https://api.binance.com/api/v3/klines"
BINANCE_TICKER_PRICE_URL = "https://api.binance.com/api/v3/ticker/price"

DEFAULT_US_WATCHLIST: list[str] = [
    "AAPL",
    "MSFT",
    "NVDA",
    "AMZN",
    "GOOGL",
    "META",
    "AVGO",
    "AMD",
    "TSM",
    "ORCL",
    "CRM",
    "NFLX",
    "PLTR",
    "JPM",
    "V",
    "MA",
    "GS",
    "BAC",
    "LLY",
    "UNH",
    "JNJ",
    "ABBV",
    "TSLA",
    "COST",
    "WMT",
    "HD",
    "MCD",
    "XOM",
    "CVX",
    "CAT",
    "GE",
    "UBER",
    "LIN",
    "NEE",
    "DIS",
]

DEFAULT_CRYPTO_WATCHLIST: list[str] = [
    "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
    "BNBUSDT",
    "XRPUSDT",
    "ADAUSDT",
    "DOGEUSDT",
    "AVAXUSDT",
    "LINKUSDT",
    "DOTUSDT",
    "SUIUSDT",
    "NEARUSDT",
    "UNIUSDT",
    "AAVEUSDT",
    "LTCUSDT",
    "BCHUSDT",
    "APTUSDT",
    "ARBUSDT",
    "OPUSDT",
    "ATOMUSDT",
]


def _parse_watchlist_override(raw: str | None) -> list[str]:
    if not raw:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for item in raw.split(","):
        sym = item.strip().upper()
        if sym and sym not in seen:
            seen.add(sym)
            out.append(sym)
    return out


def get_watchlist(
    market: Literal["US", "CRYPTO"],
    settings: Settings | None = None,
) -> list[str]:
    """Return configured watchlist for market, honoring optional env override."""
    cfg = settings or get_settings()
    raw = cfg.us_watchlist if market == "US" else cfg.crypto_watchlist
    override = _parse_watchlist_override(raw)
    if override:
        return override
    return list(DEFAULT_US_WATCHLIST if market == "US" else DEFAULT_CRYPTO_WATCHLIST)


def _normalize_candles(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Validate, deduplicate by timestamp, and sort candles ascending."""
    by_ts: dict[str, dict[str, Any]] = {}
    for row in rows:
        ts = str(row.get("timestamp") or "").strip()
        if not ts:
            continue
        try:
            open_p = float(row["open"])
            high_p = float(row["high"])
            low_p = float(row["low"])
            close_p = float(row["close"])
            volume = float(row.get("volume", 0.0))
        except (KeyError, TypeError, ValueError):
            continue
        if not all(
            math.isfinite(v) for v in (open_p, high_p, low_p, close_p, volume)
        ):
            continue
        if close_p <= 0.0 or high_p <= 0.0 or low_p <= 0.0:
            continue
        by_ts[ts] = {
            "timestamp": ts,
            "open": open_p,
            "high": high_p,
            "low": low_p,
            "close": close_p,
            "volume": max(0.0, volume),
        }
    return [by_ts[k] for k in sorted(by_ts.keys())]


def _index_to_iso(idx: Any) -> str:
    if isinstance(idx, pd.Timestamp):
        ts = idx.tz_convert("UTC") if idx.tzinfo is not None else idx.tz_localize("UTC")
        return ts.isoformat()
    if isinstance(idx, datetime):
        dt = idx.astimezone(timezone.utc) if idx.tzinfo is not None else idx.replace(tzinfo=timezone.utc)
        return dt.isoformat()
    return str(idx)


def _df_to_candles(df: pd.DataFrame) -> list[dict[str, Any]]:
    """Convert a yfinance OHLCV DataFrame into normalized ascending candle dicts."""
    if df is None or getattr(df, "empty", True):
        return []
    frame = df
    if isinstance(frame.columns, pd.MultiIndex):
        frame = frame.copy()
        frame.columns = [col[0] for col in frame.columns]
    rows: list[dict[str, Any]] = []
    for idx, rec in frame.iterrows():
        rows.append(
            {
                "timestamp": _index_to_iso(idx),
                "open": rec.get("Open"),
                "high": rec.get("High"),
                "low": rec.get("Low"),
                "close": rec.get("Close"),
                "volume": rec.get("Volume", 0.0),
            }
        )
    return _normalize_candles(rows)


def fetch_us_candles(
    symbol: str,
    period: str = "6mo",
    interval: str = "1d",
    timeout: float = 15.0,
) -> list[dict[str, Any]]:
    """Fetch normalized OHLCV candles for a US equity/ETF via yfinance."""
    ticker = yf.Ticker(symbol.upper().strip())
    try:
        df = ticker.history(
            period=period,
            interval=interval,
            auto_adjust=True,
            timeout=timeout,
        )
    except TypeError:
        df = ticker.history(period=period, interval=interval, auto_adjust=True)

    return _df_to_candles(df)


def fetch_us_candles_batch(
    symbols: list[str],
    *,
    period: str = "6mo",
    interval: str = "1d",
    chunk_size: int = 12,
    max_retries: int = 2,
    timeout: float = 15.0,
    single_fetcher: Callable[[str], list[dict[str, Any]]] | None = None,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, str], float]:
    """Fetch US OHLCV candles in chunks with retry/backoff and per-symbol error isolation."""
    started = time.monotonic()
    clean_symbols = list(dict.fromkeys(s.upper().strip() for s in symbols if s and s.strip()))
    if not clean_symbols:
        return {}, {}, 0.0

    universe: dict[str, list[dict[str, Any]]] = {}
    errors: dict[str, str] = {}

    if single_fetcher is not None:
        workers = max(1, min(6, len(clean_symbols)))

        def _run_one(sym: str) -> tuple[str, list[dict[str, Any]], str | None]:
            try:
                rows = single_fetcher(sym)
                if not rows:
                    return sym, [], "empty candle series returned"
                return sym, rows, None
            except Exception as exc:
                return sym, [], str(exc)

        if workers == 1:
            results = [_run_one(s) for s in clean_symbols]
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                results = list(pool.map(_run_one, clean_symbols))
        for sym, rows, err in results:
            if err is not None:
                errors[sym] = err
            else:
                universe[sym] = rows
        elapsed = round(time.monotonic() - started, 3)
        logger.info("fetched %d/%d US in %.2fs", len(universe), len(clean_symbols), elapsed)
        return universe, errors, elapsed

    step = max(1, int(chunk_size))
    for i in range(0, len(clean_symbols), step):
        chunk = clean_symbols[i : i + step]
        df_chunk: pd.DataFrame | None = None
        for attempt in range(max(1, int(max_retries))):
            try:
                df_chunk = yf.download(
                    tickers=" ".join(chunk),
                    period=period,
                    interval=interval,
                    auto_adjust=True,
                    group_by="ticker",
                    threads=True,
                    progress=False,
                    timeout=timeout,
                )
                if df_chunk is not None and not getattr(df_chunk, "empty", True):
                    break
            except Exception as exc:
                logger.warning("US chunk download attempt %d failed (%s): %s", attempt + 1, chunk, exc)
                if attempt + 1 < max_retries:
                    time.sleep(0.5 * (attempt + 1))

        missing_in_chunk: list[str] = []
        if df_chunk is not None and not getattr(df_chunk, "empty", True):
            is_multi = isinstance(df_chunk.columns, pd.MultiIndex)
            for sym in chunk:
                try:
                    if is_multi and sym in df_chunk.columns.get_level_values(0):
                        sub_df = df_chunk[sym].dropna(how="all")
                        rows = _df_to_candles(sub_df)
                    elif len(chunk) == 1 and not is_multi:
                        rows = _df_to_candles(df_chunk)
                    else:
                        rows = []
                    if rows:
                        universe[sym] = rows
                    else:
                        missing_in_chunk.append(sym)
                except Exception:
                    missing_in_chunk.append(sym)
        else:
            missing_in_chunk = list(chunk)

        for sym in missing_in_chunk:
            try:
                rows = fetch_us_candles(sym, period=period, interval=interval, timeout=timeout)
                if rows:
                    universe[sym] = rows
                else:
                    errors[sym] = "empty candle series returned"
            except Exception as exc:
                errors[sym] = str(exc)

    elapsed = round(time.monotonic() - started, 3)
    logger.info("fetched %d/%d US in %.2fs", len(universe), len(clean_symbols), elapsed)
    return universe, errors, elapsed


def fetch_crypto_candles_batch(
    symbols: list[str],
    *,
    interval: str = "4h",
    limit: int = 200,
    max_workers: int = 6,
    timeout: float = 10.0,
    single_fetcher: Callable[[str], list[dict[str, Any]]] | None = None,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, str], float]:
    """Fetch Crypto OHLCV candles in bounded parallel workers with per-symbol isolation."""
    started = time.monotonic()
    clean_symbols = list(dict.fromkeys(s.upper().strip() for s in symbols if s and s.strip()))
    if not clean_symbols:
        return {}, {}, 0.0

    universe: dict[str, list[dict[str, Any]]] = {}
    errors: dict[str, str] = {}
    workers = max(1, min(int(max_workers), len(clean_symbols)))

    def _run_one(sym: str) -> tuple[str, list[dict[str, Any]], str | None]:
        last_err: str | None = None
        for attempt in range(2):
            try:
                rows = (
                    single_fetcher(sym)
                    if single_fetcher is not None
                    else fetch_crypto_candles(sym, interval=interval, limit=limit, timeout=timeout)
                )
                if rows:
                    return sym, rows, None
                last_err = "empty candle series returned"
            except Exception as exc:
                last_err = str(exc)
            if attempt == 0:
                time.sleep(0.25)
        return sym, [], last_err or "unknown fetch error"

    if workers == 1:
        results = [_run_one(s) for s in clean_symbols]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(_run_one, clean_symbols))

    for sym, rows, err in results:
        if err is not None:
            errors[sym] = err
        else:
            universe[sym] = rows

    elapsed = round(time.monotonic() - started, 3)
    logger.info("fetched %d/%d Crypto in %.2fs", len(universe), len(clean_symbols), elapsed)
    return universe, errors, elapsed


def fetch_crypto_candles(
    symbol: str,
    interval: str = "4h",
    limit: int = 200,
    timeout: float = 10.0,
    transport: httpx.BaseTransport | None = None,
) -> list[dict[str, Any]]:
    """Fetch normalized OHLCV candles from Binance Public REST /api/v3/klines."""
    params = {
        "symbol": symbol.upper().strip(),
        "interval": interval,
        "limit": max(1, min(1000, int(limit))),
    }
    with httpx.Client(timeout=timeout, transport=transport) as client:
        resp = client.get(BINANCE_KLINES_URL, params=params)
        resp.raise_for_status()
        raw = resp.json()

    if not isinstance(raw, list):
        return []

    rows: list[dict[str, Any]] = []
    for kline in raw:
        if not isinstance(kline, (list, tuple)) or len(kline) < 6:
            continue
        try:
            open_ms = int(kline[0])
            ts = datetime.fromtimestamp(open_ms / 1000.0, tz=timezone.utc).isoformat()
        except (TypeError, ValueError, OSError):
            continue
        rows.append(
            {
                "timestamp": ts,
                "open": kline[1],
                "high": kline[2],
                "low": kline[3],
                "close": kline[4],
                "volume": kline[5],
            }
        )
    return _normalize_candles(rows)


def fetch_benchmark_candles(
    market: Literal["US", "CRYPTO"],
) -> list[dict[str, Any]]:
    """Fetch daily benchmark candles (SPY for US, BTCUSDT for CRYPTO) for EMA90 regime check."""
    if market == "US":
        return fetch_us_candles("SPY", period="9mo", interval="1d")
    return fetch_crypto_candles("BTCUSDT", interval="1d", limit=150)


def _positive_finite_float(raw: Any) -> float | None:
    if raw is None:
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    return val if math.isfinite(val) and val > 0.0 else None


def fetch_latest_price(
    symbol: str,
    asset_class: str,
    *,
    timeout: float = 5.0,
    transport: httpx.BaseTransport | None = None,
) -> float | None:
    """Fetch freshest market quote for US equity (yfinance) or Crypto (Binance).

    Never raises on network errors, timeouts, or missing data; returns None instead.
    """
    clean_symbol = symbol.upper().strip()
    if not clean_symbol:
        return None

    asset_norm = asset_class.upper().strip()
    clamped_timeout = max(0.5, min(float(timeout), 5.0))

    try:
        if asset_norm in ("US", "US_EQUITY", "EQUITY", "STOCK", "ETF"):
            ticker = yf.Ticker(clean_symbol)
            fast_info = getattr(ticker, "fast_info", None)
            if fast_info is not None:
                for key in ("last_price", "lastPrice", "regularMarketPrice"):
                    candidate = None
                    if isinstance(fast_info, dict):
                        candidate = fast_info.get(key)
                    else:
                        try:
                            candidate = fast_info.get(key)  # type: ignore[union-attr]
                        except Exception:
                            candidate = getattr(fast_info, key, None)
                    price = _positive_finite_float(candidate)
                    if price is not None:
                        return price

            try:
                df = ticker.history(
                    period="5d",
                    interval="1d",
                    auto_adjust=True,
                    timeout=clamped_timeout,
                )
            except TypeError:
                df = ticker.history(period="5d", interval="1d", auto_adjust=True)
            if df is not None and not getattr(df, "empty", True):
                close_col = df["Close"]
                if hasattr(close_col, "dropna"):
                    close_col = close_col.dropna()
                if len(close_col) > 0:
                    last_val = close_col.iloc[-1]
                    if hasattr(last_val, "iloc"):
                        last_val = last_val.iloc[0]
                    return _positive_finite_float(last_val)
            return None

        if asset_norm == "CRYPTO":
            with httpx.Client(timeout=clamped_timeout, transport=transport) as client:
                resp = client.get(
                    BINANCE_TICKER_PRICE_URL,
                    params={"symbol": clean_symbol},
                )
                resp.raise_for_status()
                payload = resp.json()
            if isinstance(payload, dict):
                return _positive_finite_float(payload.get("price"))
            return None

        logger.warning(
            "Unsupported asset_class '%s' for latest price fetch on %s.",
            asset_class,
            clean_symbol,
        )
        return None
    except Exception as exc:
        logger.warning(
            "Latest price fetch failed for %s (%s): %s",
            clean_symbol,
            asset_norm,
            exc,
        )
        return None


def clear_price_cache() -> None:
    """Clear the in-memory live quote cache (useful for tests)."""
    with _PRICE_CACHE_LOCK:
        _PRICE_CACHE.clear()


def clear_candles_cache() -> None:
    """Clear the in-memory OHLCV candles TTL cache (useful for tests)."""
    with _CANDLES_CACHE_LOCK:
        _CANDLES_CACHE.clear()


def fetch_market_candles_cached(
    symbol: str,
    market: Literal["US", "CRYPTO"],
    *,
    ttl_seconds: float | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Fetch OHLCV candles (US 1d / Crypto 4h) with a thread-safe in-memory TTL cache.

    Returns (candles, cached_hit).
    """
    clean_symbol = str(symbol or "").upper().strip()
    clean_market: Literal["US", "CRYPTO"] = "CRYPTO" if str(market).upper().strip() == "CRYPTO" else "US"
    if not clean_symbol:
        return [], False

    effective_ttl = (
        float(ttl_seconds)
        if ttl_seconds is not None
        else (
            US_CANDLES_CACHE_TTL_SECONDS
            if clean_market == "US"
            else CRYPTO_CANDLES_CACHE_TTL_SECONDS
        )
    )
    cache_key = (clean_symbol, clean_market)
    now_mono = time.monotonic()

    if effective_ttl > 0.0:
        with _CANDLES_CACHE_LOCK:
            cached = _CANDLES_CACHE.get(cache_key)
            if cached is not None and (now_mono - cached[0]) <= effective_ttl:
                return [dict(c) for c in cached[1]], True

    if clean_market == "US":
        rows = fetch_us_candles(clean_symbol, period="1y", interval="1d")
    else:
        rows = fetch_crypto_candles(clean_symbol, interval="4h", limit=260)

    store_ts = time.monotonic()
    with _CANDLES_CACHE_LOCK:
        _CANDLES_CACHE[cache_key] = (store_ts, [dict(c) for c in rows])
    return rows, False


def fetch_latest_prices_batch(
    items: list[tuple[str, str]],
    *,
    ttl_seconds: float = DEFAULT_PRICE_CACHE_TTL_SECONDS,
    timeout: float = 3.0,
    max_workers: int = 6,
    fetcher: Callable[[str, str], float | None] | None = None,
) -> dict[tuple[str, str], float | None]:
    """Fetch latest prices for unique (symbol, market) pairs in parallel with short TTL cache.

    When ttl_seconds <= 0, bypasses cache read (always fetches fresh quotes) and refreshes cache.
    """
    unique_keys: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for raw_sym, raw_mkt in items:
        sym = str(raw_sym or "").upper().strip()
        mkt = str(raw_mkt or "US").upper().strip() or "US"
        if not sym:
            continue
        key = (sym, mkt)
        if key not in seen:
            seen.add(key)
            unique_keys.append(key)

    if not unique_keys:
        return {}

    now_mono = time.monotonic()
    results: dict[tuple[str, str], float | None] = {}
    to_fetch: list[tuple[str, str]] = []

    if ttl_seconds > 0.0:
        with _PRICE_CACHE_LOCK:
            for key in unique_keys:
                cached = _PRICE_CACHE.get(key)
                if cached is not None and (now_mono - cached[0]) <= ttl_seconds:
                    results[key] = cached[1]
                else:
                    to_fetch.append(key)
    else:
        to_fetch = list(unique_keys)

    if not to_fetch:
        return results

    def _fetch_one(key: tuple[str, str]) -> tuple[tuple[str, str], float | None]:
        sym, mkt = key
        try:
            if fetcher is not None:
                val = fetcher(sym, mkt)
            elif mkt in _US_ASSET_CLASSES and is_finnhub_configured():
                val = get_us_quote(sym, timeout=timeout)
                if _positive_finite_float(val) is None:
                    val = fetch_latest_price(sym, mkt, timeout=timeout)
            else:
                val = fetch_latest_price(sym, mkt, timeout=timeout)
            return key, _positive_finite_float(val)
        except Exception as exc:
            logger.warning("Batch price fetch failed for %s (%s): %s", sym, mkt, exc)
            return key, None

    workers = max(1, min(max_workers, len(to_fetch)))
    if workers == 1:
        fetched_pairs = [_fetch_one(k) for k in to_fetch]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            fetched_pairs = list(pool.map(_fetch_one, to_fetch))

    store_ts = time.monotonic()
    with _PRICE_CACHE_LOCK:
        for key, price in fetched_pairs:
            results[key] = price
            _PRICE_CACHE[key] = (store_ts, price)

    return results
