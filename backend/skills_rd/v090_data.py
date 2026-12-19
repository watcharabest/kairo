from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import math
from pathlib import Path
from statistics import median
import sys
import time
from typing import Any

import httpx

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.engine.regime_gate import evaluate_macro_regime  # noqa: E402
from app.services.market_data import (  # noqa: E402
    BINANCE_KLINES_URL,
    DEFAULT_CRYPTO_WATCHLIST,
    DEFAULT_US_WATCHLIST,
    _normalize_candles,
    fetch_us_candles_batch,
)

OUTPUT_DIR = Path(__file__).resolve().parent / "output"
CACHE_V090_PATH = OUTPUT_DIR / "ohlcv_cache_v090.json"
CACHE_V081_PATH = OUTPUT_DIR / "ohlcv_cache_v081.json"

IS_START_ISO = "2024-04-01"
IS_END_ISO = "2025-12-31"
OOS_START_ISO = "2026-01-01"
OOS_END_ISO = "2026-12-19"


def fetch_binance_klines_paginated(
    symbol: str,
    *,
    interval: str = "1d",
    target_bars: int = 1100,
    timeout: float = 15.0,
) -> list[dict[str, Any]]:
    """Paginate Binance Public REST /api/v3/klines backwards using endTime."""
    sym = symbol.upper().strip()
    all_rows: list[dict[str, Any]] = []
    end_time_ms: int | None = None
    pages = max(1, math.ceil(target_bars / 1000))

    with httpx.Client(timeout=timeout) as client:
        for _ in range(pages):
            params: dict[str, Any] = {
                "symbol": sym,
                "interval": interval,
                "limit": 1000,
            }
            if end_time_ms is not None:
                params["endTime"] = end_time_ms
            resp = client.get(BINANCE_KLINES_URL, params=params)
            resp.raise_for_status()
            raw = resp.json()
            if not isinstance(raw, list) or not raw:
                break

            page_rows: list[dict[str, Any]] = []
            oldest_open_ms: int | None = None
            for kline in raw:
                if not isinstance(kline, (list, tuple)) or len(kline) < 6:
                    continue
                try:
                    open_ms = int(kline[0])
                    ts = datetime.fromtimestamp(open_ms / 1000.0, tz=timezone.utc).isoformat()
                except (TypeError, ValueError, OSError):
                    continue
                if oldest_open_ms is None or open_ms < oldest_open_ms:
                    oldest_open_ms = open_ms
                page_rows.append(
                    {
                        "timestamp": ts,
                        "open": kline[1],
                        "high": kline[2],
                        "low": kline[3],
                        "close": kline[4],
                        "volume": kline[5],
                    }
                )
            all_rows.extend(page_rows)
            if len(raw) < 1000 or oldest_open_ms is None:
                break
            end_time_ms = oldest_open_ms - 1
            time.sleep(0.08)

    return _normalize_candles(all_rows)


def load_or_fetch_v090_data(*, refresh: bool = False) -> dict[str, Any]:
    """Load cached 3-year US 1D and Crypto 1D dataset, or fetch and persist."""
    if CACHE_V090_PATH.exists() and not refresh:
        return json.loads(CACHE_V090_PATH.read_text(encoding="utf-8"))

    us_syms = list(dict.fromkeys(list(DEFAULT_US_WATCHLIST) + ["SPY"]))
    print(f"[DATA] Fetching {len(us_syms)} US 1D symbols (period=3y) via yfinance...")
    us_data, us_errs, us_sec = fetch_us_candles_batch(us_syms, period="3y", interval="1d")
    print(f"[DATA] US 1D fetched {len(us_data)}/{len(us_syms)} in {us_sec:.1f}s (errors={len(us_errs)})")

    crypto_syms = list(DEFAULT_CRYPTO_WATCHLIST)
    print(f"[DATA] Fetching {len(crypto_syms)} Crypto 1D symbols (target_bars=1100) via Binance REST...")
    crypto_1d: dict[str, list[dict[str, Any]]] = {}
    crypto_errs: dict[str, str] = {}

    def _fetch_one_1d(sym: str) -> tuple[str, list[dict[str, Any]], str | None]:
        try:
            rows = fetch_binance_klines_paginated(sym, interval="1d", target_bars=1100)
            if not rows:
                return sym, [], "empty"
            return sym, rows, None
        except Exception as exc:
            return sym, [], str(exc)

    with ThreadPoolExecutor(max_workers=4) as pool:
        for sym, rows, err in pool.map(_fetch_one_1d, crypto_syms):
            if err is not None:
                crypto_errs[sym] = err
            else:
                crypto_1d[sym] = rows

    print(f"[DATA] Crypto 1D fetched {len(crypto_1d)}/{len(crypto_syms)} (errors={len(crypto_errs)})")

    payload: dict[str, Any] = {
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "us_1d": us_data,
        "us_errors": us_errs,
        "crypto_1d": crypto_1d,
        "crypto_errors": crypto_errs,
    }
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_V090_PATH.write_text(json.dumps(payload), encoding="utf-8")
    return payload


def load_v081_crypto_4h_subset() -> dict[str, list[dict[str, Any]]]:
    """Optionally load cached Crypto 4H subset from v0.8.1 cache for parity reference."""
    if not CACHE_V081_PATH.exists():
        return {}
    try:
        raw = json.loads(CACHE_V081_PATH.read_text(encoding="utf-8"))
        return dict(raw.get("crypto_4h") or {})
    except Exception:
        return {}


def _count_regime_days(
    market: str,
    bench_candles: list[dict[str, Any]],
    start_iso: str,
    end_iso: str,
) -> dict[str, Any]:
    bull = 0
    bear = 0
    for idx in range(len(bench_candles)):
        ts = str(bench_candles[idx].get("timestamp") or "")[:10]
        if ts < start_iso or ts > end_iso:
            continue
        info = evaluate_macro_regime(market, bench_candles[: idx + 1])  # type: ignore[arg-type]
        if info.get("allow_longs"):
            bull += 1
        else:
            bear += 1
    total = bull + bear
    return {
        "total_days": total,
        "bull_days": bull,
        "bear_days": bear,
        "bull_pct": round((bull / total) * 100.0, 1) if total > 0 else 0.0,
    }


def audit_dataset(data: dict[str, Any]) -> dict[str, Any]:
    """Produce a transparent audit of symbol coverage, date ranges, and regime splits."""
    us_all: dict[str, list[dict[str, Any]]] = data.get("us_1d") or {}
    crypto_all: dict[str, list[dict[str, Any]]] = data.get("crypto_1d") or {}
    us_uni = {k: v for k, v in us_all.items() if k in DEFAULT_US_WATCHLIST}

    def _summarize_universe(uni: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
        if not uni:
            return {"symbol_count": 0}
        lengths = {sym: len(bars) for sym, bars in uni.items()}
        max_len = max(lengths.values())
        min_len = min(lengths.values())
        med_len = int(median(lengths.values()))
        earliest = min(str(bars[0]["timestamp"])[:10] for bars in uni.values() if bars)
        latest = max(str(bars[-1]["timestamp"])[:10] for bars in uni.values() if bars)
        short_syms = [
            {"symbol": sym, "bars": n, "first_date": str(uni[sym][0]["timestamp"])[:10]}
            for sym, n in sorted(lengths.items())
            if n < int(0.95 * max_len)
        ]
        return {
            "symbol_count": len(uni),
            "min_bars": min_len,
            "median_bars": med_len,
            "max_bars": max_len,
            "earliest_date": earliest,
            "latest_date": latest,
            "short_history_symbols": short_syms,
        }

    spy = us_all.get("SPY") or []
    btc = crypto_all.get("BTCUSDT") or []

    return {
        "fetched_at": data.get("fetched_at"),
        "is_window": f"{IS_START_ISO} to {IS_END_ISO}",
        "oos_window": f"{OOS_START_ISO} to {OOS_END_ISO}",
        "us_1d": _summarize_universe(us_uni),
        "crypto_1d": _summarize_universe(crypto_all),
        "us_errors": data.get("us_errors") or {},
        "crypto_errors": data.get("crypto_errors") or {},
        "spy_regime_is": _count_regime_days("US", spy, IS_START_ISO, IS_END_ISO),
        "spy_regime_oos": _count_regime_days("US", spy, OOS_START_ISO, OOS_END_ISO),
        "btc_regime_is": _count_regime_days("CRYPTO", btc, IS_START_ISO, IS_END_ISO),
        "btc_regime_oos": _count_regime_days("CRYPTO", btc, OOS_START_ISO, OOS_END_ISO),
    }
