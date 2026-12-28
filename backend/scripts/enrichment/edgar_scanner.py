from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import os
from typing import Any, Callable

DEFAULT_EDGAR_IDENTITY = "KairoResearch kairo-enrichment@users.noreply.github.com"
CLUSTER_BUY_MIN_INSIDERS = 2
CLUSTER_BUY_MIN_TOTAL_USD = 100_000.0


def _parse_iso_dt(raw: Any) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=timezone.utc)
    if isinstance(raw, date):
        return datetime(raw.year, raw.month, raw.day, tzinfo=timezone.utc)
    text = str(raw).strip()
    if not text:
        return None
    normalized = text.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(normalized)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    try:
        d = date.fromisoformat(text[:10])
        return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
    except ValueError:
        return None


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None:
            return default
        return float(val)
    except (TypeError, ValueError):
        return default


def _default_company_factory(symbol: str, identity: str) -> Any:
    import edgar

    edgar.set_identity(identity)
    return edgar.Company(symbol)


def _extract_filing_causal_dt(filing: Any) -> datetime | None:
    for attr in ("acceptance_datetime", "acceptanceDateTime", "accepted_at", "filing_date"):
        val = getattr(filing, attr, None)
        if val is not None:
            dt = _parse_iso_dt(val)
            if dt is not None:
                return dt
    return None


def _extract_8k_summary(filing: Any) -> dict[str, Any] | None:
    causal_dt = _extract_filing_causal_dt(filing)
    if causal_dt is None:
        return None
    items = getattr(filing, "items", None)
    if isinstance(items, (list, tuple)):
        item_list = [str(x).strip() for x in items if str(x).strip()]
    elif items:
        item_list = [str(items).strip()]
    else:
        item_list = []
    accession = str(getattr(filing, "accession_no", None) or getattr(filing, "accession_number", "") or "").strip()
    headline = str(getattr(filing, "description", None) or getattr(filing, "form", "8-K") or "8-K").strip()
    return {
        "form": "8-K",
        "filing_date": str(getattr(filing, "filing_date", causal_dt.date().isoformat()))[:10],
        "acceptance_datetime": causal_dt.astimezone(timezone.utc).isoformat(),
        "accession_number": accession,
        "items": item_list,
        "headline": headline[:180],
    }


def _extract_form4_transactions(filing: Any) -> list[dict[str, Any]]:
    causal_dt = _extract_filing_causal_dt(filing)
    if causal_dt is None:
        return []
    causal_iso = causal_dt.astimezone(timezone.utc).isoformat()
    filing_date_str = str(getattr(filing, "filing_date", causal_dt.date().isoformat()))[:10]
    accession = str(getattr(filing, "accession_no", None) or getattr(filing, "accession_number", "") or "").strip()

    obj = None
    try:
        obj = filing.obj() if callable(getattr(filing, "obj", None)) else getattr(filing, "obj", None)
    except Exception:
        return []

    if obj is None:
        return []

    owner_name = str(
        getattr(obj, "reporting_owner_name", None)
        or getattr(obj, "owner_name", None)
        or getattr(obj, "insider_name", None)
        or "UNKNOWN"
    ).strip()

    raw_txs = getattr(obj, "transactions", None)
    if raw_txs is None:
        return []
    if isinstance(raw_txs, dict):
        tx_iter = [raw_txs]
    else:
        tx_iter = list(raw_txs)

    out: list[dict[str, Any]] = []
    for tx in tx_iter:
        if isinstance(tx, dict):
            code = str(tx.get("transaction_code") or tx.get("code") or "").upper().strip()
            shares = abs(_safe_float(tx.get("shares"), 0.0))
            price = _safe_float(tx.get("price"), 0.0)
            notional = _safe_float(tx.get("notional_usd"), shares * price)
            is_10b5_1 = bool(tx.get("is_10b5_1") or tx.get("rule_10b5_1") or False)
            insider = str(tx.get("insider_name") or owner_name).strip()
        else:
            code = str(getattr(tx, "transaction_code", None) or getattr(tx, "code", "") or "").upper().strip()
            shares = abs(_safe_float(getattr(tx, "shares", 0.0), 0.0))
            price = _safe_float(getattr(tx, "price", 0.0), 0.0)
            notional = _safe_float(getattr(tx, "notional_usd", None), shares * price)
            is_10b5_1 = bool(getattr(tx, "is_10b5_1", False) or getattr(tx, "rule_10b5_1", False))
            insider = str(getattr(tx, "insider_name", None) or owner_name).strip()
        if code not in {"P", "S"}:
            continue
        out.append(
            {
                "form": "4",
                "filing_date": filing_date_str,
                "acceptance_datetime": causal_iso,
                "accession_number": accession,
                "insider_name": insider,
                "transaction_code": code,
                "is_10b5_1": is_10b5_1,
                "shares": round(shares, 4),
                "price": round(price, 4),
                "notional_usd": round(notional, 2),
            }
        )
    return out


def scan_edgar_catalysts(
    symbol: str,
    *,
    lookback_days: int = 30,
    as_of_date: date | str | None = None,
    identity: str | None = None,
    company_factory: Callable[[str, str], Any] | None = None,
) -> dict[str, Any]:
    """Scan SEC EDGAR 8-K and Form 4 filings with strict causal acceptance_datetime timestamps."""
    sym = symbol.upper().strip()
    sec_identity = (identity or os.getenv("EDGAR_IDENTITY") or DEFAULT_EDGAR_IDENTITY).strip()
    if isinstance(as_of_date, str):
        ref_date = date.fromisoformat(as_of_date[:10])
    elif isinstance(as_of_date, date):
        ref_date = as_of_date
    else:
        ref_date = datetime.now(timezone.utc).date()
    cutoff_dt = datetime(ref_date.year, ref_date.month, ref_date.day, tzinfo=timezone.utc) - timedelta(days=lookback_days)
    end_dt = datetime(ref_date.year, ref_date.month, ref_date.day, 23, 59, 59, tzinfo=timezone.utc)

    base_result: dict[str, Any] = {
        "symbol": sym,
        "status": "unavailable",
        "lookback_days": lookback_days,
        "as_of_date": ref_date.isoformat(),
        "recent_8k_count": 0,
        "recent_form4_count": 0,
        "recent_8k": [],
        "form4_transactions": [],
        "discretionary_buy_insiders_count": 0,
        "discretionary_buy_total_usd": 0.0,
        "cluster_buy_signal": False,
        "error": None,
    }

    factory = company_factory if company_factory is not None else _default_company_factory
    try:
        company = factory(sym, sec_identity)
        if company is None:
            return base_result

        recent_8k: list[dict[str, Any]] = []
        raw_8k = company.get_filings(form="8-K")
        if raw_8k is not None:
            for filing in list(raw_8k)[:10]:
                dt = _extract_filing_causal_dt(filing)
                if dt is None or dt < cutoff_dt or dt > end_dt:
                    continue
                summary = _extract_8k_summary(filing)
                if summary is not None:
                    recent_8k.append(summary)

        form4_txs: list[dict[str, Any]] = []
        raw_4 = company.get_filings(form="4")
        if raw_4 is not None:
            for filing in list(raw_4)[:20]:
                dt = _extract_filing_causal_dt(filing)
                if dt is None or dt < cutoff_dt or dt > end_dt:
                    continue
                form4_txs.extend(_extract_form4_transactions(filing))

        discretionary_insiders: set[str] = set()
        discretionary_total_usd = 0.0
        for tx in form4_txs:
            if tx["transaction_code"] == "P" and not tx["is_10b5_1"]:
                discretionary_insiders.add(tx["insider_name"].upper())
                discretionary_total_usd += float(tx["notional_usd"])

        cluster_signal = (
            len(discretionary_insiders) >= CLUSTER_BUY_MIN_INSIDERS
            and discretionary_total_usd >= CLUSTER_BUY_MIN_TOTAL_USD
        )

        return {
            "symbol": sym,
            "status": "ok",
            "lookback_days": lookback_days,
            "as_of_date": ref_date.isoformat(),
            "recent_8k_count": len(recent_8k),
            "recent_form4_count": len(form4_txs),
            "recent_8k": recent_8k,
            "form4_transactions": form4_txs,
            "discretionary_buy_insiders_count": len(discretionary_insiders),
            "discretionary_buy_total_usd": round(discretionary_total_usd, 2),
            "cluster_buy_signal": cluster_signal,
            "error": None,
        }
    except Exception as exc:
        base_result["status"] = "error"
        base_result["error"] = str(exc)[:300]
        return base_result
