from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import gc
import logging
import math
from typing import Any

import pandas as pd
from pydantic import BaseModel, Field
import yfinance as yf

from app.engine.us_calendar import is_nyse_trading_day
from app.services.audit_ledger import append_audit_event
from app.services.institutional_risk import clamp_weights_to_cash

logger = logging.getLogger(__name__)

HAA_SLEEVE_CODE = "HAA_Top2_PosFilter"
HAA_CANARY_SYMBOL = "TIP"
HAA_OFFENSIVE_UNIVERSE: tuple[str, ...] = ("SPY", "QQQ", "GLD", "DBC")
HAA_MOMENTUM_WINDOWS: tuple[int, ...] = (21, 63, 126, 252)
HAA_TOP_K = 2
HAA_SLOT_WEIGHT = 0.50
HAA_FCD_ANNUAL_RATE = 0.045
HAA_RT_FEE_RATE = 0.00421
HAA_DEFENSIVE_VEHICLE = "KKP_DIME_USD_FCD_4_50"


class HAASleeveDecision(BaseModel):
    """Orthogonal HAA_Top2_PosFilter sleeve decision snapshot."""

    as_of_date: str
    sleeve_code: str = HAA_SLEEVE_CODE
    is_month_end_rebalance: bool = False
    canary_symbol: str = HAA_CANARY_SYMBOL
    canary_score_13612u: float | None = None
    canary_risk_on: bool = False
    etf_scores: dict[str, float | None] = Field(default_factory=dict)
    target_weights: dict[str, float] = Field(default_factory=dict)
    fcd_cash_weight: float = 1.0
    fcd_annual_rate: float = HAA_FCD_ANNUAL_RATE
    rt_fee_rate: float = HAA_RT_FEE_RATE
    defensive_vehicle: str = HAA_DEFENSIVE_VEHICLE
    rationale: str = ""


def compute_13612u_latest(closes: list[float] | pd.Series) -> float | None:
    """Compute unweighted 13612U momentum score: (1M + 3M + 6M + 12M) / 4 at latest close."""
    values: list[float] = []
    if isinstance(closes, pd.Series):
        raw_iter = closes.dropna().tolist()
    else:
        raw_iter = list(closes)
    for item in raw_iter:
        try:
            v = float(item)
        except (TypeError, ValueError):
            continue
        if math.isfinite(v) and v > 0.0:
            values.append(v)

    if len(values) < 253:
        return None

    last = values[-1]
    parts: list[float] = []
    for w in HAA_MOMENTUM_WINDOWS:
        prev = values[-1 - w]
        if prev <= 0.0 or not math.isfinite(prev):
            return None
        parts.append((last / prev) - 1.0)
    score = sum(parts) / float(len(parts))
    return round(score, 6) if math.isfinite(score) else None


def is_us_month_end_trading_day(d: date) -> bool:
    """Return True when `d` is the final NYSE trading day of its calendar month."""
    if not is_nyse_trading_day(d):
        return False
    cur = d + timedelta(days=1)
    for _ in range(10):
        if is_nyse_trading_day(cur):
            return cur.month != d.month
        cur += timedelta(days=1)
    return False


def evaluate_haa_top2_pos_filter(
    closes_by_symbol: dict[str, list[float] | pd.Series],
    *,
    as_of_date: date | str | None = None,
    fcd_annual_rate: float = HAA_FCD_ANNUAL_RATE,
    rt_fee_rate: float = HAA_RT_FEE_RATE,
) -> HAASleeveDecision:
    """Evaluate verified Wave 5 winner HAA_Top2_PosFilter strictly causally at t close.

    Rules (verified OB-08 Wave 5 PASS):
    - Canary: TIP 13612U = (1M + 3M + 6M + 12M) / 4.
    - If TIP 13612U <= 0 (or unavailable): 100% defensive native USD FCD 4.50% p.a.
    - Else: rank {SPY, QQQ, GLD, DBC} by (-13612U, symbol), take top 2, keep only
      positive-momentum winners (pos_filter=True) at 50% each; unallocated remainder
      clamps strictly to native USD FCD 4.50% p.a.
    """
    if isinstance(as_of_date, date):
        ref_date = as_of_date
    elif isinstance(as_of_date, str) and as_of_date.strip():
        ref_date = date.fromisoformat(as_of_date.strip()[:10])
    else:
        ref_date = datetime.now(timezone.utc).date()

    normalized: dict[str, list[float] | pd.Series] = {
        str(k).upper().strip(): v for k, v in closes_by_symbol.items()
    }
    is_me = is_us_month_end_trading_day(ref_date)

    tip_score = (
        compute_13612u_latest(normalized[HAA_CANARY_SYMBOL])
        if HAA_CANARY_SYMBOL in normalized
        else None
    )
    etf_scores: dict[str, float | None] = {}
    for sym in HAA_OFFENSIVE_UNIVERSE:
        etf_scores[sym] = compute_13612u_latest(normalized[sym]) if sym in normalized else None

    if tip_score is None or not math.isfinite(tip_score) or tip_score <= 0.0:
        score_str = f"{tip_score * 100.0:+.2f}%" if tip_score is not None else "N/A"
        return HAASleeveDecision(
            as_of_date=ref_date.isoformat(),
            sleeve_code=HAA_SLEEVE_CODE,
            is_month_end_rebalance=is_me,
            canary_symbol=HAA_CANARY_SYMBOL,
            canary_score_13612u=tip_score,
            canary_risk_on=False,
            etf_scores=etf_scores,
            target_weights={},
            fcd_cash_weight=1.0,
            fcd_annual_rate=fcd_annual_rate,
            rt_fee_rate=rt_fee_rate,
            defensive_vehicle=HAA_DEFENSIVE_VEHICLE,
            rationale=(
                f"TIP canary 13612U ({score_str}) <= 0 or unavailable -> "
                f"100% defensive native USD FCD {fcd_annual_rate * 100.0:.2f}% p.a."
            ),
        )

    ranked: list[tuple[float, str]] = []
    for sym in HAA_OFFENSIVE_UNIVERSE:
        val = etf_scores.get(sym)
        if val is not None and math.isfinite(val):
            ranked.append((val, sym))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    chosen = ranked[:HAA_TOP_K]

    raw_targets: dict[str, float] = {}
    for val, sym in chosen:
        if val > 0.0:
            raw_targets[sym] = HAA_SLOT_WEIGHT

    clamped = clamp_weights_to_cash(
        raw_targets,
        max_weight_per_asset=HAA_SLOT_WEIGHT,
        max_gross_exposure=1.0,
        fcd_annual_rate=fcd_annual_rate,
    )

    if clamped.target_weights:
        alloc_summary = ", ".join(
            f"{sym} {w * 100.0:.0f}%" for sym, w in clamped.target_weights.items()
        )
        if clamped.cash_fcd_weight > 0.0:
            alloc_summary += f", USD FCD {clamped.cash_fcd_weight * 100.0:.0f}%"
    else:
        alloc_summary = f"USD FCD 100% (no offensive ETF > 0%)"

    return HAASleeveDecision(
        as_of_date=ref_date.isoformat(),
        sleeve_code=HAA_SLEEVE_CODE,
        is_month_end_rebalance=is_me,
        canary_symbol=HAA_CANARY_SYMBOL,
        canary_score_13612u=tip_score,
        canary_risk_on=True,
        etf_scores=etf_scores,
        target_weights=clamped.target_weights,
        fcd_cash_weight=clamped.cash_fcd_weight,
        fcd_annual_rate=fcd_annual_rate,
        rt_fee_rate=rt_fee_rate,
        defensive_vehicle=HAA_DEFENSIVE_VEHICLE,
        rationale=(
            f"TIP canary 13612U ({tip_score * 100.0:+.2f}%) > 0 -> "
            f"target {alloc_summary} (PosFilter active)."
        ),
    )


def fetch_haa_etf_closes(
    *,
    period: str = "18mo",
    timeout: float = 20.0,
) -> tuple[dict[str, list[float]], str | None]:
    """Fetch minimal daily close series for TIP + {SPY, QQQ, GLD, DBC} only."""
    tickers = (HAA_CANARY_SYMBOL,) + HAA_OFFENSIVE_UNIVERSE
    df: pd.DataFrame | None = None
    try:
        df = yf.download(
            tickers=" ".join(tickers),
            period=period,
            interval="1d",
            auto_adjust=True,
            group_by="ticker",
            threads=False,
            progress=False,
            timeout=timeout,
        )
        out: dict[str, list[float]] = {}
        latest_date: str | None = None
        if df is not None and not getattr(df, "empty", True):
            if len(df.index) > 0:
                latest_date = str(df.index[-1])[:10]
            is_multi = isinstance(df.columns, pd.MultiIndex)
            lvl0 = set(df.columns.get_level_values(0)) if is_multi else set()
            for sym in tickers:
                try:
                    sub = df[sym] if (is_multi and sym in lvl0) else (df if not is_multi else None)
                    if sub is None or "Close" not in sub.columns:
                        continue
                    series = sub["Close"].dropna()
                    vals = [float(v) for v in series.tolist() if math.isfinite(float(v)) and float(v) > 0.0]
                    if vals:
                        out[sym] = vals
                except Exception:
                    continue
        return out, latest_date
    finally:
        del df
        gc.collect()


def persist_haa_sleeve_snapshot(db: Any, decision: HAASleeveDecision) -> dict[str, Any]:
    """Upsert orthogonal HAA sleeve snapshot and append hash-chained audit entry (fail-open)."""
    now_iso = datetime.now(timezone.utc).isoformat()
    row = {
        "as_of_date": decision.as_of_date,
        "sleeve_code": decision.sleeve_code,
        "is_month_end_rebalance": decision.is_month_end_rebalance,
        "canary_symbol": decision.canary_symbol,
        "canary_score_13612u": decision.canary_score_13612u,
        "canary_risk_on": decision.canary_risk_on,
        "etf_scores": decision.etf_scores,
        "target_weights": decision.target_weights,
        "fcd_cash_weight": decision.fcd_cash_weight,
        "fcd_annual_rate": decision.fcd_annual_rate,
        "rt_fee_rate": decision.rt_fee_rate,
        "rationale": decision.rationale,
        "updated_at": now_iso,
    }
    if db is None:
        return {"persisted": False, "snapshot": row}

    try:
        db.table("kairo_haa_sleeve_snapshots").upsert(
            row,
            on_conflict="as_of_date,sleeve_code",
        ).execute()
    except Exception as exc:
        logger.warning("Failed to persist kairo_haa_sleeve_snapshots: %s", exc)
        return {"persisted": False, "error": str(exc), "snapshot": row}

    append_audit_event(
        db,
        event_type="HAA_SLEEVE_EVALUATED",
        sleeve_code=decision.sleeve_code,
        symbol=decision.canary_symbol,
        payload={
            "as_of_date": decision.as_of_date,
            "is_month_end_rebalance": decision.is_month_end_rebalance,
            "canary_score_13612u": decision.canary_score_13612u,
            "canary_risk_on": decision.canary_risk_on,
            "target_weights": decision.target_weights,
            "fcd_cash_weight": decision.fcd_cash_weight,
        },
    )
    return {"persisted": True, "snapshot": row}


def get_latest_haa_sleeve_snapshot(db: Any) -> dict[str, Any] | None:
    """Read latest persisted HAA_Top2_PosFilter snapshot (zero yfinance download)."""
    if db is None:
        return None
    try:
        resp = (
            db.table("kairo_haa_sleeve_snapshots")
            .select("*")
            .eq("sleeve_code", HAA_SLEEVE_CODE)
            .order("as_of_date", desc=True)
            .limit(1)
            .execute()
        )
        rows = resp.data or []
        return dict(rows[0]) if rows else None
    except Exception as exc:
        logger.warning("Failed to read latest HAA sleeve snapshot: %s", exc)
        return None


__all__ = [
    "HAA_CANARY_SYMBOL",
    "HAA_DEFENSIVE_VEHICLE",
    "HAA_FCD_ANNUAL_RATE",
    "HAA_MOMENTUM_WINDOWS",
    "HAA_OFFENSIVE_UNIVERSE",
    "HAA_RT_FEE_RATE",
    "HAA_SLEEVE_CODE",
    "HAA_SLOT_WEIGHT",
    "HAA_TOP_K",
    "HAASleeveDecision",
    "compute_13612u_latest",
    "evaluate_haa_top2_pos_filter",
    "fetch_haa_etf_closes",
    "get_latest_haa_sleeve_snapshot",
    "is_us_month_end_trading_day",
    "persist_haa_sleeve_snapshot",
]
