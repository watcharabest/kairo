from __future__ import annotations

from datetime import datetime, timezone
import math
from typing import Any, Literal

import httpx
import pandas as pd
import yfinance as yf

BINANCE_KLINES_URL = "https://api.binance.com/api/v3/klines"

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
