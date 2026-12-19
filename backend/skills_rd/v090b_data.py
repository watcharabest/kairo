from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.engine.regime_gate import evaluate_macro_regime  # noqa: E402
from app.services.market_data import (  # noqa: E402
    DEFAULT_CRYPTO_WATCHLIST,
    DEFAULT_US_WATCHLIST,
    fetch_us_candles_batch,
)
from skills_rd.v090_data import (  # noqa: E402
    CACHE_V081_PATH,
    CACHE_V090_PATH,
    OUTPUT_DIR,
    fetch_binance_klines_paginated,
)

CACHE_V090B_PATH = OUTPUT_DIR / "ohlcv_cache_v090b.json"

CRYPTO_FOLDS: tuple[tuple[str, str, str, float], ...] = (
    ("2022", "2022-01-01", "2022-12-31", 365.0),
    ("2023", "2023-01-01", "2023-12-31", 365.0),
    ("2024", "2024-01-01", "2024-12-31", 366.0),
    ("2025", "2025-01-01", "2025-12-31", 365.0),
    ("2026", "2026-01-01", "2026-12-19", 353.0),
)

US_FOLDS: tuple[tuple[str, str, str, float], ...] = (
    ("2022H2", "2022-05-01", "2022-12-31", 245.0),
    ("2023", "2023-01-01", "2023-12-31", 365.0),
    ("2024", "2024-01-01", "2024-12-31", 366.0),
    ("2025", "2025-01-01", "2025-12-31", 365.0),
    ("2026", "2026-01-01", "2026-12-19", 353.0),
)


def load_or_fetch_v090b_data(*, refresh: bool = False) -> dict[str, Any]:
    """Load cached 5-year US 1D + Crypto 1D dataset, or build it cleanly."""
    if CACHE_V090B_PATH.exists() and not refresh:
        return json.loads(CACHE_V090B_PATH.read_text(encoding="utf-8"))

    # 1. US 1D (5-year history via yfinance)
    us_syms = list(dict.fromkeys(list(DEFAULT_US_WATCHLIST) + ["SPY"]))
    print(f"[DATA] Fetching {len(us_syms)} US 1D symbols (period=5y) via yfinance...")
    us_data, us_errs, us_sec = fetch_us_candles_batch(us_syms, period="5y", interval="1d")
    print(f"[DATA] US 1D 5y fetched {len(us_data)}/{len(us_syms)} in {us_sec:.1f}s (errors={len(us_errs)})")

    # 2. Crypto 1D (reuse v090 cache if >= 1300 bars, else fetch 2000 daily bars)
    crypto_1d: dict[str, list[dict[str, Any]]] = {}
    crypto_errs: dict[str, str] = {}
    reused_count = 0

    if CACHE_V090_PATH.exists() and not refresh:
        try:
            v090_raw = json.loads(CACHE_V090_PATH.read_text(encoding="utf-8"))
            cached_cr = v090_raw.get("crypto_1d") or {}
            for sym in DEFAULT_CRYPTO_WATCHLIST:
                rows = cached_cr.get(sym) or []
                if len(rows) >= 1300:
                    crypto_1d[sym] = rows
                    reused_count += 1
        except Exception:
            pass

    missing_syms = [s for s in DEFAULT_CRYPTO_WATCHLIST if s not in crypto_1d]
    if missing_syms:
        print(f"[DATA] Fetching {len(missing_syms)} Crypto 1D symbols (target_bars=2000) via Binance REST...")
        for sym in missing_syms:
            try:
                rows = fetch_binance_klines_paginated(sym, interval="1d", target_bars=2000)
                if not rows:
                    crypto_errs[sym] = "empty"
                else:
                    crypto_1d[sym] = rows
            except Exception as exc:
                crypto_errs[sym] = str(exc)
    else:
        print(f"[DATA] Reused {reused_count}/{len(DEFAULT_CRYPTO_WATCHLIST)} Crypto 1D symbols (1327-2000 bars) from ohlcv_cache_v090.json")

    payload: dict[str, Any] = {
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "us_1d": us_data,
        "us_errors": us_errs,
        "crypto_1d": crypto_1d,
        "crypto_errors": crypto_errs,
        "crypto_reused_from_v090": reused_count,
    }
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_V090B_PATH.write_text(json.dumps(payload), encoding="utf-8")
    return payload


def load_crypto_4h_cache() -> dict[str, list[dict[str, Any]]]:
    """Read-only load of cached 16.5M Crypto 4H candles from v0.8.1 cache."""
    if not CACHE_V081_PATH.exists():
        return {}
    try:
        raw = json.loads(CACHE_V081_PATH.read_text(encoding="utf-8"))
        return dict(raw.get("crypto_4h") or {})
    except Exception:
        return {}


def _regime_by_year(
    market: str,
    bench_candles: list[dict[str, Any]],
    folds: tuple[tuple[str, str, str, float], ...],
) -> dict[str, dict[str, Any]]:
    # Precompute daily regime causally once
    flags: list[tuple[str, bool]] = []
    for idx in range(len(bench_candles)):
        d = str(bench_candles[idx].get("timestamp") or "")[:10]
        info = evaluate_macro_regime(market, bench_candles[: idx + 1])  # type: ignore[arg-type]
        flags.append((d, bool(info.get("allow_longs"))))

    out: dict[str, dict[str, Any]] = {}
    for label, start_d, end_d, _ in folds:
        sub = [allow for d, allow in flags if start_d <= d <= end_d]
        bull = sum(1 for x in sub if x)
        tot = len(sub)
        out[label] = {
            "total_days": tot,
            "bull_days": bull,
            "bear_days": tot - bull,
            "bull_pct": round((bull / tot) * 100.0, 1) if tot > 0 else 0.0,
        }
    return out


def _availability_by_year(
    universe: dict[str, list[dict[str, Any]]],
    folds: tuple[tuple[str, str, str, float], ...],
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    total_syms = len(universe)
    for label, start_d, end_d, _ in folds:
        active = 0
        missing: list[str] = []
        for sym, bars in sorted(universe.items()):
            # Count bars inside fold; require >= 65 prior bars for causal indicators on fold start or >= 65 total by end
            has_65_in_fold = any(start_d <= str(b["timestamp"])[:10] <= end_d for b in bars[65:])
            if has_65_in_fold:
                active += 1
            else:
                missing.append(sym)
        out[label] = {
            "active_symbols": active,
            "total_symbols": total_syms,
            "missing_or_insufficient": missing,
        }
    return out


def audit_multiyear_dataset(data: dict[str, Any]) -> dict[str, Any]:
    """Quantify symbol coverage, survivorship gaps, $6.67 eligibility, and regime by year."""
    us_all: dict[str, list[dict[str, Any]]] = data.get("us_1d") or {}
    crypto_1d: dict[str, list[dict[str, Any]]] = data.get("crypto_1d") or {}
    us_uni = {k: v for k, v in us_all.items() if k in DEFAULT_US_WATCHLIST}

    us_below_667_syms: dict[str, int] = {}
    us_total_bars = 0
    us_below_667_bars = 0
    for sym, bars in sorted(us_uni.items()):
        cnt = 0
        for b in bars:
            us_total_bars += 1
            if float(b["close"]) < 6.67:
                cnt += 1
                us_below_667_bars += 1
        if cnt > 0:
            us_below_667_syms[sym] = cnt

    crypto_late_listings = [
        {
            "symbol": sym,
            "bars": len(bars),
            "first_date": str(bars[0]["timestamp"])[:10],
        }
        for sym, bars in sorted(crypto_1d.items())
        if bars and str(bars[0]["timestamp"])[:10] > "2022-01-01"
    ]
    us_late_listings = [
        {
            "symbol": sym,
            "bars": len(bars),
            "first_date": str(bars[0]["timestamp"])[:10],
        }
        for sym, bars in sorted(us_uni.items())
        if bars and str(bars[0]["timestamp"])[:10] > "2022-01-15"
    ]

    spy = us_all.get("SPY") or []
    btc = crypto_1d.get("BTCUSDT") or []

    return {
        "fetched_at": data.get("fetched_at"),
        "us_symbol_count": len(us_uni),
        "crypto_symbol_count": len(crypto_1d),
        "us_date_range": (
            f"{min(str(b[0]['timestamp'])[:10] for b in us_uni.values() if b)} to "
            f"{max(str(b[-1]['timestamp'])[:10] for b in us_uni.values() if b)}"
            if us_uni else "EMPTY"
        ),
        "crypto_date_range": (
            f"{min(str(b[0]['timestamp'])[:10] for b in crypto_1d.values() if b)} to "
            f"{max(str(b[-1]['timestamp'])[:10] for b in crypto_1d.values() if b)}"
            if crypto_1d else "EMPTY"
        ),
        "us_availability_by_year": _availability_by_year(us_uni, US_FOLDS),
        "crypto_availability_by_year": _availability_by_year(crypto_1d, CRYPTO_FOLDS),
        "us_late_listings": us_late_listings,
        "crypto_late_listings": crypto_late_listings,
        "us_below_667_total_bars": us_below_667_bars,
        "us_total_bars": us_total_bars,
        "us_below_667_pct": round((us_below_667_bars / us_total_bars) * 100.0, 2) if us_total_bars else 0.0,
        "us_below_667_symbols": us_below_667_syms,
        "spy_regime_by_year": _regime_by_year("US", spy, US_FOLDS),
        "btc_regime_by_year": _regime_by_year("CRYPTO", btc, CRYPTO_FOLDS),
    }
