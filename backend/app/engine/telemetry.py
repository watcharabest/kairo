from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

AgentId = Literal[
    "scout",
    "gatekeeper",
    "strategist",
    "gap_sentinel",
    "ml_oracle",
    "catalyst",
    "investment_committee",
    "risk_coach",
]
AgentState = Literal["IDLE", "ACTIVE", "PASS", "REJECT", "ALERT", "ERROR"]
TelemetryMarket = Literal["US", "CRYPTO", "MACRO"]

AGENT_ORDER: tuple[AgentId, ...] = (
    "scout",
    "gatekeeper",
    "strategist",
    "gap_sentinel",
    "ml_oracle",
    "catalyst",
    "investment_committee",
    "risk_coach",
)

AGENT_CATALOG: dict[AgentId, dict[str, str]] = {
    "scout": {
        "name": "Scout",
        "role": "Market Data & Watchlist Scanner",
    },
    "gatekeeper": {
        "name": "Gatekeeper",
        "role": "Macro Regime & Breadth Filter",
    },
    "strategist": {
        "name": "Strategist",
        "role": "EMA Pullback & Entry/SL/TP Setup",
    },
    "gap_sentinel": {
        "name": "Gap Sentinel",
        "role": "ATR-Normalized Gap Guardrail",
    },
    "ml_oracle": {
        "name": "ML Oracle",
        "role": "Per-Market Pooled LightGBM Meta-Labeling",
    },
    "catalyst": {
        "name": "Catalyst",
        "role": "News/Catalyst & Final Execution / Alerting",
    },
    "investment_committee": {
        "name": "Investment Committee",
        "role": "Bull/Bear Debate & Portfolio Judge Verdict",
    },
    "risk_coach": {
        "name": "Chief Risk & Coach",
        "role": "Portfolio Heat Guard & Reflective Memory Coach",
    },
}

_STAGE_TO_AGENT: dict[str, AgentId] = {
    "scan_start": "scout",
    "fetch_candles": "scout",
    "regime_gate": "gatekeeper",
    "kill_switch": "gatekeeper",
    "evaluate_rule": "strategist",
    "risk_gate": "strategist",
    "gap_guardrail": "gap_sentinel",
    "meta_labeling": "ml_oracle",
    "catalyst_agent": "catalyst",
    "investment_committee": "investment_committee",
    "cro_guard": "risk_coach",
    "reflective_memory": "risk_coach",
    "pick_created": "catalyst",
    "line_notify": "catalyst",
    "auto_settlement": "catalyst",
    "breakeven_armed": "catalyst",
    "paper_order_opened": "catalyst",
    "sniper_watch_heartbeat": "catalyst",
    "scan_complete": "catalyst",
}


class AgentTelemetryEvent(BaseModel):
    """Strict typed telemetry event emitted by one of Kairo's 6 autonomous units."""

    run_id: str
    agent_id: AgentId
    state: AgentState
    ticker: str | None = None
    market: TelemetryMarket
    formula: str
    metrics: dict[str, float | int | bool | str | None] = Field(default_factory=dict)
    summary: str
    timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class AgentLiveStatus(BaseModel):
    """Latest aggregated status of a single autonomous unit for the God-View UI."""

    agent_id: AgentId
    name: str
    role: str
    state: AgentState = "IDLE"
    last_active_at: str | None = None
    last_ticker: str | None = None
    last_market: TelemetryMarket | None = None
    last_formula: str = ""
    last_metrics: dict[str, float | int | bool | str | None] = Field(default_factory=dict)
    last_summary: str = "Standing by for next scheduled patrol."
    pass_count: int = Field(default=0, ge=0)
    reject_count: int = Field(default=0, ge=0)
    alert_count: int = Field(default=0, ge=0)
    error_count: int = Field(default=0, ge=0)


def build_telemetry_event(
    *,
    run_id: str,
    agent_id: AgentId,
    state: AgentState,
    market: TelemetryMarket,
    formula: str,
    summary: str,
    ticker: str | None = None,
    metrics: dict[str, Any] | None = None,
    timestamp: str | None = None,
) -> AgentTelemetryEvent:
    """Create a validated structured telemetry event with clean scalar metrics."""
    clean_metrics: dict[str, float | int | bool | str | None] = {}
    for k, v in (metrics or {}).items():
        if v is None or isinstance(v, (bool, int, float, str)):
            clean_metrics[str(k)] = v
        else:
            clean_metrics[str(k)] = str(v)

    return AgentTelemetryEvent(
        run_id=str(run_id),
        agent_id=agent_id,
        state=state,
        ticker=ticker.upper().strip() if ticker else None,
        market=market,
        formula=formula.strip(),
        metrics=clean_metrics,
        summary=summary.strip(),
        timestamp=timestamp or datetime.now(timezone.utc).isoformat(),
    )


def extract_telemetry_event_from_log(log_row: dict[str, Any]) -> AgentTelemetryEvent | None:
    """Parse an AgentTelemetryEvent from a kairo_bot_logs row (with legacy fallback)."""
    meta = log_row.get("meta")
    if not isinstance(meta, dict):
        meta = {}

    embedded = meta.get("telemetry")
    if isinstance(embedded, dict):
        try:
            return AgentTelemetryEvent.model_validate(embedded)
        except Exception:
            pass

    agent_raw = meta.get("agent_id")
    if agent_raw in AGENT_CATALOG:
        try:
            return AgentTelemetryEvent(
                run_id=str(log_row.get("run_id") or ""),
                agent_id=agent_raw,
                state=meta.get("state", "ACTIVE"),
                ticker=meta.get("ticker") or meta.get("symbol"),
                market=meta.get("market", "US"),
                formula=str(meta.get("formula") or ""),
                metrics=meta.get("metrics") if isinstance(meta.get("metrics"), dict) else {},
                summary=str(meta.get("summary") or log_row.get("message") or ""),
                timestamp=str(
                    meta.get("timestamp")
                    or log_row.get("created_at")
                    or datetime.now(timezone.utc).isoformat()
                ),
            )
        except Exception:
            pass

    # Graceful legacy reconstruction for historical rows written before Phase 6A.2
    stage = str(log_row.get("stage") or "").strip()
    mapped_agent = _STAGE_TO_AGENT.get(stage)
    if mapped_agent is None:
        return None

    level = str(log_row.get("level") or "INFO").upper()
    if stage == "scan_complete" and meta.get("regime_blocked") is True:
        mapped_agent = "gatekeeper"
        inferred_state: AgentState = "REJECT"
    elif level == "ERROR":
        inferred_state = "ERROR"
    elif level == "WARN":
        inferred_state = "REJECT"
    elif stage in ("pick_created", "line_notify"):
        inferred_state = "ALERT"
    else:
        inferred_state = "PASS"

    market_raw = str(meta.get("market") or ("MACRO" if mapped_agent == "gatekeeper" else "US")).upper()
    market_val: TelemetryMarket = (
        "CRYPTO"
        if market_raw == "CRYPTO"
        else ("MACRO" if market_raw == "MACRO" else "US")
    )
    ticker_val = meta.get("symbol") or meta.get("ticker")
    return build_telemetry_event(
        run_id=str(log_row.get("run_id") or "legacy-run"),
        agent_id=mapped_agent,
        state=inferred_state,
        ticker=str(ticker_val) if ticker_val else None,
        market=market_val,
        formula=str(meta.get("threshold_formula") or f"stage == {stage}"),
        metrics={
            k: v
            for k, v in meta.items()
            if isinstance(v, (bool, int, float)) and k not in ("demo_mode",)
        },
        summary=str(log_row.get("message") or stage),
        timestamp=str(log_row.get("created_at") or datetime.now(timezone.utc).isoformat()),
    )


def aggregate_live_agent_statuses(
    events: list[AgentTelemetryEvent],
) -> list[AgentLiveStatus]:
    """Fold a chronological sequence of telemetry events into 6 live agent status cards."""
    by_agent: dict[AgentId, AgentLiveStatus] = {
        agent_id: AgentLiveStatus(
            agent_id=agent_id,
            name=AGENT_CATALOG[agent_id]["name"],
            role=AGENT_CATALOG[agent_id]["role"],
        )
        for agent_id in AGENT_ORDER
    }

    for ev in events:
        card = by_agent[ev.agent_id]
        card.state = ev.state
        card.last_active_at = ev.timestamp
        card.last_ticker = ev.ticker
        card.last_market = ev.market
        card.last_formula = ev.formula
        card.last_metrics = dict(ev.metrics)
        card.last_summary = ev.summary
        if ev.state == "PASS":
            card.pass_count += 1
        elif ev.state == "REJECT":
            card.reject_count += 1
        elif ev.state == "ALERT":
            card.alert_count += 1
        elif ev.state == "ERROR":
            card.error_count += 1

    return [by_agent[agent_id] for agent_id in AGENT_ORDER]


def build_deterministic_replay_sequence(
    *,
    run_id: str = "replay-patrol-us-001",
    market: Literal["US", "CRYPTO"] = "US",
) -> list[AgentTelemetryEvent]:
    """Generate a realistic deterministic 6-agent patrol sequence with real formulas/metrics.

    Used by GET /api/telemetry/replay when no recent multi-stage run exists in Supabase
    (e.g., fresh deploy or extended BEAR regime) so the God-View UI can animate a full funnel.
    """
    base_ts = datetime.now(timezone.utc) - timedelta(seconds=24)

    def _ts(offset_sec: int) -> str:
        return (base_ts + timedelta(seconds=offset_sec)).isoformat()

    return [
        build_telemetry_event(
            run_id=run_id,
            agent_id="scout",
            state="PASS",
            ticker=None,
            market=market,
            formula="loaded_symbols == watchlist_size AND min_bars >= 55",
            metrics={
                "watchlist_size": 8,
                "loaded_symbols": 8,
                "fetch_errors": 0,
                "bars_per_symbol": 126,
            },
            summary="Scout loaded 8/8 US watchlist tickers (126 daily bars each, 0 fetch errors).",
            timestamp=_ts(0),
        ),
        build_telemetry_event(
            run_id=run_id,
            agent_id="gatekeeper",
            state="PASS",
            ticker="SPY",
            market="MACRO",
            formula="EMA30 > EMA90 AND close > EMA90",
            metrics={
                "close": 594.20,
                "ema30": 588.45,
                "ema90": 574.10,
                "allow_longs": True,
            },
            summary="Gatekeeper confirmed SPY BULL regime (EMA30 588.45 > EMA90 574.10); longs unlocked.",
            timestamp=_ts(3),
        ),
        build_telemetry_event(
            run_id=run_id,
            agent_id="strategist",
            state="REJECT",
            ticker="MSFT",
            market=market,
            formula="close > EMA20 > EMA50 AND 42.0 <= RSI14 <= 65.0",
            metrics={
                "close": 421.80,
                "ema20": 424.15,
                "ema50": 419.60,
                "rsi14": 46.2,
                "atr14": 6.42,
            },
            summary="MSFT rejected by Strategist: close 421.80 below EMA20 424.15.",
            timestamp=_ts(6),
        ),
        build_telemetry_event(
            run_id=run_id,
            agent_id="strategist",
            state="PASS",
            ticker="NVDA",
            market=market,
            formula="close > EMA20 > EMA50 AND 42.0 <= RSI14 <= 65.0 AND rr_ratio >= 2.0",
            metrics={
                "close": 138.40,
                "ema20": 136.90,
                "ema50": 131.25,
                "rsi14": 54.8,
                "atr14": 4.20,
                "entry_high": 138.16,
                "stop_loss": 129.34,
                "target_price": 160.21,
                "rr_ratio": 2.5,
            },
            summary="NVDA passed Strategist: EMA20 pullback valid with planned R:R 1:2.50.",
            timestamp=_ts(9),
        ),
        build_telemetry_event(
            run_id=run_id,
            agent_id="strategist",
            state="PASS",
            ticker="AVGO",
            market=market,
            formula="close > EMA20 > EMA50 AND 42.0 <= RSI14 <= 65.0 AND rr_ratio >= 2.0",
            metrics={
                "close": 182.10,
                "ema20": 179.80,
                "ema50": 172.40,
                "rsi14": 57.1,
                "atr14": 5.10,
                "entry_high": 181.33,
                "stop_loss": 170.62,
                "target_price": 208.11,
                "rr_ratio": 2.5,
            },
            summary="AVGO passed Strategist: EMA20 pullback valid with planned R:R 1:2.50.",
            timestamp=_ts(11),
        ),
        build_telemetry_event(
            run_id=run_id,
            agent_id="gap_sentinel",
            state="REJECT",
            ticker="AVGO",
            market=market,
            formula="[US] chase_atr <= 0.85 AND |overnight_gap_atr| <= 1.25 AND effective_rr >= 1.50",
            metrics={
                "live_price": 189.20,
                "planned_entry": 181.33,
                "gap_pct": 0.0434,
                "gap_atr": 1.543,
                "overnight_gap_atr": 1.392,
                "effective_rr": 1.02,
            },
            summary="AVGO filtered by Gap Sentinel: chase +1.54 ATR exceeds 0.85 ATR shock/chase cap.",
            timestamp=_ts(14),
        ),
        build_telemetry_event(
            run_id=run_id,
            agent_id="gap_sentinel",
            state="PASS",
            ticker="NVDA",
            market=market,
            formula="[US] chase_atr <= 0.85 AND |overnight_gap_atr| <= 1.25 AND effective_rr >= 1.50",
            metrics={
                "live_price": 139.65,
                "planned_entry": 138.16,
                "gap_pct": 0.0108,
                "gap_atr": 0.355,
                "overnight_gap_atr": 0.298,
                "effective_rr": 1.99,
            },
            summary="NVDA cleared Gap Sentinel: normal US open (+0.36 ATR chase, effective R:R 1:1.99).",
            timestamp=_ts(16),
        ),
        build_telemetry_event(
            run_id=run_id,
            agent_id="ml_oracle",
            state="PASS",
            ticker="NVDA",
            market=market,
            formula="pooled_lgbm_prob(US) >= 0.55 (min_samples >= 20)",
            metrics={
                "meta_prob": 0.684,
                "threshold": 0.55,
                "pooled_samples": 534,
                "pooled_tickers": 8,
            },
            summary="NVDA cleared ML Oracle: US pooled LightGBM prob 68.4% (HIGH tier, 534 pooled samples).",
            timestamp=_ts(19),
        ),
        build_telemetry_event(
            run_id=run_id,
            agent_id="catalyst",
            state="ALERT",
            ticker="NVDA",
            market=market,
            formula="conviction_score >= 3 AND gap_status == ACTIONABLE",
            metrics={
                "conviction_score": 4,
                "headlines_count": 5,
                "risk_flags_count": 0,
                "effective_rr": 1.99,
                "meta_prob": 0.684,
            },
            summary="NVDA approved by Catalyst (conviction 4/5) and dispatched to trade picks & LINE alert.",
            timestamp=_ts(22),
        ),
        build_telemetry_event(
            run_id=run_id,
            agent_id="investment_committee",
            state="PASS",
            ticker="NVDA",
            market=market,
            formula="verdict in (APPROVE, REDUCE_SIZE)",
            metrics={
                "verdict": "APPROVE",
                "size_multiplier": 1.0,
                "confidence": 84,
                "bull_conviction": 82,
                "bear_conviction": 44,
            },
            summary="NVDA approved by Investment Committee (1.0x size, confidence 84/100).",
            timestamp=_ts(24),
        ),
        build_telemetry_event(
            run_id=run_id,
            agent_id="risk_coach",
            state="PASS",
            ticker="NVDA",
            market=market,
            formula="projected_heat_pct <= 3.50 AND correlated_positions < 2",
            metrics={
                "action": "APPROVE",
                "current_heat_pct": 0.0,
                "projected_heat_pct": 1.0,
                "max_heat_pct": 3.5,
                "recent_lessons_count": 1,
            },
            summary="NVDA cleared CRO Portfolio Guard (heat 1.00% / 3.50%, 0 correlated).",
            timestamp=_ts(26),
        ),
    ]


__all__ = [
    "AGENT_CATALOG",
    "AGENT_ORDER",
    "AgentId",
    "AgentLiveStatus",
    "AgentState",
    "AgentTelemetryEvent",
    "TelemetryMarket",
    "aggregate_live_agent_statuses",
    "build_deterministic_replay_sequence",
    "build_telemetry_event",
    "extract_telemetry_event_from_log",
]
