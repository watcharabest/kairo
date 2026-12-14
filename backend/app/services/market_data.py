from __future__ import annotations

from datetime import datetime, timezone
import logging
import math
from typing import Any, Literal

import httpx
import pandas as pd
import yfinance as yf

logger = logging.getLogger(__name__)

BINANCE_KLINES_URL = "https://api.binance.com/api/v3/klines"
BINANCE_TICKER_PRICE_URL = "https://api.binance.com/api/v3/ticker/price"

DEFAULT_US_WATCHLIST: list[str] = [
    "AAPL",
    "MSFT",
    "NVDA",
    "META",
    "AMZN",
    "AMD",
    "AVGO",
    "NFLX",
]

DEFAULT_CRYPTO_WATCHLIST: list[str] = [
    "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
    "BNBUSDT",
    "LINKUSDT",
    "AVAXUSDT",
]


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

    if df is None or getattr(df, "empty", True):
        return []

    if isinstance(df.columns, pd.MultiIndex):
        df = df.copy()
        df.columns = [col[0] for col in df.columns]

    rows: list[dict[str, Any]] = []
    for idx, rec in df.iterrows():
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
