from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime, timezone
import io
import math
from typing import Any, Callable

import httpx

MIN_REQUIRED_BARS = 60
STOOQ_URL_TEMPLATE = "https://stooq.com/q/d/l/?s={sym}.us&i=d"
CBOE_CHART_URL_TEMPLATE = "https://cdn.cboe.com/api/global/delayed_quotes/charts/historical/{sym}.json"
FRED_CSV_URL_TEMPLATE = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"


@dataclass(frozen=True)
class OhlcvBar:
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "date": self.date,
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume,
        }


@dataclass
class OhlcvFetchResult:
    symbol: str
    provider: str
    bars: list[dict[str, Any]]
    errors: list[str] = field(default_factory=list)


def _is_valid_num(val: Any) -> bool:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return False
    return math.isfinite(num)


def _normalize_bars(raw_bars: list[dict[str, Any]], *, lookback_days: int = 750) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for row in raw_bars:
        dt = str(row.get("date") or "").strip()[:10]
        o = row.get("open")
        h = row.get("high")
        lo = row.get("low")
        c = row.get("close")
        v = row.get("volume", 0.0)
        if not dt or not (_is_valid_num(o) and _is_valid_num(h) and _is_valid_num(lo) and _is_valid_num(c)):
            continue
        o_f, h_f, lo_f, c_f = float(o), float(h), float(lo), float(c)
        v_f = float(v) if _is_valid_num(v) else 0.0
        if o_f <= 0 or h_f <= 0 or lo_f <= 0 or c_f <= 0:
            continue
        cleaned.append(
            OhlcvBar(
                date=dt,
                open=round(o_f, 6),
                high=round(h_f, 6),
                low=round(lo_f, 6),
                close=round(c_f, 6),
                volume=max(0.0, v_f),
            ).to_dict()
        )
    cleaned.sort(key=lambda r: r["date"])
    if lookback_days > 0 and len(cleaned) > lookback_days:
        cleaned = cleaned[-lookback_days:]
    return cleaned


def _fetch_yfinance(symbol: str, lookback_days: int) -> list[dict[str, Any]]:
    import yfinance as yf

    hist = yf.Ticker(symbol).history(period="3y", interval="1d", auto_adjust=True)
    if hist is None or getattr(hist, "empty", True):
        return []
    bars: list[dict[str, Any]] = []
    for idx, row in hist.iterrows():
        dt = str(idx.date()) if hasattr(idx, "date") else str(idx)[:10]
        bars.append(
            {
                "date": dt,
                "open": row.get("Open"),
                "high": row.get("High"),
                "low": row.get("Low"),
                "close": row.get("Close"),
                "volume": row.get("Volume", 0.0),
            }
        )
    return _normalize_bars(bars, lookback_days=lookback_days)


def _parse_stooq_csv(text: str, lookback_days: int) -> list[dict[str, Any]]:
    reader = csv.DictReader(io.StringIO(text))
    bars: list[dict[str, Any]] = []
    for row in reader:
        if not row:
            continue
        bars.append(
            {
                "date": row.get("Date"),
                "open": row.get("Open"),
                "high": row.get("High"),
                "low": row.get("Low"),
                "close": row.get("Close"),
                "volume": row.get("Volume", 0.0),
            }
        )
    return _normalize_bars(bars, lookback_days=lookback_days)


def _fetch_stooq(
    symbol: str,
    lookback_days: int,
    http_client: httpx.Client | None = None,
) -> list[dict[str, Any]]:
    url = STOOQ_URL_TEMPLATE.format(sym=symbol.lower().replace("-", "."))
    if http_client is not None:
        resp = http_client.get(url)
        resp.raise_for_status()
        return _parse_stooq_csv(resp.text, lookback_days)
    with httpx.Client(timeout=15.0, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        return _parse_stooq_csv(resp.text, lookback_days)


def _parse_cboe_json(payload: dict[str, Any], lookback_days: int) -> list[dict[str, Any]]:
    data = payload.get("data")
    if not isinstance(data, list):
        return []
    bars: list[dict[str, Any]] = []
    for row in data:
        if not isinstance(row, dict):
            continue
        bars.append(
            {
                "date": row.get("date"),
                "open": row.get("open"),
                "high": row.get("high"),
                "low": row.get("low"),
                "close": row.get("close"),
                "volume": row.get("volume", 0.0),
            }
        )
    return _normalize_bars(bars, lookback_days=lookback_days)


def _fetch_openbb_cboe(
    symbol: str,
    lookback_days: int,
    http_client: httpx.Client | None = None,
) -> list[dict[str, Any]]:
    sym_upper = symbol.upper().strip()
    if sym_upper.startswith("^"):
        cboe_sym = f"_{sym_upper[1:]}"
    else:
        cboe_sym = sym_upper.replace("-", ".")
    url = CBOE_CHART_URL_TEMPLATE.format(sym=cboe_sym)
    if http_client is not None:
        resp = http_client.get(url)
        resp.raise_for_status()
        return _parse_cboe_json(resp.json(), lookback_days)
    with httpx.Client(timeout=15.0, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        return _parse_cboe_json(resp.json(), lookback_days)


def fetch_equity_ohlcv_with_fallback(
    symbol: str,
    *,
    lookback_days: int = 750,
    min_bars: int = MIN_REQUIRED_BARS,
    providers: list[tuple[str, Callable[[str, int], list[dict[str, Any]]]]] | None = None,
    http_client: httpx.Client | None = None,
) -> OhlcvFetchResult:
    """Fetch daily OHLCV via ordered free fallback chain: yfinance -> stooq -> openbb_cboe."""
    sym = symbol.upper().strip()
    chain = providers if providers is not None else [
        ("yfinance", _fetch_yfinance),
        ("stooq", lambda s, n: _fetch_stooq(s, n, http_client=http_client)),
        ("openbb_cboe", lambda s, n: _fetch_openbb_cboe(s, n, http_client=http_client)),
    ]
    errors: list[str] = []
    for name, fn in chain:
        try:
            bars = _normalize_bars(fn(sym, lookback_days), lookback_days=lookback_days)
            if len(bars) >= min_bars:
                return OhlcvFetchResult(symbol=sym, provider=name, bars=bars, errors=errors)
            errors.append(f"{name}: insufficient bars ({len(bars)} < {min_bars})")
        except Exception as exc:
            errors.append(f"{name}: {exc}")
    return OhlcvFetchResult(symbol=sym, provider="none", bars=[], errors=errors)


def _fetch_fred_latest_value(
    series_id: str,
    http_client: httpx.Client,
) -> float | None:
    url = FRED_CSV_URL_TEMPLATE.format(series_id=series_id)
    resp = http_client.get(url)
    resp.raise_for_status()
    rows = list(csv.reader(io.StringIO(resp.text)))
    for row in reversed(rows[1:]):
        if len(row) < 2:
            continue
        raw_val = row[1].strip()
        if not raw_val or raw_val == ".":
            continue
        if _is_valid_num(raw_val):
            return round(float(raw_val), 4)
    return None


def fetch_macro_context_with_fallback(
    *,
    http_client: httpx.Client | None = None,
    yf_fetcher: Callable[[str, int], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Fetch macro volatility and rates context via free yfinance -> openbb_cboe -> openbb_fred fallbacks."""
    errors: list[str] = []
    providers_used: dict[str, str] = {}
    yf_fn = yf_fetcher if yf_fetcher is not None else _fetch_yfinance

    own_client = http_client is None
    client = http_client if http_client is not None else httpx.Client(timeout=15.0, follow_redirects=True)
    try:
        def _index_latest(yf_sym: str, key: str) -> float | None:
            try:
                bars = yf_fn(yf_sym, 10)
                if bars:
                    val = bars[-1].get("close")
                    if _is_valid_num(val):
                        providers_used[key] = "yfinance"
                        return round(float(val), 4)
                errors.append(f"{key}/yfinance: empty bars")
            except Exception as exc:
                errors.append(f"{key}/yfinance: {exc}")

            try:
                cboe_bars = _fetch_openbb_cboe(yf_sym, 10, http_client=client)
                if cboe_bars:
                    val = cboe_bars[-1].get("close")
                    if _is_valid_num(val):
                        providers_used[key] = "openbb_cboe"
                        return round(float(val), 4)
                errors.append(f"{key}/openbb_cboe: empty bars")
            except Exception as exc:
                errors.append(f"{key}/openbb_cboe: {exc}")
            return None

        vix_close = _index_latest("^VIX", "vix")
        vix3m_close = _index_latest("^VIX3M", "vix3m")

        fred_values: dict[str, float | None] = {}
        for series_id, out_key in (("DGS10", "dgs10_pct"), ("DFF", "dff_pct"), ("VIXCLS", "vixcls_fred")):
            try:
                val = _fetch_fred_latest_value(series_id, client)
                fred_values[out_key] = val
                if val is not None:
                    providers_used[out_key] = "openbb_fred"
            except Exception as exc:
                fred_values[out_key] = None
                errors.append(f"{out_key}/openbb_fred: {exc}")

        if vix_close is None and fred_values["vixcls_fred"] is not None:
            vix_close = fred_values["vixcls_fred"]
            providers_used["vix"] = "openbb_fred"

        vix_term_ratio: float | None = None
        if vix_close is not None and vix3m_close is not None and vix3m_close > 0:
            vix_term_ratio = round(vix_close / vix3m_close, 4)

        return {
            "as_of_utc": datetime.now(timezone.utc).isoformat(),
            "vix_close": vix_close,
            "vix3m_close": vix3m_close,
            "vix_term_ratio": vix_term_ratio,
            "dgs10_pct": fred_values["dgs10_pct"],
            "dff_pct": fred_values["dff_pct"],
            "vixcls_fred": fred_values["vixcls_fred"],
            "providers_used": providers_used,
            "errors": errors,
        }
    finally:
        if own_client:
            client.close()
