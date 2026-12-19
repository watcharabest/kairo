from __future__ import annotations

from datetime import datetime, timezone
import math
from typing import Any, Literal

from pydantic import BaseModel, Field

MistakeCategory = Literal[
    "GOOD_EXECUTION",
    "BREAKEVEN_PROTECTED",
    "STOP_TOO_TIGHT",
    "GAVE_BACK_PROFIT",
    "FAKEOUT",
    "REGIME_HEADWIND",
    "FUNDING_DRAG",
    "TIME_DECAY",
    "BAD_RR_REALIZATION",
]

MISTAKE_CATEGORIES: tuple[MistakeCategory, ...] = (
    "GOOD_EXECUTION",
    "BREAKEVEN_PROTECTED",
    "STOP_TOO_TIGHT",
    "GAVE_BACK_PROFIT",
    "FAKEOUT",
    "REGIME_HEADWIND",
    "FUNDING_DRAG",
    "TIME_DECAY",
    "BAD_RR_REALIZATION",
)


class PostMortemForensics(BaseModel):
    """Deterministic Stage-1 trade forensics & failure taxonomy (0 LLM calls)."""

    mfe_r: float = 0.0
    mae_r: float = 0.0
    bars_held: int = Field(default=0, ge=0)
    hold_hours: float = Field(default=0.0, ge=0.0)
    regime_at_exit: str | None = None
    regime_flipped: bool = False
    stop_distance_atr: float | None = None
    mistake_category: MistakeCategory
    lesson_summary: str
    tags: list[str] = Field(default_factory=list)
    forensics: dict[str, Any] = Field(default_factory=dict)


def _parse_iso(raw: str | None) -> datetime | None:
    if not raw:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _finite_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def filter_trade_candles(
    candles: list[dict[str, Any]] | None,
    *,
    opened_at: str | None = None,
    closed_at: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return strictly causal (active_bars, post_bars) for a trade lifecycle.

    Shared by both settlement and post-mortem forensics so both modules evaluate
    the exact same candle window. When `opened_at` is provided, bars strictly
    before `opened_at` are always excluded (zero fallback to pre-entry candles).
    """
    if not candles:
        return [], []
    opened_dt = _parse_iso(opened_at)
    closed_dt = _parse_iso(closed_at)
    active_bars: list[dict[str, Any]] = []
    post_bars: list[dict[str, Any]] = []
    for bar in candles:
        bar_dt = _parse_iso(str(bar.get("timestamp") or ""))
        if opened_dt is not None and bar_dt is not None and bar_dt < opened_dt:
            continue
        if closed_dt is not None and bar_dt is not None and bar_dt > closed_dt:
            post_bars.append(bar)
            continue
        active_bars.append(bar)
    return active_bars, post_bars


def analyze_closed_trade_forensics(
    *,
    symbol: str,
    asset_class: str,
    side: str,
    strategy: str,
    entry_price: float,
    exit_price: float,
    initial_stop_loss: float,
    target_price: float | None,
    exit_reason: str,
    realized_r: float,
    realized_pnl: float,
    opened_at: str | None = None,
    closed_at: str | None = None,
    candles: list[dict[str, Any]] | None = None,
    entry_context: dict[str, Any] | None = None,
    current_regime: str | None = None,
    breakeven_armed: bool = False,
) -> PostMortemForensics:
    """Compute MFE/MAE, hold duration, regime transition, and 9-category mistake taxonomy."""
    sym = symbol.upper().strip()
    asset_norm = "CRYPTO" if str(asset_class).upper().strip() == "CRYPTO" else "US"
    side_norm: Literal["LONG", "SHORT"] = (
        "SHORT" if str(side).upper().strip() in ("SHORT", "SELL") else "LONG"
    )
    reason_norm = str(exit_reason or "CLOSED").upper().strip()
    ctx = dict(entry_context or {})

    risk_dist = (
        (initial_stop_loss - entry_price)
        if side_norm == "SHORT"
        else (entry_price - initial_stop_loss)
    )
    if risk_dist <= 0.0:
        risk_dist = abs(entry_price - initial_stop_loss)

    opened_dt = _parse_iso(opened_at)
    closed_dt = _parse_iso(closed_at)
    hold_hours = 0.0
    if opened_dt is not None and closed_dt is not None and closed_dt >= opened_dt:
        hold_hours = round((closed_dt - opened_dt).total_seconds() / 3600.0, 2)

    # Walk candles in [opened_at .. closed_at] using the shared causal filter
    active_bars, post_bars = filter_trade_candles(
        candles,
        opened_at=opened_at,
        closed_at=closed_at,
    )

    bars_held = len(active_bars)
    mfe_r = 0.0
    mae_r = 0.0
    if risk_dist > 1e-12:
        fav_moves: list[float] = [
            (entry_price - exit_price) / risk_dist
            if side_norm == "SHORT"
            else (exit_price - entry_price) / risk_dist
        ]
        adv_moves: list[float] = [fav_moves[0]]
        for bar in active_bars:
            hi = _finite_float(bar.get("high"))
            lo = _finite_float(bar.get("low"))
            if hi is None or lo is None:
                continue
            if side_norm == "SHORT":
                fav_moves.append((entry_price - lo) / risk_dist)
                adv_moves.append((entry_price - hi) / risk_dist)
            else:
                fav_moves.append((hi - entry_price) / risk_dist)
                adv_moves.append((lo - entry_price) / risk_dist)
        mfe_r = round(max(0.0, max(fav_moves)), 3)
        mae_r = round(min(0.0, min(adv_moves)), 3)

    post_stop_recovered = False
    if reason_norm == "SL_HIT" and risk_dist > 1e-12 and post_bars:
        for bar in post_bars[:3]:
            hi = _finite_float(bar.get("high"))
            lo = _finite_float(bar.get("low"))
            cl = _finite_float(bar.get("close"))
            if side_norm == "SHORT":
                if (lo is not None and (entry_price - lo) / risk_dist >= 1.0) or (
                    cl is not None and cl < entry_price
                ):
                    post_stop_recovered = True
                    break
            else:
                if (hi is not None and (hi - entry_price) / risk_dist >= 1.0) or (
                    cl is not None and cl > entry_price
                ):
                    post_stop_recovered = True
                    break

    entry_regime = str(ctx.get("regime") or "").upper().strip() or None
    exit_regime = str(current_regime or "").upper().strip() or entry_regime
    regime_flipped = bool(entry_regime and exit_regime and entry_regime != exit_regime)
    regime_aligned = ctx.get("regime_aligned")

    entry_atr = _finite_float(ctx.get("atr14"))
    stop_distance_atr = (
        round(risk_dist / entry_atr, 3)
        if (entry_atr is not None and entry_atr > 0.0 and risk_dist > 0.0)
        else _finite_float(ctx.get("stop_distance_atr"))
    )
    funding_rate = _finite_float(ctx.get("funding_rate"))
    planned_rr = _finite_float(ctx.get("planned_rr"))
    if planned_rr is None and target_price is not None and risk_dist > 1e-12:
        reward = (
            (entry_price - target_price)
            if side_norm == "SHORT"
            else (target_price - entry_price)
        )
        if reward > 0.0:
            planned_rr = round(reward / risk_dist, 2)

    adverse_funding = False
    if asset_norm == "CRYPTO" and funding_rate is not None:
        if side_norm == "LONG" and funding_rate >= 0.0003:
            adverse_funding = True
        elif side_norm == "SHORT" and funding_rate <= -0.0003:
            adverse_funding = True

    # Deterministic 9-category classification
    category: MistakeCategory
    is_breakeven_exit = reason_norm == "SL_HIT" and (
        (breakeven_armed and -0.10 <= realized_r <= 0.20)
        or (mfe_r >= 1.0 and -0.05 <= realized_r <= 0.15)
    )
    if is_breakeven_exit:
        category = "BREAKEVEN_PROTECTED"
    elif reason_norm == "TP_HIT" and realized_r > 0.0:
        if planned_rr is not None and planned_rr > 0.0 and realized_r < 0.5 * planned_rr:
            category = "BAD_RR_REALIZATION"
        else:
            category = "GOOD_EXECUTION"
    elif realized_r > 0.0 and planned_rr is not None and planned_rr > 0.0 and realized_r < 0.5 * planned_rr:
        category = "BAD_RR_REALIZATION"
    elif realized_r <= 0.0 and (regime_aligned is False or regime_flipped):
        category = "REGIME_HEADWIND"
    elif realized_r <= 0.0 and adverse_funding and hold_hours >= 16.0:
        category = "FUNDING_DRAG"
    elif realized_r <= 0.0 and mfe_r >= 0.85:
        category = "GAVE_BACK_PROFIT"
    elif reason_norm == "SL_HIT" and (
        (stop_distance_atr is not None and stop_distance_atr < 1.2) or post_stop_recovered
    ):
        category = "STOP_TOO_TIGHT"
    elif reason_norm == "SL_HIT" and bars_held <= 2 and mfe_r < 0.30:
        category = "FAKEOUT"
    elif reason_norm == "TIME_STOP":
        category = "TIME_DECAY"
    elif realized_r > 0.0:
        category = "GOOD_EXECUTION"
    elif reason_norm == "SL_HIT":
        category = "FAKEOUT"
    else:
        category = "TIME_DECAY"

    lesson_summary = (
        f"{sym} ({strategy}, {side_norm}) closed {reason_norm} at {realized_r:+.2f}R "
        f"(${realized_pnl:+.2f}) after {hold_hours:.1f}h/{bars_held} bars "
        f"[MFE {mfe_r:+.2f}R, MAE {mae_r:+.2f}R, regime={exit_regime or 'UNKNOWN'}]: "
        f"{category}."
    )

    tags = [
        category.lower(),
        asset_norm.lower(),
        side_norm.lower(),
        strategy.lower(),
    ]

    forensics_payload: dict[str, Any] = {
        "side": side_norm,
        "exit_reason": reason_norm,
        "mfe_r": mfe_r,
        "mae_r": mae_r,
        "bars_held": bars_held,
        "hold_hours": hold_hours,
        "entry_regime": entry_regime,
        "regime_at_exit": exit_regime,
        "regime_flipped": regime_flipped,
        "stop_distance_atr": stop_distance_atr,
        "funding_rate": funding_rate,
        "planned_rr": planned_rr,
        "post_stop_recovered": post_stop_recovered,
        "breakeven_armed": bool(breakeven_armed),
    }

    return PostMortemForensics(
        mfe_r=mfe_r,
        mae_r=mae_r,
        bars_held=bars_held,
        hold_hours=hold_hours,
        regime_at_exit=exit_regime,
        regime_flipped=regime_flipped,
        stop_distance_atr=stop_distance_atr,
        mistake_category=category,
        lesson_summary=lesson_summary,
        tags=tags,
        forensics=forensics_payload,
    )


__all__ = [
    "MISTAKE_CATEGORIES",
    "MistakeCategory",
    "PostMortemForensics",
    "analyze_closed_trade_forensics",
    "filter_trade_candles",
]
