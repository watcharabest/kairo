from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.engine.rules.ema_pullback import compute_atr, compute_ema, compute_rsi
from app.engine.us_calendar import add_us_trading_days, count_us_trading_days_between

# Frozen v0.9.4/v0.10.0 US Conviction Desk constants (R5 Calm Pullback + 09 Earnings Shield K=5)
US_DESK_SLEEVE_CODE = "US_DESK_U1_US_TREND_CONT"
US_DESK_RANKER_CODE = "R5_CALM_PULLBACK_COMPOSITE"
US_DESK_UNIVERSE_MODE_U2 = "U2_EXPANDED_ATR2"
US_DESK_UNIVERSE_MODE_U1 = "U1_BASELINE"
DEFAULT_EARNINGS_SHIELD_TRADING_DAYS = 5
DIME_MIN_SHARE_PRICE_USD = 6.67
U2_MIN_SHARE_PRICE_USD = 10.0
U2_MIN_ADV50_USD = 5_000_000.0
U2_MIN_ATR_PCT = 2.0
DIME_FEE_RATE_PER_SIDE = 0.001605  # 0.15% + 7% VAT
SL_ATR_MULT = 2.0
TP_ATR_MULT = 5.0                  # 2.5R asymmetric swing target (BE_OFF)
DEFAULT_TIME_STOP_TRADING_DAYS = 25
DEFAULT_SLOT_USD = 184.0
DEFAULT_RISK_CAP_PCT = 0.06
DEFAULT_MAX_CHASE_WARN_PCT = 0.03


class USDeskCashGate(BaseModel):
    desk_status: Literal["ACTIVE", "CASH"]
    allow_entries: bool
    reason: str
    spy_close: float | None = None
    spy_ema20: float | None = None
    spy_ema30: float | None = None
    spy_ema90: float | None = None
    spy_roc20: float | None = None
    spy_roc60: float | None = None
    macro_regime_score: float = 0.0


class USDeskCandidate(BaseModel):
    rank: int = Field(ge=1)
    symbol: str
    sleeve_code: str = US_DESK_SLEEVE_CODE
    close_price: float
    atr14: float
    atr_pct: float
    rsi14: float
    vol_ratio: float
    rs_60: float
    planned_entry: float
    planned_sl: float
    planned_tp: float
    stop_dist_pct: float
    conviction_score: float
    macro_regime_score: float
    stock_volume_score: float
    tie_breaker_score: float
    suggested_notional_usd: float
    suggested_shares: float
    suggested_risk_usd: float
    radar_only: bool = False
    execution_status: str = "ACTIONABLE"
    indicators: dict[str, Any] = Field(default_factory=dict)


class USDeskBlockedCandidate(BaseModel):
    symbol: str
    earnings_date: str
    trading_days_to_earnings: int
    session: str | None = None
    source: str = "finnhub_bulk"
    reason: str


class USDeskScanResult(BaseModel):
    sleeve_code: str = US_DESK_SLEEVE_CODE
    ranker_code: str = US_DESK_RANKER_CODE
    scan_date: str
    desk_status: Literal["ACTIVE", "CASH"]
    cash_gate: USDeskCashGate
    universe_count: int = 0
    eligible_count: int = 0
    earnings_shield_enabled: bool = True
    earnings_shield_window_td: int = DEFAULT_EARNINGS_SHIELD_TRADING_DAYS
    earnings_shield_source: str = "none"
    earnings_shield_blocked: list[USDeskBlockedCandidate] = Field(default_factory=list)
    candidates: list[USDeskCandidate] = Field(default_factory=list)
    radar_preview: list[USDeskCandidate] = Field(default_factory=list)


class USDeskEntryLevels(BaseModel):
    actual_entry_price: float
    signal_close_price: float
    entry_gap_pct: float
    chase_warning: bool
    stop_loss: float
    target_price: float
    stop_dist_pct: float
    entry_date: str
    time_stop_date: str
    time_stop_trading_days: int


class USDeskExitDecision(BaseModel):
    should_alert: bool
    exit_reason: Literal["TP_HIT", "SL_HIT", "TIME_STOP_25TD"] | None = None
    trigger_price: float | None = None
    est_pnl_usd: float | None = None
    est_pnl_pct: float | None = None
    est_r: float | None = None
    reason: str = ""


def _roc(closes: list[float], period: int) -> float | None:
    if period <= 0 or len(closes) <= period:
        return None
    base = closes[-1 - period]
    if base <= 0.0:
        return None
    return (closes[-1] - base) / base


def _compute_stock_volume_score(vol_ratio: float) -> float:
    """Exact Wave 1c stock volume component (0..12)."""
    if 0.95 <= vol_ratio <= 2.2:
        return 12.0
    if vol_ratio < 0.95:
        return max(2.0, 12.0 - (0.95 - vol_ratio) * 18.0)
    if vol_ratio <= 3.5:
        return max(5.0, 12.0 - (vol_ratio - 2.2) * 5.0)
    return 2.0


def _compute_tie_breaker_score(vol_ratio: float, rs_60: float) -> float:
    """Deterministic causal tie-breaker (0..100) for unambiguous #1..#N ranking."""
    vol_center_pts = max(0.0, 50.0 - abs(vol_ratio - 1.5) * 25.0)
    rs_pts = max(0.0, min(50.0, rs_60 * 150.0))
    return round(vol_center_pts + rs_pts, 2)


def evaluate_us_desk_cash_gate(spy_candles: list[dict[str, Any]]) -> USDeskCashGate:
    """Evaluate strictly causal SPY Cash Gate: EMA30 > EMA90 AND Close > EMA20."""
    closes = [float(c["close"]) for c in spy_candles if c.get("close") is not None]
    if len(closes) < 90:
        return USDeskCashGate(
            desk_status="CASH",
            allow_entries=False,
            reason=f"Insufficient SPY history ({len(closes)}/90 bars); defaulting to CASH.",
            spy_close=round(closes[-1], 2) if closes else None,
        )

    ema20_s = compute_ema(closes, 20)
    ema30_s = compute_ema(closes, 30)
    ema90_s = compute_ema(closes, 90)
    if not ema20_s or not ema30_s or not ema90_s:
        return USDeskCashGate(
            desk_status="CASH",
            allow_entries=False,
            reason="SPY EMA series unavailable; defaulting to CASH.",
            spy_close=round(closes[-1], 2),
        )

    spy_close = closes[-1]
    spy_ema20 = ema20_s[-1]
    spy_ema30 = ema30_s[-1]
    spy_ema90 = ema90_s[-1]
    spy_roc20 = _roc(closes, 20) or 0.0
    spy_roc60 = _roc(closes, 60) or 0.0

    spread_30_90 = (spy_ema30 - spy_ema90) / spy_ema90 if spy_ema90 > 0.0 else -0.05
    reg_spread_pts = max(0.0, min(10.0, spread_30_90 * 180.0))
    reg_fast_pts = 4.0 if spy_close > spy_ema20 else 0.0
    reg_mom_pts = max(0.0, min(4.0, (spy_roc20 + 0.01) * 60.0))
    macro_score = round(reg_spread_pts + reg_fast_pts + reg_mom_pts, 2)

    macro_bull = spy_ema30 > spy_ema90
    fast_bull = spy_close > spy_ema20
    if macro_bull and fast_bull:
        return USDeskCashGate(
            desk_status="ACTIVE",
            allow_entries=True,
            reason=f"SPY ACTIVE: EMA30 ({spy_ema30:.2f}) > EMA90 ({spy_ema90:.2f}) and Close ({spy_close:.2f}) > EMA20 ({spy_ema20:.2f}).",
            spy_close=round(spy_close, 2),
            spy_ema20=round(spy_ema20, 2),
            spy_ema30=round(spy_ema30, 2),
            spy_ema90=round(spy_ema90, 2),
            spy_roc20=round(spy_roc20, 4),
            spy_roc60=round(spy_roc60, 4),
            macro_regime_score=macro_score,
        )

    if not macro_bull:
        msg = f"SPY CASH: EMA30 ({spy_ema30:.2f}) <= EMA90 ({spy_ema90:.2f}); hold USD in Dime! FCD."
    else:
        msg = f"SPY CASH: Close ({spy_close:.2f}) <= EMA20 ({spy_ema20:.2f}); short-term trend rollover, hold USD."
    return USDeskCashGate(
        desk_status="CASH",
        allow_entries=False,
        reason=msg,
        spy_close=round(spy_close, 2),
        spy_ema20=round(spy_ema20, 2),
        spy_ema30=round(spy_ema30, 2),
        spy_ema90=round(spy_ema90, 2),
        spy_roc20=round(spy_roc20, 4),
        spy_roc60=round(spy_roc60, 4),
        macro_regime_score=macro_score,
    )


def compute_cap_risk_sizing(
    *,
    entry_price: float,
    stop_loss: float,
    slot_usd: float = DEFAULT_SLOT_USD,
    risk_cap_pct: float = DEFAULT_RISK_CAP_PCT,
) -> dict[str, float]:
    """CAP_RISK_6PCT position sizing: min(slot_usd, (slot_usd * risk_cap_pct) / stop_dist_pct)."""
    if entry_price <= 0.0 or stop_loss <= 0.0 or stop_loss >= entry_price or slot_usd <= 0.0:
        return {"notional_usd": 0.0, "shares": 0.0, "risk_usd": 0.0, "stop_dist_pct": 0.0}
    stop_dist_pct = (entry_price - stop_loss) / entry_price
    notional = min(slot_usd, (slot_usd * risk_cap_pct) / stop_dist_pct)
    shares = notional / entry_price
    risk_usd = notional * stop_dist_pct
    return {
        "notional_usd": round(notional, 2),
        "shares": round(shares, 6),
        "risk_usd": round(risk_usd, 2),
        "stop_dist_pct": round(stop_dist_pct, 6),
    }


def compute_pct_ranks_asc(values: list[float]) -> list[float]:
    """Normalized percentile rank in [0, 1] where SMALLEST value scores 1.0 (average rank on ties)."""
    n = len(values)
    if n <= 1:
        return [1.0] * n
    indexed = sorted(enumerate(values), key=lambda pair: pair[1])
    out = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg_pos = (i + j) / 2.0
        score = 1.0 - (avg_pos / (n - 1))
        for k in range(i, j + 1):
            out[indexed[k][0]] = score
        i = j + 1
    return out


def is_blocked_by_earnings_shield(
    scan_date: date,
    earnings_entry: dict[str, Any] | None,
    *,
    window_trading_days: int = DEFAULT_EARNINGS_SHIELD_TRADING_DAYS,
) -> tuple[bool, int | None, str | None]:
    """Strictly causal 09 Earnings Shield check (0 LLM calls).

    Returns (blocked, trading_days_to_earnings, earnings_date_iso).
    Same-day BMO announcements are allowed (already occurred before close).
    Same-day AMC/UNKNOWN and upcoming 1..K NYSE trading days are blocked.
    """
    if not isinstance(earnings_entry, dict):
        return False, None, None
    raw_date = str(earnings_entry.get("date") or "").strip()[:10]
    if not raw_date:
        return False, None, None
    try:
        ed = date.fromisoformat(raw_date)
    except ValueError:
        return False, None, None
    if ed < scan_date:
        return False, None, None
    if ed == scan_date:
        session = str(earnings_entry.get("hour") or earnings_entry.get("session") or "").strip().lower()
        if session == "bmo":
            return False, 0, ed.isoformat()
        return True, 0, ed.isoformat()
    td = count_us_trading_days_between(scan_date, ed)
    if 1 <= td <= max(0, int(window_trading_days)):
        return True, td, ed.isoformat()
    return False, td, ed.isoformat()


def evaluate_us_desk_symbol(
    symbol: str,
    candles: list[dict[str, Any]],
    *,
    spy_roc60: float,
    macro_regime_score: float,
    slot_usd: float = DEFAULT_SLOT_USD,
    risk_cap_pct: float = DEFAULT_RISK_CAP_PCT,
    min_share_price: float = DIME_MIN_SHARE_PRICE_USD,
    min_adv50_usd: float = 0.0,
    min_atr_pct: float = 1.5,
) -> tuple[bool, dict[str, Any] | None]:
    """Evaluate a single symbol against strictly causal U1/U2 liquidity, volatility & trend filters.

    Returns (is_eligible, raw_candidate_or_None).
    - is_eligible is True when the symbol passes length, min_share_price, and min_adv50_usd floors.
    - raw_candidate_or_None is populated only when the symbol passes ALL pre-shield entry gates.
    """
    clean_sym = symbol.upper().strip()
    if not clean_sym or len(candles) < 65:
        return False, None

    closes = [float(c["close"]) for c in candles]
    volumes = [float(c.get("volume") or 0.0) for c in candles]
    close = closes[-1]
    if close < min_share_price:
        return False, None

    adv50_usd = (
        sum(closes[k] * volumes[k] for k in range(-50, 0)) / 50.0
        if len(closes) >= 50
        else 0.0
    )
    if min_adv50_usd > 0.0 and adv50_usd < min_adv50_usd:
        return False, None

    ema20_s = compute_ema(closes, 20)
    ema50_s = compute_ema(closes, 50)
    rsi14 = compute_rsi(closes, 14)
    atr14 = compute_atr(candles, 14)
    if not ema20_s or len(ema50_s) < 11 or rsi14 is None or atr14 is None or atr14 <= 0.0:
        return True, None

    ema20 = ema20_s[-1]
    ema50 = ema50_s[-1]
    ema50_prev10 = ema50_s[-11]
    roc20 = _roc(closes, 20)
    roc60 = _roc(closes, 60)
    if roc20 is None or roc60 is None:
        return True, None

    rs_60 = roc60 - spy_roc60
    atr_pct = (atr14 / close) * 100.0
    dist_atr = (close - ema20) / atr14

    if not (close > ema20 > ema50 and ema50 > ema50_prev10):
        return True, None
    if not (roc60 > 0.0 and roc20 > 0.0 and rs_60 > 0.0):
        return True, None
    if not (50.0 <= rsi14 <= 70.0):
        return True, None
    if dist_atr > 1.8 or atr_pct < min_atr_pct:
        return True, None

    planned_sl = round(close - SL_ATR_MULT * atr14, 4)
    planned_tp = round(close + TP_ATR_MULT * atr14, 4)
    if planned_sl <= 0.0:
        return True, None

    prior_vols = volumes[-21:-1] if len(volumes) >= 21 else volumes[:-1]
    vol_sma20 = (sum(prior_vols) / len(prior_vols)) if prior_vols else 0.0
    vol_ratio = (volumes[-1] / vol_sma20) if vol_sma20 > 0.0 else 1.0
    stock_vol_score = round(_compute_stock_volume_score(vol_ratio), 2)
    sizing = compute_cap_risk_sizing(
        entry_price=close,
        stop_loss=planned_sl,
        slot_usd=slot_usd,
        risk_cap_pct=risk_cap_pct,
    )

    return True, {
        "symbol": clean_sym,
        "close_price": round(close, 4),
        "atr14": round(atr14, 4),
        "atr_pct": round(atr_pct, 2),
        "rsi14": round(rsi14, 2),
        "vol_ratio": round(vol_ratio, 3),
        "rs_60": round(rs_60, 4),
        "planned_entry": round(close, 4),
        "planned_sl": planned_sl,
        "planned_tp": planned_tp,
        "stop_dist_pct": sizing["stop_dist_pct"],
        "conviction_score": 0.0,
        "macro_regime_score": macro_regime_score,
        "stock_volume_score": stock_vol_score,
        "tie_breaker_score": round(-dist_atr, 4),
        "suggested_notional_usd": sizing["notional_usd"],
        "suggested_shares": sizing["shares"],
        "suggested_risk_usd": sizing["risk_usd"],
        "indicators": {
            "ema20": round(ema20, 4),
            "ema50": round(ema50, 4),
            "ema50_prev10": round(ema50_prev10, 4),
            "roc20": round(roc20, 4),
            "roc60": round(roc60, 4),
            "dist_ema20_atr": round(dist_atr, 3),
            "adv50_usd": round(adv50_usd, 2),
            "ranker_code": US_DESK_RANKER_CODE,
        },
        "_raw_atr_pct": atr_pct,
        "_raw_dist_atr": dist_atr,
        "_r5_composite": 0.0,
    }


def rank_and_shield_us_desk_candidates(
    raw_candidates: list[dict[str, Any]],
    *,
    gate: USDeskCashGate,
    scan_date: str,
    universe_count: int,
    eligible_count: int,
    earnings_map: dict[str, dict[str, Any]] | None = None,
    earnings_shield_enabled: bool = True,
    earnings_shield_window_td: int = DEFAULT_EARNINGS_SHIELD_TRADING_DAYS,
    earnings_shield_source: str = "none",
    radar_only: bool = False,
    execution_status: str = "ACTIONABLE",
    max_candidates: int | None = None,
) -> USDeskScanResult:
    """Apply 09 Earnings Shield (K=5 US TD) and cross-sectional R5 Calm Pullback ranking.

    When radar_only=True (CASH Radar Preview), desk_status stays 'CASH', actionable
    `candidates` is strictly empty ([]), and up to `max_candidates` setups are placed in
    `radar_preview` stamped with radar_only=True and execution_status='BLOCKED_BY_GATE_2'.
    """
    try:
        resolved_date_obj = date.fromisoformat(scan_date[:10])
    except ValueError:
        resolved_date_obj = date.today()

    survivors: list[dict[str, Any]] = []
    blocked_candidates: list[USDeskBlockedCandidate] = []
    for cand in raw_candidates:
        clean_sym = str(cand["symbol"]).upper().strip()
        if earnings_shield_enabled and earnings_map:
            ev_entry = earnings_map.get(clean_sym)
            blocked, td_away, ev_date = is_blocked_by_earnings_shield(
                resolved_date_obj,
                ev_entry,
                window_trading_days=earnings_shield_window_td,
            )
            if blocked and ev_date is not None and td_away is not None:
                ev_session = str(
                    (ev_entry or {}).get("hour") or (ev_entry or {}).get("session") or ""
                ).strip().lower() or None
                ev_src = str((ev_entry or {}).get("source") or earnings_shield_source or "finnhub_bulk")
                blocked_candidates.append(
                    USDeskBlockedCandidate(
                        symbol=clean_sym,
                        earnings_date=ev_date,
                        trading_days_to_earnings=td_away,
                        session=ev_session,
                        source=ev_src,
                        reason=f"Earnings on {ev_date} ({td_away} US trading day{'s' if td_away != 1 else ''} away <= K={earnings_shield_window_td} shield)",
                    )
                )
                continue
        survivors.append(dict(cand, indicators=dict(cand.get("indicators") or {})))

    if survivors:
        calm_ranks = compute_pct_ranks_asc([c["_raw_atr_pct"] for c in survivors])
        pullback_ranks = compute_pct_ranks_asc([c["_raw_dist_atr"] for c in survivors])
        for idx, row in enumerate(survivors):
            r5_comp = 0.5 * calm_ranks[idx] + 0.5 * pullback_ranks[idx]
            row["_r5_composite"] = r5_comp
            row["conviction_score"] = round(r5_comp * 100.0, 2)
            row["tie_breaker_score"] = round(-row["_raw_dist_atr"], 4)
            row["indicators"]["r5_calm_rank"] = round(calm_ranks[idx], 4)
            row["indicators"]["r5_pullback_rank"] = round(pullback_ranks[idx], 4)
            row["indicators"]["r5_composite"] = round(r5_comp, 4)

    survivors.sort(
        key=lambda c: (-c["_r5_composite"], -c["_raw_dist_atr"], c["symbol"])
    )
    if max_candidates is not None and max_candidates >= 0:
        survivors = survivors[:max_candidates]

    eff_status = "BLOCKED_BY_GATE_2" if (radar_only and execution_status == "ACTIONABLE") else execution_status
    ranked: list[USDeskCandidate] = []
    for idx, row in enumerate(survivors, start=1):
        ind = dict(row.get("indicators") or {})
        if radar_only:
            ind["radar_only"] = True
            ind["execution_status"] = eff_status
        ranked.append(
            USDeskCandidate(
                rank=idx,
                radar_only=bool(radar_only),
                execution_status=eff_status,
                **{k: v for k, v in row.items() if not k.startswith("_") and k != "indicators"},
                indicators=ind,
            )
        )

    blocked_candidates.sort(key=lambda b: (b.trading_days_to_earnings, b.symbol))
    return USDeskScanResult(
        scan_date=scan_date,
        desk_status="CASH" if radar_only else "ACTIVE",
        cash_gate=gate,
        universe_count=universe_count,
        eligible_count=eligible_count,
        ranker_code=US_DESK_RANKER_CODE,
        earnings_shield_enabled=earnings_shield_enabled,
        earnings_shield_window_td=earnings_shield_window_td,
        earnings_shield_source=earnings_shield_source,
        earnings_shield_blocked=blocked_candidates,
        candidates=[] if radar_only else ranked,
        radar_preview=ranked if radar_only else [],
    )


def evaluate_us_desk_universe(
    universe: dict[str, list[dict[str, Any]]],
    spy_candles: list[dict[str, Any]],
    *,
    scan_date: str | None = None,
    slot_usd: float = DEFAULT_SLOT_USD,
    risk_cap_pct: float = DEFAULT_RISK_CAP_PCT,
    min_share_price: float = DIME_MIN_SHARE_PRICE_USD,
    min_adv50_usd: float = 0.0,
    min_atr_pct: float = 1.5,
    earnings_map: dict[str, dict[str, Any]] | None = None,
    earnings_shield_enabled: bool = True,
    earnings_shield_window_td: int = DEFAULT_EARNINGS_SHIELD_TRADING_DAYS,
    earnings_shield_source: str = "none",
    configured_universe_count: int | None = None,
) -> USDeskScanResult:
    """Evaluate US_DESK_U1_US_TREND_CONT with R5 Calm Pullback Ranker & 09 Earnings Shield (0 LLM calls)."""
    gate = evaluate_us_desk_cash_gate(spy_candles)
    resolved_date = scan_date or (
        str(spy_candles[-1].get("timestamp") or "")[:10] if spy_candles else date.today().isoformat()
    )

    if not gate.allow_entries:
        resolved_universe_count = (
            int(configured_universe_count)
            if configured_universe_count is not None and int(configured_universe_count) > 0
            else len(universe)
        )
        return USDeskScanResult(
            scan_date=resolved_date,
            desk_status="CASH",
            cash_gate=gate,
            universe_count=resolved_universe_count,
            eligible_count=0,
            ranker_code=US_DESK_RANKER_CODE,
            earnings_shield_enabled=earnings_shield_enabled,
            earnings_shield_window_td=earnings_shield_window_td,
            earnings_shield_source=earnings_shield_source,
            earnings_shield_blocked=[],
            candidates=[],
        )

    spy_roc60 = float(gate.spy_roc60 or 0.0)
    raw_candidates: list[dict[str, Any]] = []
    eligible_count = 0

    for sym, candles in sorted(universe.items()):
        is_elig, cand = evaluate_us_desk_symbol(
            sym,
            candles,
            spy_roc60=spy_roc60,
            macro_regime_score=gate.macro_regime_score,
            slot_usd=slot_usd,
            risk_cap_pct=risk_cap_pct,
            min_share_price=min_share_price,
            min_adv50_usd=min_adv50_usd,
            min_atr_pct=min_atr_pct,
        )
        if is_elig:
            eligible_count += 1
        if cand is not None:
            raw_candidates.append(cand)

    return rank_and_shield_us_desk_candidates(
        raw_candidates,
        gate=gate,
        scan_date=resolved_date,
        universe_count=(
            int(configured_universe_count)
            if configured_universe_count is not None and int(configured_universe_count) > 0
            else len(universe)
        ),
        eligible_count=eligible_count,
        earnings_map=earnings_map,
        earnings_shield_enabled=earnings_shield_enabled,
        earnings_shield_window_td=earnings_shield_window_td,
        earnings_shield_source=earnings_shield_source,
    )


def compute_confirmed_entry_levels(
    *,
    actual_entry_price: float,
    signal_close_price: float,
    atr14: float,
    entry_date: date,
    max_chase_warn_pct: float = DEFAULT_MAX_CHASE_WARN_PCT,
    time_stop_trading_days: int = DEFAULT_TIME_STOP_TRADING_DAYS,
) -> USDeskEntryLevels:
    """Recompute BE_OFF 3-exit levels anchored to operator's actual Dime! fill price."""
    if actual_entry_price <= 0.0:
        raise ValueError("actual_entry_price must be > 0")
    if atr14 <= 0.0:
        raise ValueError("atr14 must be > 0")

    stop_loss = round(actual_entry_price - SL_ATR_MULT * atr14, 4)
    if stop_loss <= 0.0:
        raise ValueError(
            f"Computed stop_loss ({stop_loss}) must be > 0 for entry {actual_entry_price} and ATR14 {atr14}"
        )
    target_price = round(actual_entry_price + TP_ATR_MULT * atr14, 4)
    stop_dist_pct = round((actual_entry_price - stop_loss) / actual_entry_price, 6)

    gap_pct = (
        ((actual_entry_price - signal_close_price) / signal_close_price) * 100.0
        if signal_close_price > 0.0
        else 0.0
    )
    chase_warn = bool(
        signal_close_price > 0.0
        and (
            actual_entry_price > signal_close_price * (1.0 + max_chase_warn_pct)
            or actual_entry_price < signal_close_price - 1.5 * atr14
        )
    )
    ts_date = add_us_trading_days(entry_date, time_stop_trading_days)
    return USDeskEntryLevels(
        actual_entry_price=round(actual_entry_price, 4),
        signal_close_price=round(signal_close_price, 4),
        entry_gap_pct=round(gap_pct, 3),
        chase_warning=chase_warn,
        stop_loss=stop_loss,
        target_price=target_price,
        stop_dist_pct=stop_dist_pct,
        entry_date=entry_date.isoformat(),
        time_stop_date=ts_date.isoformat(),
        time_stop_trading_days=time_stop_trading_days,
    )


def evaluate_us_desk_exit(
    position: dict[str, Any],
    *,
    live_price: float | None,
    current_date_et: date,
) -> USDeskExitDecision:
    """Pure 3-exit check (BE_OFF): SL_HIT, TP_HIT, or TIME_STOP_25TD."""
    entry_p = float(position.get("actual_entry_price") or 0.0)
    sl = float(position.get("stop_loss") or 0.0)
    tp = float(position.get("target_price") or 0.0)
    shares = float(position.get("shares") or 0.0)
    raw_ts_date = str(position.get("time_stop_date") or "")[:10]
    ts_date = date.fromisoformat(raw_ts_date) if raw_ts_date else None

    if entry_p <= 0.0 or sl <= 0.0 or tp <= 0.0 or shares <= 0.0:
        return USDeskExitDecision(should_alert=False, reason="Invalid position levels.")

    risk_usd = (entry_p - sl) * shares

    def _est(trigger: float) -> tuple[float, float, float]:
        gross = (trigger - entry_p) * shares
        fee = (entry_p * shares + trigger * shares) * DIME_FEE_RATE_PER_SIDE
        net = gross - fee
        pct = (net / (entry_p * shares)) * 100.0 if entry_p * shares > 0 else 0.0
        r_val = net / risk_usd if risk_usd > 0 else 0.0
        return round(net, 2), round(pct, 2), round(r_val, 2)

    if live_price is not None and live_price > 0.0:
        if live_price <= sl:
            pnl, pct, r_val = _est(live_price)
            return USDeskExitDecision(
                should_alert=True,
                exit_reason="SL_HIT",
                trigger_price=round(live_price, 4),
                est_pnl_usd=pnl,
                est_pnl_pct=pct,
                est_r=r_val,
                reason=f"Live price ${live_price:.2f} <= SL ${sl:.2f}.",
            )
        if live_price >= tp:
            pnl, pct, r_val = _est(live_price)
            return USDeskExitDecision(
                should_alert=True,
                exit_reason="TP_HIT",
                trigger_price=round(live_price, 4),
                est_pnl_usd=pnl,
                est_pnl_pct=pct,
                est_r=r_val,
                reason=f"Live price ${live_price:.2f} >= TP ${tp:.2f}.",
            )

    if ts_date is not None and current_date_et >= ts_date:
        ref_price = float(live_price) if (live_price is not None and live_price > 0.0) else entry_p
        pnl, pct, r_val = _est(ref_price)
        return USDeskExitDecision(
            should_alert=True,
            exit_reason="TIME_STOP_25TD",
            trigger_price=round(ref_price, 4),
            est_pnl_usd=pnl,
            est_pnl_pct=pct,
            est_r=r_val,
            reason=f"US trading date {current_date_et.isoformat()} >= time_stop_date {ts_date.isoformat()} (25 trading days).",
        )

    return USDeskExitDecision(should_alert=False, reason="Position remains OPEN within TP/SL/25td bounds.")


def compute_dime_realized_pnl(
    *,
    entry_price: float,
    exit_price: float,
    shares: float,
    stop_loss: float,
    used_free_quota_leg: bool = False,
) -> dict[str, float]:
    """Compute exact Dime! Smart Commission realized net PnL (USD, %, R)."""
    entry_notional = entry_price * shares
    exit_notional = exit_price * shares
    entry_fee = 0.0 if used_free_quota_leg else entry_notional * DIME_FEE_RATE_PER_SIDE
    exit_fee = exit_notional * DIME_FEE_RATE_PER_SIDE
    total_fee = entry_fee + exit_fee
    gross_pnl = (exit_price - entry_price) * shares
    net_pnl = gross_pnl - total_fee
    net_pct = (net_pnl / entry_notional) * 100.0 if entry_notional > 0.0 else 0.0
    risk_usd = (entry_price - stop_loss) * shares
    realized_r = net_pnl / risk_usd if risk_usd > 0.0 else 0.0
    return {
        "dime_fee_usd": round(total_fee, 4),
        "realized_pnl_usd": round(net_pnl, 4),
        "realized_pnl_pct": round(net_pct, 4),
        "realized_r": round(realized_r, 4),
    }


__all__ = [
    "DEFAULT_EARNINGS_SHIELD_TRADING_DAYS",
    "DEFAULT_MAX_CHASE_WARN_PCT",
    "DEFAULT_RISK_CAP_PCT",
    "DEFAULT_SLOT_USD",
    "DEFAULT_TIME_STOP_TRADING_DAYS",
    "DIME_FEE_RATE_PER_SIDE",
    "DIME_MIN_SHARE_PRICE_USD",
    "SL_ATR_MULT",
    "TP_ATR_MULT",
    "U2_MIN_ADV50_USD",
    "U2_MIN_ATR_PCT",
    "U2_MIN_SHARE_PRICE_USD",
    "USDeskBlockedCandidate",
    "USDeskCandidate",
    "USDeskCashGate",
    "USDeskEntryLevels",
    "USDeskExitDecision",
    "USDeskScanResult",
    "US_DESK_RANKER_CODE",
    "US_DESK_SLEEVE_CODE",
    "US_DESK_UNIVERSE_MODE_U1",
    "US_DESK_UNIVERSE_MODE_U2",
    "compute_cap_risk_sizing",
    "compute_confirmed_entry_levels",
    "compute_dime_realized_pnl",
    "compute_pct_ranks_asc",
    "evaluate_us_desk_cash_gate",
    "evaluate_us_desk_exit",
    "evaluate_us_desk_symbol",
    "evaluate_us_desk_universe",
    "is_blocked_by_earnings_shield",
    "rank_and_shield_us_desk_candidates",
]
