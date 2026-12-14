from __future__ import annotations

from datetime import datetime, timezone
import math
from typing import Any

from app.engine.rules.ema_pullback import compute_ema


def _parse_unix_seconds(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        if not math.isfinite(float(raw)):
            return None
        val = int(raw)
        # Handle millisecond timestamps gracefully if ever passed
        if val > 10_000_000_000:
            val //= 1000
        return val if val > 0 else None
    if isinstance(raw, datetime):
        dt = raw.astimezone(timezone.utc) if raw.tzinfo is not None else raw.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    text = str(raw).strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            dt = dt.astimezone(timezone.utc)
        return int(dt.timestamp())
    except ValueError:
        try:
            num = float(text)
            if math.isfinite(num) and num > 0:
                val = int(num)
                return val // 1000 if val > 10_000_000_000 else val
        except ValueError:
            return None
    return None


def format_chart_candles(
    candles: list[dict[str, Any]],
    *,
    limit: int = 90,
) -> list[dict[str, Any]]:
    """Format OHLCV candles with EMA20/EMA50 for TradingView Lightweight Charts v5.

    - Strictly sorted ascending by Unix epoch seconds (`time: int`).
    - Zero duplicate timestamps (deduplicated by `time`, keeping latest entry).
    - Computes EMA20 and EMA50 on the full sorted close history before slicing to `limit`.
    """
    deduped: dict[int, dict[str, float]] = {}
    for row in candles:
        if not isinstance(row, dict):
            continue
        ts = _parse_unix_seconds(row.get("time") if "time" in row else row.get("timestamp"))
        if ts is None:
            continue
        try:
            open_p = float(row["open"])
            high_p = float(row["high"])
            low_p = float(row["low"])
            close_p = float(row["close"])
            volume = float(row.get("volume", 0.0))
        except (KeyError, TypeError, ValueError):
            continue
        if not all(math.isfinite(v) for v in (open_p, high_p, low_p, close_p, volume)):
            continue
        if open_p <= 0.0 or high_p <= 0.0 or low_p <= 0.0 or close_p <= 0.0:
            continue
        deduped[ts] = {
            "open": open_p,
            "high": high_p,
            "low": low_p,
            "close": close_p,
            "volume": max(0.0, volume),
        }

    if not deduped:
        return []

    sorted_times = sorted(deduped.keys())
    closes = [deduped[t]["close"] for t in sorted_times]
    ema20_series = compute_ema(closes, 20)
    ema50_series = compute_ema(closes, 50)

    bars: list[dict[str, Any]] = []
    for idx, ts in enumerate(sorted_times):
        bar = deduped[ts]
        ema20_val = round(ema20_series[idx - 19], 4) if ema20_series and idx >= 19 else None
        ema50_val = round(ema50_series[idx - 49], 4) if ema50_series and idx >= 49 else None
        bars.append(
            {
                "time": ts,
                "open": round(bar["open"], 4),
                "high": round(bar["high"], 4),
                "low": round(bar["low"], 4),
                "close": round(bar["close"], 4),
                "volume": round(bar["volume"], 4),
                "ema20": ema20_val,
                "ema50": ema50_val,
            }
        )

    clamped_limit = max(1, int(limit))
    return bars[-clamped_limit:]
