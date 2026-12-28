from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

import pandas as pd
import yfinance as yf

WAVE5_DIR = Path(__file__).resolve().parent
SKILLS_RD_DIR = WAVE5_DIR.parent
CACHE_DIR = SKILLS_RD_DIR / "cache"
WAVE5_CACHE_DIR = CACHE_DIR / "wave5"

ETF_CACHE_PATH = WAVE5_CACHE_DIR / "wave5_etf_macro_2011.json"
EXPANDED_OHLCV_CACHE_PATH = CACHE_DIR / "ob02_expanded_ohlcv.json"

WAVE5_ETF_TICKERS: tuple[str, ...] = (
    "TIP",
    "SPY",
    "QQQ",
    "GLD",
    "DBC",
    "^VIX",
    "^VIX3M",
    "RSP",
)
ETF_START_DATE = "2011-01-01"


def _df_to_bars(df: pd.DataFrame | None) -> list[dict[str, Any]]:
    if df is None or getattr(df, "empty", True):
        return []
    out: list[dict[str, Any]] = []
    for idx, row in df.iterrows():
        try:
            ts = pd.Timestamp(idx)
            if ts.tzinfo is None:
                ts = ts.tz_localize("UTC")
            else:
                ts = ts.tz_convert("UTC")
            o_val = float(row["Open"])
            h_val = float(row["High"])
            l_val = float(row["Low"])
            c_val = float(row["Close"])
            v_val = float(row["Volume"]) if pd.notna(row.get("Volume")) else 0.0
            if not (
                pd.notna(c_val)
                and c_val > 0
                and pd.notna(o_val)
                and o_val > 0
                and pd.notna(h_val)
                and pd.notna(l_val)
            ):
                continue
            out.append(
                {
                    "timestamp": ts.isoformat(),
                    "open": o_val,
                    "high": h_val,
                    "low": l_val,
                    "close": c_val,
                    "volume": max(0.0, v_val),
                }
            )
        except Exception:
            continue
    return out


def bars_to_df(bars: list[dict[str, Any]]) -> pd.DataFrame:
    df = pd.DataFrame(bars)
    df["date"] = df["timestamp"].astype(str).str[:10]
    df = df.drop_duplicates(subset=["date"], keep="last").sort_values("date").reset_index(drop=True)
    for col in ("open", "high", "low", "close", "volume"):
        df[col] = df[col].astype(float)
    return df.set_index("date")


def load_or_fetch_wave5_etfs(*, refresh: bool = False) -> dict[str, pd.DataFrame]:
    """Load or download daily auto-adjusted OHLCV (2011-01-01..latest) for Wave 5 ETFs/indices."""
    WAVE5_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if ETF_CACHE_PATH.exists() and not refresh:
        raw = json.loads(ETF_CACHE_PATH.read_text(encoding="utf-8"))
        series = {k: bars_to_df(v) for k, v in (raw.get("series") or {}).items() if v}
        missing = [t for t in WAVE5_ETF_TICKERS if t not in series]
        if not missing:
            return series

    print(f"[WAVE5 DATA] Fetching {list(WAVE5_ETF_TICKERS)} from {ETF_START_DATE} via yfinance...")
    payload_series: dict[str, list[dict[str, Any]]] = {}
    missing: list[str] = []
    for sym in WAVE5_ETF_TICKERS:
        try:
            df = yf.Ticker(sym).history(start=ETF_START_DATE, interval="1d", auto_adjust=True)
            bars = _df_to_bars(df)
            if len(bars) < 2000:
                print(f"  WARN: {sym} returned only {len(bars)} bars")
            if bars:
                payload_series[sym] = bars
                print(f"  {sym}: {len(bars)} bars ({bars[0]['timestamp'][:10]}..{bars[-1]['timestamp'][:10]})")
            else:
                missing.append(sym)
        except Exception as exc:
            print(f"  ERROR: {sym} fetch failed: {exc}")
            missing.append(sym)

    if missing:
        raise RuntimeError(f"Failed to download required Wave 5 tickers: {missing}")

    ETF_CACHE_PATH.write_text(
        json.dumps(
            {
                "meta": {
                    "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
                    "start_date": ETF_START_DATE,
                    "auto_adjust": True,
                    "counts": {k: len(v) for k, v in payload_series.items()},
                    "ranges": {
                        k: [v[0]["timestamp"][:10], v[-1]["timestamp"][:10]]
                        for k, v in payload_series.items()
                    },
                },
                "series": payload_series,
            }
        ),
        encoding="utf-8",
    )
    print(f"[WAVE5 DATA] Cached {ETF_CACHE_PATH}")
    return {k: bars_to_df(v) for k, v in payload_series.items()}


def load_expanded_equities() -> dict[str, pd.DataFrame]:
    """Load the cached 722+ US equities OHLCV from backend/skills_rd/cache/ob02_expanded_ohlcv.json."""
    if not EXPANDED_OHLCV_CACHE_PATH.exists():
        raise FileNotFoundError(f"Missing expanded equity cache: {EXPANDED_OHLCV_CACHE_PATH}")
    raw = json.loads(EXPANDED_OHLCV_CACHE_PATH.read_text(encoding="utf-8"))
    us_1d = raw.get("us_1d") or {}
    return {sym.upper(): bars_to_df(bars) for sym, bars in us_1d.items() if bars}
