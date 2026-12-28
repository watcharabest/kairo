from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.core.supabase import get_supabase_admin
from app.engine.catalyst import evaluate_earnings_blackout
from app.engine.catalyst_agent import CatalystAgent
from app.engine.execution_adapter import get_execution_adapter
from app.engine.gap_guardrail import evaluate_gap_guardrail
from app.engine.meta_labeling import (
    MetaLabelingModel,
    fit_pooled_meta_model,
    score_candidate_with_meta_model,
)
from app.engine.news_fetcher import fetch_news_headlines
from app.engine.position_sizer import calculate_position_size
from app.engine.proximity_radar import compute_proximity_candidates
from app.engine.regime_gate import evaluate_macro_regime
from app.engine.risk_gate import validate_trade_plan
from app.engine.risk_ledger import extract_open_trades
from app.engine.rules.ema_pullback import (
    compute_atr,
    compute_ema,
    compute_rsi,
    evaluate_ema_pullback,
)
from app.engine.rules.strategist import evaluate_strategist_candidates
from app.engine.sniper_watch import evaluate_pick_live_status, resolve_pick_side
from app.engine.telemetry import (
    AgentId,
    AgentState,
    TelemetryMarket,
    build_telemetry_event,
)
from app.routers.ledger import fetch_risk_state
from app.services.finnhub_client import (
    get_company_news,
    get_upcoming_earnings,
    is_finnhub_configured,
)
from app.services.line_client import (
    dispatch_pick_line_alert,
    dispatch_sniper_line_alert,
)
from app.services.market_data import (
    DEFAULT_CRYPTO_WATCHLIST,
    DEFAULT_US_WATCHLIST,
    fetch_benchmark_candles,
    fetch_crypto_candles,
    fetch_crypto_candles_batch,
    fetch_latest_price,
    fetch_latest_prices_batch,
    fetch_us_candles,
    fetch_us_candles_batch,
    get_watchlist,
)
from app.engine.funding_filter import evaluate_funding_filter, fetch_binance_funding_rates
from app.engine.funnel import build_scan_funnel, diagnose_symbol_near_miss
from app.engine.portfolio_guard import OpenPositionRisk, evaluate_portfolio_guard
from app.engine.rules.ema_pullback import evaluate_ema_pullback_short
from app.engine.rules.shadow_lab import collect_shadow_lab_candidates
from app.engine.universe_screener import screen_market_watchlist
from app.services.investment_committee import InvestmentCommitteeService
from app.services.reflective_coach import ReflectiveMemoryService
from app.services.model_cache import (
    load_cached_meta_model,
    save_cached_meta_model,
)
from app.services.proximity_store import persist_proximity_radar
from app.services.settlement import SettlementSummary, settle_open_paper_trades
from app.engine.us_conviction_desk import (
    evaluate_us_desk_cash_gate,
    evaluate_us_desk_universe,
)
from app.services.earnings_shield import fetch_us_desk_earnings_map
from app.services.shadow_ledger import (
    get_open_shadow_positions,
    get_open_shadow_symbols,
    open_shadow_position,
    settle_shadow_positions,
)
from app.services.haa_sleeve import (
    evaluate_haa_top2_pos_filter,
    fetch_haa_etf_closes,
    persist_haa_sleeve_snapshot,
)
from app.services.us_desk_service import (
    check_us_desk_exits,
    persist_us_desk_scan,
    resolve_us_desk_universe_config,
    scan_us_desk_chunked,
)


def _run_haa_orthogonal_sleeve(db: Any, settings: Settings) -> dict[str, Any] | None:
    """Evaluate and persist orthogonal HAA_Top2_PosFilter sleeve (fail-open, isolated from R5)."""
    try:
        closes_map, latest_date = fetch_haa_etf_closes()
        decision = evaluate_haa_top2_pos_filter(
            closes_map,
            as_of_date=latest_date,
            fcd_annual_rate=settings.haa_fcd_annual_rate,
            rt_fee_rate=settings.haa_rt_fee_rate,
        )
        return persist_haa_sleeve_snapshot(db, decision)
    except Exception as exc:
        logger.warning("Orthogonal HAA sleeve evaluation skipped: %s", exc)
        return {"persisted": False, "error": str(exc)}

_DEFAULT_FETCH_US_CANDLES = fetch_us_candles
_DEFAULT_FETCH_CRYPTO_CANDLES = fetch_crypto_candles

router = APIRouter(prefix="/jobs", tags=["jobs"])


def _build_return_series_map(
    universe: dict[str, list[dict[str, Any]]],
    *,
    lookback: int = 30,
) -> dict[str, list[float]]:
    """Compute trailing simple close-to-close return series per symbol for CRO correlation guard."""
    out: dict[str, list[float]] = {}
    for raw_sym, candles in universe.items():
        if not candles or len(candles) < 11:
            continue
        sym = str(raw_sym).upper().strip()
        if not sym:
            continue
        tail = candles[-(max(11, int(lookback)) + 1) :]
        returns: list[float] = []
        for i in range(1, len(tail)):
            try:
                prev_c = float(tail[i - 1]["close"])
                curr_c = float(tail[i]["close"])
            except (KeyError, TypeError, ValueError):
                continue
            if prev_c > 0.0 and curr_c > 0.0:
                returns.append((curr_c - prev_c) / prev_c)
        if len(returns) >= 10:
            out[sym] = returns
    return out


def _hydrate_open_paper_position_risks(
    db: Any,
    starting_equity: float,
) -> list[OpenPositionRisk]:
    """Hydrate currently OPEN kairo_paper_ledger positions into OpenPositionRisk records."""
    if db is None:
        return []
    equity = max(1.0, float(starting_equity))
    try:
        resp = (
            db.table("kairo_paper_ledger")
            .select("*")
            .order("created_at", desc=False)
            .execute()
        )
        open_trades = extract_open_trades([dict(r) for r in (resp.data or [])])
    except Exception:
        return []
    risks: list[OpenPositionRisk] = []
    for trade in open_trades:
        sym = str(trade.get("symbol") or "").upper().strip()
        if not sym:
            continue
        asset_cls = str(trade.get("asset_class") or "US").upper().strip() or "US"
        entry_p = float(trade.get("price") or 0.0)
        init_sl = float(trade.get("initial_stop_loss") or trade.get("stop_loss") or 0.0)
        qty = float(trade.get("quantity") or 0.0)
        risk_usd = abs(entry_p - init_sl) * qty if (entry_p > 0.0 and init_sl > 0.0 and qty > 0.0) else 0.0
        risk_pct = round((risk_usd / equity) * 100.0, 4) if risk_usd > 0.0 else 1.0
        risks.append(OpenPositionRisk(symbol=sym, asset_class=asset_cls, risk_pct=risk_pct))
    return risks


def _resolve_scan_watchlist(
    market: Literal["US", "CRYPTO"],
    body_symbols: list[str] | None,
    settings: Any,
    *,
    regime: Literal["BULL", "BEAR"] = "BULL",
) -> tuple[list[str], dict[str, Any]]:
    """Resolve watchlist via explicit symbols or Stage-2 dynamic universe screener."""
    if body_symbols:
        syms = [s.upper().strip() for s in body_symbols if s and s.strip()]
        return syms, {
            "universe_scanned_count": len(syms),
            "shortlist_count": len(syms),
            "screener_mode": "explicit_symbols",
            "duration_ms": 0.0,
            "cache_hit": False,
        }
    res = screen_market_watchlist(market, settings=settings, regime=regime)
    return list(res.symbols), {
        "universe_scanned_count": res.universe_scanned_count,
        "shortlist_count": res.shortlist_count,
        "screener_mode": res.screener_mode,
        "duration_ms": res.duration_ms,
        "cache_hit": res.cache_hit,
    }


def _emit_missing_agent_stage_summaries(
    db: Any,
    run_id: str,
    *,
    market: Literal["US", "CRYPTO"],
    emitted_agents: set[str],
    upstream_blocker: str,
    benchmark: str,
) -> None:
    """Emit one concise stage-summary log for any of the 8 agents that had 0 incoming candidates."""
    if db is None:
        return
    defaults: list[tuple[AgentId, str, str]] = [
        ("scout", "fetch_candles", "watchlist_size >= 1"),
        ("gatekeeper", "regime_gate", "EMA30 > EMA90"),
        ("strategist", "evaluate_rule", "EMA_PULLBACK OR VOLATILITY_SQUEEZE"),
        ("gap_sentinel", "gap_guardrail", "chase_atr <= max AND effective_rr >= 1.50"),
        ("ml_oracle", "meta_labeling", "pooled_lgbm_prob >= 0.55"),
        ("catalyst", "catalyst_agent", "earnings_blackout == False AND conviction >= 3"),
        ("investment_committee", "investment_committee", "verdict in (APPROVE, REDUCE_SIZE)"),
        ("risk_coach", "cro_guard", "projected_heat_pct <= 3.50 AND correlated < 2"),
    ]
    for agent_id, stage, formula in defaults:
        if agent_id in emitted_agents:
            continue
        _write_telemetry_log(
            db,
            run_id,
            stage=stage,
            agent_id=agent_id,
            state="IDLE",
            market="MACRO" if agent_id == "gatekeeper" else market,
            ticker=benchmark if agent_id == "gatekeeper" else None,
            formula=formula,
            summary=f"Standby: 0 incoming candidates (upstream blocked by {upstream_blocker}).",
            metrics={
                "evaluated": 0,
                "passed": 0,
                "rejected": 0,
                "upstream_blocked_by": upstream_blocker,
            },
            level="INFO",
        )


class ScanRequest(BaseModel):
    market: Literal["US", "CRYPTO"]
    demo_mode: bool = False
    symbols: list[str] | None = None
    bypass_regime: bool = False
    force_retrain: bool = False


def verify_cron_secret(
    x_cron_secret: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> None:
    if settings.cron_secret and x_cron_secret != settings.cron_secret:
        raise HTTPException(status_code=401, detail="Invalid X-Cron-Secret")


def _generate_uptrend_pullback_candles(
    base_price: float,
    step_pct: float = 0.0045,
    pullback_bars: int = 4,
    pullback_pct: float = 0.004,
    total_bars: int = 65,
) -> list[dict[str, float]]:
    """Deterministic OHLCV fixture: steady uptrend followed by a healthy EMA20 pullback."""
    candles: list[dict[str, float]] = []
    price = base_price
    rally_bars = total_bars - pullback_bars
    for i in range(total_bars):
        if i < rally_bars:
            drift = step_pct if i % 3 != 0 else -step_pct * 0.55
        elif i < total_bars - 1:
            drift = -pullback_pct * 1.35
        else:
            drift = pullback_pct * 0.5
        open_p = price
        close_p = round(open_p * (1.0 + drift), 4)
        spread = max(abs(close_p - open_p), open_p * 0.006)
        high_p = round(max(open_p, close_p) + spread * 0.55, 4)
        low_p = round(min(open_p, close_p) - spread * 0.55, 4)
        candles.append(
            {
                "open": open_p,
                "high": high_p,
                "low": low_p,
                "close": close_p,
                "volume": 1_000_000.0 + i * 5_000.0,
            }
        )
        price = close_p
    return candles


def _generate_downtrend_candles(
    base_price: float,
    total_bars: int = 65,
) -> list[dict[str, float]]:
    """Deterministic OHLCV fixture in a downtrend (should be filtered out)."""
    candles: list[dict[str, float]] = []
    price = base_price
    for i in range(total_bars):
        open_p = price
        close_p = round(open_p * (0.996 if i % 3 != 0 else 1.001), 4)
        spread = open_p * 0.006
        candles.append(
            {
                "open": open_p,
                "high": round(max(open_p, close_p) + spread * 0.4, 4),
                "low": round(min(open_p, close_p) - spread * 0.4, 4),
                "close": close_p,
                "volume": 800_000.0,
            }
        )
        price = close_p
    return candles


def _get_demo_universe(market: Literal["US", "CRYPTO"]) -> dict[str, list[dict[str, float]]]:
    if market == "US":
        return {
            "NVDA": _generate_uptrend_pullback_candles(115.0, step_pct=0.005, pullback_bars=4),
            "MSFT": _generate_uptrend_pullback_candles(395.0, step_pct=0.0038, pullback_bars=3),
            "INTC": _generate_downtrend_candles(32.0),
        }
    return {
        "BTCUSDT": _generate_uptrend_pullback_candles(78_000.0, step_pct=0.0048, pullback_bars=4),
        "SOLUSDT": _generate_uptrend_pullback_candles(162.0, step_pct=0.0052, pullback_bars=4),
        "DOGEUSDT": _generate_downtrend_candles(0.24),
    }


def _write_log(
    db: Any,
    run_id: str,
    level: Literal["INFO", "WARN", "ERROR"],
    stage: str,
    message: str,
    meta: dict[str, Any] | None = None,
) -> None:
    if db is None:
        return
    db.table("kairo_bot_logs").insert(
        {
            "run_id": run_id,
            "level": level,
            "stage": stage,
            "message": message,
            "meta": meta or {},
        }
    ).execute()


def _write_telemetry_log(
    db: Any,
    run_id: str,
    *,
    stage: str,
    agent_id: AgentId,
    state: AgentState,
    market: TelemetryMarket,
    formula: str,
    summary: str,
    ticker: str | None = None,
    metrics: dict[str, Any] | None = None,
    extra_meta: dict[str, Any] | None = None,
    level: Literal["INFO", "WARN", "ERROR"] | None = None,
) -> None:
    """Write a kairo_bot_logs row carrying both legacy fields and strict 6-agent telemetry."""
    event = build_telemetry_event(
        run_id=run_id,
        agent_id=agent_id,
        state=state,
        market=market,
        formula=formula,
        summary=summary,
        ticker=ticker,
        metrics=metrics,
    )
    resolved_level: Literal["INFO", "WARN", "ERROR"] = level or (
        "ERROR" if state == "ERROR" else ("WARN" if state == "REJECT" else "INFO")
    )
    payload: dict[str, Any] = dict(extra_meta or {})
    payload.update(
        {
            "agent_id": event.agent_id,
            "state": event.state,
            "ticker": event.ticker,
            "market": event.market,
            "formula": event.formula,
            "metrics": event.metrics,
            "telemetry": event.model_dump(),
        }
    )
    _write_log(db, run_id, resolved_level, stage, summary, payload)


def _snapshot_indicator_metrics(candles: list[dict[str, Any]]) -> dict[str, Any]:
    if not candles:
        return {}
    closes = [float(c["close"]) for c in candles]
    close_val = closes[-1]
    ema20_s = compute_ema(closes, 20)
    ema50_s = compute_ema(closes, 50)
    rsi14 = compute_rsi(closes, 14)
    atr14 = compute_atr(candles, 14)
    return {
        "close": round(close_val, 4),
        "ema20": round(ema20_s[-1], 4) if ema20_s else None,
        "ema50": round(ema50_s[-1], 4) if ema50_s else None,
        "rsi14": round(rsi14, 2) if rsi14 is not None else None,
        "atr14": round(atr14, 4) if atr14 is not None else None,
    }


def _finalize_run(
    db: Any,
    run_id: str,
    status: Literal["completed", "failed"],
    summary: dict[str, Any],
) -> None:
    if db is None:
        return
    db.table("kairo_bot_runs").update(
        {
            "status": status,
            "summary": summary,
            "finished_at": datetime.now(timezone.utc).isoformat(),
        }
    ).eq("id", run_id).execute()


@router.post("/scan", dependencies=[Depends(verify_cron_secret)])
def run_market_scan(body: ScanRequest) -> dict[str, object]:
    """Run deterministic rule scan (live market data + macro regime gate, or demo fixtures)."""
    settings = get_settings()
    if body.market == "CRYPTO" and not settings.enable_crypto_market:
        raise HTTPException(
            status_code=410,
            detail="Crypto market is decommissioned in v0.9.0; Kairo is US-equities only.",
        )
    db = get_supabase_admin()
    run_id = str(uuid4())
    started_at = datetime.now(timezone.utc).isoformat()
    catalyst_agent = (
        CatalystAgent(api_key="", settings=settings)
        if body.demo_mode
        else CatalystAgent(settings=settings)
    )

    if db is not None:
        run_resp = (
            db.table("kairo_bot_runs")
            .insert(
                {
                    "market": body.market,
                    "status": "running",
                    "summary": {
                        "demo_mode": body.demo_mode,
                        "bypass_regime": body.bypass_regime,
                    },
                    "started_at": started_at,
                }
            )
            .execute()
        )
        if run_resp.data:
            run_id = str(run_resp.data[0]["id"])

    created_picks: list[dict[str, Any]] = []
    rejected_count = 0
    fetch_errors = 0
    regime_info: dict[str, Any] | None = None
    committee_service = InvestmentCommitteeService(settings=settings)
    committee_counters: dict[str, int] = {
        "evaluated": 0,
        "approved": 0,
        "reduced": 0,
        "rejected": 0,
        "degraded": 0,
    }
    reflective_service = ReflectiveMemoryService(db=db, settings=settings)
    cro_counters: dict[str, int] = {
        "checked": 0,
        "approved": 0,
        "scaled": 0,
        "rejected_heat": 0,
        "rejected_correlation": 0,
    }
    recent_lessons_seen: list[str] = []
    open_position_risks: list[OpenPositionRisk] = []
    return_series_map: dict[str, list[float]] = {}
    scan_llm_counter: dict[str, int] = {"used": 0}
    emitted_agents: set[str] = set()

    try:
        # Step 0: Hard Kill Switch Gate (before any candle fetch, rules, LLM, or LINE)
        risk_state = fetch_risk_state(db)
        if risk_state.get("kill_switch_active"):
            ks_reason = str(
                risk_state.get("kill_switch_reason")
                or "Portfolio kill switch is active."
            )
            summary = {
                "market": body.market,
                "demo_mode": body.demo_mode,
                "scanned": 0,
                "picks_created": 0,
                "risk_rejected": 0,
                "fetch_errors": 0,
                "regime_blocked": False,
                "kill_switch_blocked": True,
                "kill_switch_reason": ks_reason,
                "note": "Skipped: Kill Switch active",
                "regime": None,
            }
            _write_telemetry_log(
                db,
                run_id,
                stage="kill_switch",
                agent_id="gatekeeper",
                state="REJECT",
                market="MACRO",
                formula="kill_switch_active == False",
                summary=f"Scan aborted: Kill Switch active ({ks_reason}).",
                metrics={"kill_switch_active": True},
                extra_meta=summary,
                level="WARN",
            )
            _finalize_run(db, run_id, "completed", summary)
            return {
                "status": "ok",
                "run_id": run_id,
                "supabase_persisted": db is not None,
                **summary,
                "picks": [],
            }

        if db is not None and not body.demo_mode:
            open_position_risks = _hydrate_open_paper_position_risks(
                db,
                float(risk_state.get("starting_equity") or 10000.0),
            )

        mode_label = "DEMO" if body.demo_mode else "LIVE"
        _write_telemetry_log(
            db,
            run_id,
            stage="scan_start",
            agent_id="scout",
            state="ACTIVE",
            market=body.market,
            formula="watchlist_size >= 1",
            summary=f"Starting {body.market} {mode_label} rule scan (bypass_regime={body.bypass_regime}).",
            metrics={
                "demo_mode": body.demo_mode,
                "bypass_regime": body.bypass_regime,
            },
            extra_meta={
                "market": body.market,
                "demo_mode": body.demo_mode,
                "bypass_regime": body.bypass_regime,
            },
            level="INFO",
        )

        universe: dict[str, list[dict[str, Any]]] = {}
        benchmark_candles: list[dict[str, Any]] | None = None
        settlement_summary: SettlementSummary | None = None
        screener_meta: dict[str, Any] | None = None

        if body.demo_mode:
            universe = _get_demo_universe(body.market)
            screener_meta = {
                "universe_scanned_count": len(universe),
                "shortlist_count": len(universe),
                "screener_mode": "demo_static",
                "duration_ms": 0.0,
                "cache_hit": False,
            }
            _write_telemetry_log(
                db,
                run_id,
                stage="fetch_candles",
                agent_id="scout",
                state="PASS",
                market=body.market,
                formula="loaded_symbols >= 1 AND min_bars >= 55",
                summary=f"Loaded {len(universe)} synthetic demo symbols for {body.market}.",
                metrics={"loaded_symbols": len(universe), "fetch_errors": 0},
                extra_meta={"symbols": list(universe.keys())},
                level="INFO",
            )
        else:
            # Step 1: Macro Regime Gate (SPY 1d / BTCUSDT 1d)
            benchmark_candles = fetch_benchmark_candles(body.market)
            regime_info = evaluate_macro_regime(body.market, benchmark_candles)
            allow_longs = bool(regime_info["allow_longs"])
            regime_blocked = (not allow_longs) and (not body.bypass_regime)
            benchmark = str(
                regime_info.get("benchmark")
                or ("SPY" if body.market == "US" else "BTCUSDT")
            )
            ema30 = regime_info.get("ema30")
            ema90 = regime_info.get("ema90")
            close_val = regime_info.get("close")
            if allow_longs:
                gate_summary = (
                    f"Gatekeeper PASS ({benchmark} BULL): "
                    f"EMA30={ema30} > EMA90={ema90}; longs enabled."
                )
            elif regime_blocked:
                gate_summary = (
                    f"Gatekeeper REJECT ({benchmark} BEAR): "
                    f"EMA30={ema30} <= EMA90={ema90}; longs blocked."
                )
            else:
                gate_summary = (
                    f"Gatekeeper REJECT ({benchmark} BEAR): "
                    f"EMA30={ema30} <= EMA90={ema90}; bypassed by override."
                )
            _write_telemetry_log(
                db,
                run_id,
                stage="regime_gate",
                agent_id="gatekeeper",
                state="PASS" if allow_longs else "REJECT",
                market="MACRO",
                ticker=benchmark,
                formula="EMA30 > EMA90",
                summary=gate_summary,
                metrics={
                    "close": close_val,
                    "ema30": ema30,
                    "ema90": ema90,
                    "regime": str(regime_info.get("regime") or "BEAR"),
                    "allow_longs": allow_longs,
                    "regime_blocked": regime_blocked,
                },
                extra_meta=regime_info,
                level="INFO" if allow_longs else "WARN",
            )

            if regime_blocked:
                emitted_agents.add("gatekeeper")
                radar_count = 0
                bear_screener_meta: dict[str, Any] | None = None
                bear_universe: dict[str, list[dict[str, Any]]] = {}
                bear_short_picks: list[dict[str, Any]] = []
                bear_fetch_errors = 0
                bear_near_misses: list[dict[str, Any]] = []
                bear_drop_offs: dict[str, int] = {}
                shadow_summary: dict[str, Any] = {
                    "core_opened": 0,
                    "lab_opened": 0,
                    "settlement": None,
                    "zombie_symbols_added": 0,
                }
                stage_counts: dict[str, int] = {
                    "scout_loaded": 0,
                    "gatekeeper_long_allowed": 0,
                    "gatekeeper_short_allowed": 0,
                    "strategist_evaluated": 0,
                    "strategist_qualified": 0,
                    "funding_passed": 0,
                    "gap_actionable": 0,
                    "ml_scored": 0,
                    "catalyst_passed": 0,
                    "committee_approved": 0,
                    "cro_approved": 0,
                    "shadow_core_opened": 0,
                    "shadow_lab_opened": 0,
                }
                if db is not None:
                    bear_watchlist, bear_screener_meta = _resolve_scan_watchlist(
                        body.market, body.symbols, settings, regime="BEAR"
                    )
                    zombie_symbols = (
                        get_open_shadow_symbols(db, market=body.market)
                        if settings.enable_shadow_ledger
                        else []
                    )
                    watchlist_set = {s.upper().strip() for s in bear_watchlist}
                    extra_zombies = [s for s in zombie_symbols if s not in watchlist_set]
                    shadow_summary["zombie_symbols_added"] = len(extra_zombies)
                    bear_fetch_list = list(dict.fromkeys(bear_watchlist + extra_zombies))

                    if body.market == "US":
                        single_us = (
                            fetch_us_candles
                            if fetch_us_candles is not _DEFAULT_FETCH_US_CANDLES
                            else None
                        )
                        bear_universe, _bear_errs, _bear_elapsed = fetch_us_candles_batch(
                            bear_fetch_list,
                            single_fetcher=single_us,
                        )
                    else:
                        single_crypto = (
                            fetch_crypto_candles
                            if fetch_crypto_candles is not _DEFAULT_FETCH_CRYPTO_CANDLES
                            else None
                        )
                        bear_universe, _bear_errs, _bear_elapsed = fetch_crypto_candles_batch(
                            bear_fetch_list,
                            single_fetcher=single_crypto,
                        )
                    bear_fetch_errors = len(_bear_errs)
                    return_series_map.update(_build_return_series_map(bear_universe))
                    stage_counts["scout_loaded"] = len(bear_universe)
                    stage_counts["gatekeeper_short_allowed"] = (
                        len(bear_watchlist) if settings.enable_bear_short_playbook else 0
                    )

                    radar_universe = {
                        sym: c for sym, c in bear_universe.items() if sym in watchlist_set
                    }
                    bear_candidates = compute_proximity_candidates(
                        radar_universe,
                        body.market,
                        regime_aligned=False,
                        enable_bear_short_playbook=settings.enable_bear_short_playbook,
                    )
                    persisted_radar = persist_proximity_radar(
                        db,
                        run_id=run_id,
                        market=body.market,
                        candidates=bear_candidates,
                        limit=5,
                    )
                    radar_count = len(persisted_radar)

                    _write_telemetry_log(
                        db,
                        run_id,
                        stage="fetch_candles",
                        agent_id="scout",
                        state="PASS",
                        market=body.market,
                        ticker=next(iter(bear_universe.keys()), benchmark),
                        formula="fetch_candles_batch(bear_watchlist + open_shadow_symbols)",
                        summary=f"Scout loaded {len(bear_universe)} {body.market} assets for BEAR playbook & radar.",
                        metrics={
                            "scanned": len(bear_universe),
                            "regime": "BEAR",
                            "evaluated": len(bear_fetch_list),
                            "passed": len(bear_universe),
                            "rejected": bear_fetch_errors,
                            "zombie_symbols_added": len(extra_zombies),
                        },
                        level="INFO",
                    )
                    emitted_agents.add("scout")

                    # Settle open OPERATOR and SHADOW positions using fresh candles
                    settlement_summary = settle_open_paper_trades(
                        db,
                        market=body.market,
                        candles_by_symbol=bear_universe,
                        run_id=run_id,
                        current_regime="BEAR",
                        scan_llm_counter=scan_llm_counter,
                    )
                    if settings.enable_shadow_ledger:
                        shadow_summary["settlement"] = settle_shadow_positions(
                            db,
                            market=body.market,
                            candles_by_symbol=bear_universe,
                            current_regime="BEAR",
                            run_id=run_id,
                            settings=settings,
                            reflective_service=reflective_service,
                            scan_llm_counter=scan_llm_counter,
                        )

                    bear_funding = (
                        fetch_binance_funding_rates()
                        if body.market == "CRYPTO" and settings.enable_crypto_funding_filter
                        else {}
                    )
                    open_shadow_cache = (
                        get_open_shadow_positions(db) if settings.enable_shadow_ledger else []
                    )
                    qualified_short_syms: set[str] = set()

                    if settings.enable_bear_short_playbook and radar_universe:
                        short_evaluated = len(radar_universe)
                        stage_counts["strategist_evaluated"] = short_evaluated
                        funding_checked = 0
                        funding_blocked = 0
                        gap_checked = 0
                        gap_invalidated = 0
                        cro_checked_bear = 0
                        cro_rejected_bear = 0
                        last_short_sym: str | None = None
                        last_funding_sym: str | None = None
                        last_gap_sym: str | None = None

                        for b_sym, b_candles in radar_universe.items():
                            short_plan = evaluate_ema_pullback_short(b_sym, body.market, b_candles)
                            if short_plan is None:
                                miss = diagnose_symbol_near_miss(
                                    b_sym,
                                    body.market,
                                    b_candles,
                                    allow_longs=False,
                                    enable_bear_short_playbook=True,
                                )
                                if miss is not None:
                                    bear_near_misses.append(miss)
                                    bkt = str(miss.get("drop_off_bucket") or "other")
                                    bear_drop_offs[bkt] = bear_drop_offs.get(bkt, 0) + 1
                                continue

                            stage_counts["strategist_qualified"] += 1
                            last_short_sym = b_sym

                            # 1. Funding Filter (Crypto)
                            funding_rate_val: float | None = None
                            if body.market == "CRYPTO" and settings.enable_crypto_funding_filter:
                                funding_checked += 1
                                last_funding_sym = b_sym
                                f_dec = evaluate_funding_filter(
                                    b_sym,
                                    "SHORT",
                                    bear_funding,
                                    crowded_long_threshold=settings.crypto_funding_crowded_long_threshold,
                                    crowded_short_threshold=settings.crypto_funding_crowded_short_threshold,
                                )
                                funding_rate_val = f_dec.funding_rate
                                if f_dec.action == "BLOCK_CROWDED_SHORT":
                                    funding_blocked += 1
                                    bear_drop_offs["funding_crowded"] = bear_drop_offs.get("funding_crowded", 0) + 1
                                    continue
                            stage_counts["funding_passed"] += 1

                            # 2. Gap Guardrail (symmetric SHORT)
                            gap_checked += 1
                            last_gap_sym = b_sym
                            live_p = fetch_latest_price(b_sym, body.market)
                            if live_p is None and b_candles:
                                live_p = float(b_candles[-1]["close"])
                            raw_atr = (short_plan.get("indicators") or {}).get("atr14")
                            atr_val = float(raw_atr) if raw_atr is not None else None
                            prev_c = float(b_candles[-1]["close"]) if b_candles else None
                            gap_res = evaluate_gap_guardrail(
                                planned_entry=float(short_plan["entry_low"]),
                                stop_loss=float(short_plan["stop_loss"]),
                                target_price=float(short_plan["target_price"]),
                                live_price=live_p,
                                max_chase_pct=settings.gap_max_chase_pct,
                                min_effective_rr=settings.gap_min_effective_rr,
                                market=body.market,
                                atr=atr_val,
                                prev_close=prev_c,
                                side="SHORT",
                            )
                            if gap_res.status == "INVALIDATED_GAP":
                                gap_invalidated += 1
                                bear_drop_offs["gap_invalidated"] = bear_drop_offs.get("gap_invalidated", 0) + 1
                                continue
                            stage_counts["gap_actionable"] += 1
                            qualified_short_syms.add(b_sym)

                            # 3. SHADOW_CORE autonomous open (strictly ACTIONABLE, live_price fill, CRO guarded, 0 LLM calls)
                            if (
                                settings.enable_shadow_ledger
                                and settings.enable_shadow_core_entries
                                and gap_res.status == "ACTIONABLE"
                            ):
                                opened_core = open_shadow_position(
                                    db,
                                    tier="SHADOW_CORE",
                                    sleeve_code="EMA_PULLBACK_SHORT",
                                    plan=short_plan,
                                    run_id=run_id,
                                    entry_context={
                                        "regime": "BEAR",
                                        "regime_aligned": True,
                                        "funding_rate": funding_rate_val,
                                        "gap_status": gap_res.status,
                                        "committee_verdict": "SKIPPED_BEAR_SHORT",
                                        **(short_plan.get("indicators") or {}),
                                    },
                                    settings=settings,
                                    open_positions_cache=open_shadow_cache,
                                    live_price=gap_res.live_price,
                                    return_series_map=return_series_map,
                                )
                                if opened_core is not None:
                                    shadow_summary["core_opened"] += 1
                                    stage_counts["shadow_core_opened"] += 1

                            # 4. CRO Portfolio Guard
                            proposed_short_risk = round(
                                settings.default_risk_pct * 100.0 * settings.bear_short_risk_multiplier,
                                4,
                            )
                            cro_dec = None
                            if settings.enable_cro_guard:
                                cro_checked_bear += 1
                                cro_dec = evaluate_portfolio_guard(
                                    candidate_symbol=b_sym,
                                    candidate_asset_class=body.market,
                                    proposed_risk_pct=proposed_short_risk,
                                    open_positions=open_position_risks,
                                    return_series_map=return_series_map,
                                    max_portfolio_heat_pct=settings.cro_max_portfolio_heat_pct,
                                    min_viable_risk_pct=settings.cro_min_viable_risk_pct,
                                    correlation_threshold=settings.cro_correlation_threshold,
                                    max_correlated_positions=settings.cro_max_correlated_positions,
                                )
                            cro_blocked_bear = cro_dec is not None and cro_dec.action in (
                                "REJECT_HEAT",
                                "REJECT_CORRELATION",
                            )
                            if cro_blocked_bear:
                                cro_rejected_bear += 1
                                bear_drop_offs["cro_rejected"] = bear_drop_offs.get("cro_rejected", 0) + 1
                            else:
                                stage_counts["cro_approved"] += 1

                            eff_short_risk = (
                                (cro_dec.adjusted_risk_pct / 100.0)
                                if (cro_dec is not None and not cro_blocked_bear)
                                else (settings.default_risk_pct * settings.bear_short_risk_multiplier)
                            )
                            short_sizing = calculate_position_size(
                                equity=float(risk_state.get("starting_equity") or 10000.0),
                                entry_price=float(short_plan["entry_low"]),
                                stop_loss=float(short_plan["stop_loss"]),
                                risk_pct=eff_short_risk,
                                max_position_pct=settings.max_position_pct * settings.bear_short_risk_multiplier,
                                asset_class=body.market,
                            )
                            short_row: dict[str, Any] = {
                                "run_id": run_id,
                                "symbol": short_plan["symbol"],
                                "market": short_plan["market"],
                                "strategy": short_plan["strategy"],
                                "strategy_name": short_plan["strategy_name"],
                                "win_prob": short_plan["win_prob"],
                                "entry_low": short_plan["entry_low"],
                                "entry_high": short_plan["entry_high"],
                                "stop_loss": short_plan["stop_loss"],
                                "target_price": short_plan["target_price"],
                                "rr_ratio": short_plan["rr_ratio"],
                                "catalyst_summary": short_plan["catalyst_summary"],
                                "gap_status": gap_res.status,
                                "gap_pct": gap_res.gap_pct,
                                "live_price_at_check": gap_res.live_price,
                                "effective_rr": gap_res.effective_rr,
                                "catalyst_report": {
                                    "side": "SHORT",
                                    "position_sizing": short_sizing,
                                    "bear_short_risk_multiplier": settings.bear_short_risk_multiplier,
                                    "gap": gap_res.model_dump(),
                                    "cro_guard": cro_dec.model_dump() if cro_dec is not None else None,
                                },
                                "status": "cro_rejected" if cro_blocked_bear else "pending",
                            }
                            ins_short = db.table("kairo_trade_picks").insert(short_row).execute()
                            if ins_short.data:
                                short_row = ins_short.data[0]
                            if not cro_blocked_bear:
                                bear_short_picks.append(short_row)
                                if cro_dec is not None:
                                    open_position_risks.append(
                                        OpenPositionRisk(
                                            symbol=b_sym,
                                            asset_class=body.market,
                                            risk_pct=cro_dec.adjusted_risk_pct,
                                        )
                                    )

                        _write_telemetry_log(
                            db,
                            run_id,
                            stage="evaluate_rule",
                            agent_id="strategist",
                            state="ALERT" if bear_short_picks else "PASS",
                            market=body.market,
                            ticker=last_short_sym or next(iter(radar_universe.keys()), None),
                            formula="close < EMA20 < EMA50 AND 35 <= RSI14 <= 58",
                            summary=f"Bear Short Playbook evaluated {short_evaluated} assets: {len(bear_short_picks)} short setup(s) qualified.",
                            metrics={
                                "evaluated": short_evaluated,
                                "passed": stage_counts["strategist_qualified"],
                                "rejected": short_evaluated - stage_counts["strategist_qualified"],
                                "short_picks": len(bear_short_picks),
                                "mode": "BEAR_SHORT",
                            },
                            level="INFO",
                        )
                        emitted_agents.add("strategist")

                        if gap_checked > 0:
                            _write_telemetry_log(
                                db,
                                run_id,
                                stage="gap_guardrail",
                                agent_id="gap_sentinel",
                                state="REJECT" if (gap_invalidated == gap_checked) else "PASS",
                                market=body.market,
                                ticker=last_gap_sym,
                                formula="chase_atr <= max AND effective_rr >= 1.50",
                                summary=f"Gap Sentinel checked {gap_checked} Bear Short(s): {gap_checked - gap_invalidated} actionable, {gap_invalidated} invalidated.",
                                metrics={
                                    "evaluated": gap_checked,
                                    "passed": gap_checked - gap_invalidated,
                                    "rejected": gap_invalidated,
                                },
                                level="WARN" if gap_invalidated > 0 else "INFO",
                            )
                            emitted_agents.add("gap_sentinel")

                        if funding_checked > 0 or cro_checked_bear > 0:
                            _write_telemetry_log(
                                db,
                                run_id,
                                stage="cro_guard",
                                agent_id="risk_coach",
                                state="REJECT" if ((funding_blocked > 0 or cro_rejected_bear > 0) and not bear_short_picks) else "PASS",
                                market=body.market,
                                ticker=last_funding_sym or last_short_sym,
                                formula="funding_rate > threshold AND heat <= 3.50%",
                                summary=(
                                    f"CRO & Funding Guard checked {funding_checked} funding / {cro_checked_bear} heat: "
                                    f"{funding_blocked} funding blocked, {cro_rejected_bear} heat/corr rejected."
                                ),
                                metrics={
                                    "evaluated": max(funding_checked, cro_checked_bear),
                                    "passed": stage_counts["cro_approved"],
                                    "rejected": funding_blocked + cro_rejected_bear,
                                    "funding_checked": funding_checked,
                                    "funding_blocked": funding_blocked,
                                    "cro_rejected": cro_rejected_bear,
                                    "action": "BLOCK_CROWDED_SHORT" if funding_blocked > 0 else "GUARD OK",
                                },
                                level="WARN" if (funding_blocked > 0 or cro_rejected_bear > 0) else "INFO",
                            )
                            emitted_agents.add("risk_coach")

                        if bear_short_picks:
                            _write_telemetry_log(
                                db,
                                run_id,
                                stage="pick_created",
                                agent_id="catalyst",
                                state="ALERT",
                                market=body.market,
                                ticker=str(bear_short_picks[0].get("symbol") or ""),
                                formula="bear_short_risk_multiplier == 0.5",
                                summary=f"Created {len(bear_short_picks)} Bear Short pick(s) for operator review.",
                                metrics={
                                    "evaluated": len(bear_short_picks),
                                    "passed": len(bear_short_picks),
                                    "rejected": 0,
                                    "bear_short_picks": len(bear_short_picks),
                                },
                                level="INFO",
                            )
                            emitted_agents.add("catalyst")

                    # SHADOW_LAB autonomous openings (0 LLM calls, capped at shadow_lab_max_new_per_scan)
                    if settings.enable_shadow_ledger and settings.enable_shadow_lab and radar_universe:
                        lab_candidates = collect_shadow_lab_candidates(
                            radar_universe,
                            market=body.market,
                            regime="BEAR",
                            radar_candidates=bear_candidates,
                            funding_rates=bear_funding,
                            exclude_symbols=qualified_short_syms,
                            watchlist_symbols=watchlist_set,
                            crowded_long_threshold=settings.crypto_funding_crowded_long_threshold,
                            crowded_short_threshold=settings.crypto_funding_crowded_short_threshold,
                        )
                        for lab_plan in lab_candidates:
                            if shadow_summary["lab_opened"] >= int(settings.shadow_lab_max_new_per_scan):
                                break
                            opened_lab = open_shadow_position(
                                db,
                                tier="SHADOW_LAB",
                                sleeve_code=str(lab_plan["sleeve_code"]),
                                plan=lab_plan,
                                run_id=run_id,
                                entry_context={
                                    "regime": "BEAR",
                                    "regime_aligned": bool(lab_plan.get("regime_aligned", True)),
                                    "funding_rate": bear_funding.get(lab_plan["symbol"]),
                                    "failed_soft_gate": lab_plan.get("failed_soft_gate"),
                                    **(lab_plan.get("indicators") or {}),
                                },
                                settings=settings,
                                open_positions_cache=open_shadow_cache,
                                return_series_map=return_series_map,
                            )
                            if opened_lab is not None:
                                shadow_summary["lab_opened"] += 1
                                stage_counts["shadow_lab_opened"] += 1

                    if settlement_summary.checked_open_trades > 0:
                        _write_telemetry_log(
                            db,
                            run_id,
                            stage="auto_settlement",
                            agent_id="catalyst",
                            state="ALERT" if settlement_summary.settled_count > 0 else "PASS",
                            market=body.market,
                            formula="low <= stop_loss (SL_HIT first) OR high >= target_price (TP_HIT)",
                            summary=(
                                f"Auto-settlement checked {settlement_summary.checked_open_trades} open trade(s): "
                                f"{settlement_summary.settled_count} settled "
                                f"(TP={settlement_summary.tp_hits}, SL={settlement_summary.sl_hits})."
                            ),
                            metrics={
                                "checked_open_trades": settlement_summary.checked_open_trades,
                                "settled_count": settlement_summary.settled_count,
                                "tp_hits": settlement_summary.tp_hits,
                                "sl_hits": settlement_summary.sl_hits,
                            },
                            extra_meta=settlement_summary.model_dump(),
                            level="INFO",
                        )
                        emitted_agents.add("catalyst")

                    _emit_missing_agent_stage_summaries(
                        db,
                        run_id,
                        market=body.market,
                        emitted_agents=emitted_agents,
                        upstream_blocker="strategist" if settings.enable_bear_short_playbook else "gatekeeper",
                        benchmark=benchmark,
                    )

                bear_funnel = build_scan_funnel(
                    regime="BEAR",
                    benchmark=benchmark,
                    universe_screened=int((bear_screener_meta or {}).get("universe_scanned_count") or len(bear_universe)),
                    shortlist_size=int((bear_screener_meta or {}).get("shortlist_count") or len(bear_universe)),
                    candles_loaded=len(bear_universe),
                    fetch_errors=bear_fetch_errors,
                    universe=bear_universe,
                    stage_counts=stage_counts,
                    drop_off_reasons=bear_drop_offs,
                    near_misses=bear_near_misses,
                )
                summary = {
                    "market": body.market,
                    "demo_mode": False,
                    "scanned": len(bear_universe),
                    "picks_created": len(bear_short_picks),
                    "risk_rejected": 0,
                    "fetch_errors": bear_fetch_errors,
                    "regime_blocked": True,
                    "proximity_radar_count": radar_count,
                    "bear_short_picks": len(bear_short_picks),
                    "universe_screener": bear_screener_meta,
                    "regime": regime_info,
                    "funnel": bear_funnel,
                    "shadow": shadow_summary,
                    "us_desk": (
                        {
                            **persist_us_desk_scan(
                                db,
                                run_id=run_id,
                                scan_result=(
                                    evaluate_us_desk_universe(
                                        {},
                                        benchmark_candles or [],
                                        slot_usd=settings.us_desk_default_slot_usd,
                                        risk_cap_pct=settings.us_desk_risk_cap_pct,
                                        min_share_price=resolve_us_desk_universe_config(settings)[2],
                                        min_adv50_usd=resolve_us_desk_universe_config(settings)[3],
                                        min_atr_pct=resolve_us_desk_universe_config(settings)[4],
                                        earnings_shield_enabled=settings.enable_us_desk_earnings_shield,
                                        earnings_shield_window_td=settings.us_desk_earnings_shield_trading_days,
                                        earnings_shield_source="standby_cash",
                                        configured_universe_count=len(resolve_us_desk_universe_config(settings)[1]),
                                    )
                                    if (body.symbols or not settings.enable_cash_radar_preview)
                                    else scan_us_desk_chunked(
                                        symbols=resolve_us_desk_universe_config(settings)[1],
                                        spy_candles=benchmark_candles or [],
                                        settings=settings,
                                        preloaded_universe=bear_universe,
                                    )
                                ),
                            ),
                            "exit_check": check_us_desk_exits(
                                db,
                                settings=settings,
                                live_prices={
                                    sym: float(bars[-1]["close"])
                                    for sym, bars in bear_universe.items()
                                    if bars
                                },
                            ),
                        }
                        if (body.market == "US" and settings.enable_us_conviction_desk)
                        else None
                    ),
                    "haa_sleeve": (
                        _run_haa_orthogonal_sleeve(db, settings)
                        if (
                            body.market == "US"
                            and not body.symbols
                            and settings.enable_haa_orthogonal_sleeve
                        )
                        else None
                    ),
                    "settlement": (
                        settlement_summary.model_dump()
                        if settlement_summary is not None
                        else None
                    ),
                }
                _write_log(
                    db,
                    run_id,
                    "INFO",
                    "run_summary",
                    (
                        f"Completed {body.market} BEAR scan: {len(bear_universe)} scanned, "
                        f"{len(bear_short_picks)} short pick(s), "
                        f"{shadow_summary['core_opened']} core / {shadow_summary['lab_opened']} lab shadow opened."
                    ),
                    summary,
                )
                _finalize_run(db, run_id, "completed", summary)
                return {
                    "status": "ok",
                    "run_id": run_id,
                    "supabase_persisted": db is not None,
                    **summary,
                    "picks": bear_short_picks,
                }

            # Step 2: Resolve watchlist via dynamic universe screener (or explicit symbols) and fetch candles
            emitted_agents.add("gatekeeper")
            watchlist, screener_meta = _resolve_scan_watchlist(
                body.market, body.symbols, settings, regime="BULL" if allow_longs else "BEAR"
            )
            zombie_symbols = (
                get_open_shadow_symbols(db, market=body.market)
                if (db is not None and settings.enable_shadow_ledger)
                else []
            )
            watchlist_set = {s.upper().strip() for s in watchlist}
            extra_zombies = [s for s in zombie_symbols if s not in watchlist_set]
            fetch_symbols = list(dict.fromkeys(watchlist + extra_zombies))
            _write_log(
                db,
                run_id,
                "INFO",
                "fetch_candles",
                (
                    f"Fetching live {body.market} candles for {len(fetch_symbols)} symbols "
                    f"(screener={screener_meta['screener_mode']}, scanned={screener_meta['universe_scanned_count']}, zombies={len(extra_zombies)})."
                ),
                {"symbols": fetch_symbols, "universe_screener": screener_meta, "zombie_symbols_added": len(extra_zombies)},
            )

            if body.market == "US":
                single_us = (
                    fetch_us_candles
                    if fetch_us_candles is not _DEFAULT_FETCH_US_CANDLES
                    else None
                )
                universe, sym_errors, fetch_elapsed_sec = fetch_us_candles_batch(
                    fetch_symbols,
                    single_fetcher=single_us,
                )
            else:
                single_crypto = (
                    fetch_crypto_candles
                    if fetch_crypto_candles is not _DEFAULT_FETCH_CRYPTO_CANDLES
                    else None
                )
                universe, sym_errors, fetch_elapsed_sec = fetch_crypto_candles_batch(
                    fetch_symbols,
                    single_fetcher=single_crypto,
                )

            fetch_errors = len(sym_errors)
            for symbol, err_msg in sym_errors.items():
                _write_telemetry_log(
                    db,
                    run_id,
                    stage="fetch_candles",
                    agent_id="scout",
                    state="ERROR",
                    market=body.market,
                    ticker=symbol,
                    formula="bars_loaded >= 55",
                    summary=f"{symbol}: fetch failed ({err_msg}); skipping.",
                    metrics={"bars_loaded": 0},
                    extra_meta={"symbol": symbol, "error": err_msg},
                    level="WARN",
                )

            _write_telemetry_log(
                db,
                run_id,
                stage="fetch_candles",
                agent_id="scout",
                state="PASS" if universe else "ERROR",
                market=body.market,
                formula="loaded_symbols >= 1 AND fetch_errors < watchlist_size",
                summary=(
                    f"Scout loaded {len(universe)}/{len(watchlist)} {body.market} symbols "
                    f"in {fetch_elapsed_sec:.2f}s ({fetch_errors} fetch error(s))."
                ),
                metrics={
                    "watchlist_size": len(watchlist),
                    "loaded_symbols": len(universe),
                    "fetch_errors": fetch_errors,
                    "fetch_elapsed_sec": fetch_elapsed_sec,
                    "universe_scanned_count": screener_meta["universe_scanned_count"],
                    "shortlist_count": screener_meta["shortlist_count"],
                    "screener_duration_ms": screener_meta["duration_ms"],
                },
                extra_meta={"symbols": list(universe.keys()), "universe_screener": screener_meta},
                level="INFO" if universe else "ERROR",
            )

            if db is not None:
                emitted_agents.add("scout")
                current_regime_str = str((regime_info or {}).get("regime") or "BULL")
                settlement_summary = settle_open_paper_trades(
                    db,
                    market=body.market,
                    candles_by_symbol=universe,
                    run_id=run_id,
                    current_regime=current_regime_str,
                    scan_llm_counter=scan_llm_counter,
                )
                if settlement_summary.checked_open_trades > 0:
                    _write_telemetry_log(
                        db,
                        run_id,
                        stage="auto_settlement",
                        agent_id="catalyst",
                        state="ALERT" if settlement_summary.settled_count > 0 else "PASS",
                        market=body.market,
                        formula="low <= stop_loss (SL_HIT first) OR high >= target_price (TP_HIT)",
                        summary=(
                            f"Auto-settlement checked {settlement_summary.checked_open_trades} open trade(s): "
                            f"{settlement_summary.settled_count} settled "
                            f"(TP={settlement_summary.tp_hits}, SL={settlement_summary.sl_hits})."
                        ),
                        metrics={
                            "checked_open_trades": settlement_summary.checked_open_trades,
                            "settled_count": settlement_summary.settled_count,
                            "tp_hits": settlement_summary.tp_hits,
                            "sl_hits": settlement_summary.sl_hits,
                        },
                        extra_meta=settlement_summary.model_dump(),
                        level="INFO",
                    )

        # Step 3: Evaluate EMA20/50 pullback + Risk Gatekeeper
        # Lazily fit one pooled multi-ticker LightGBM model for the scan universe
        pooled_meta_model: MetaLabelingModel | None = None
        pooled_meta_fitted = False
        model_source: Literal["cache", "retrained", "none"] = "none"
        macro_bull_flag: bool | None = (
            bool(regime_info["allow_longs"]) if regime_info is not None else None
        )

        funding_rates: dict[str, float] = (
            fetch_binance_funding_rates()
            if (
                body.market == "CRYPTO"
                and not body.demo_mode
                and settings.enable_crypto_funding_filter
            )
            else {}
        )

        bull_shadow_summary: dict[str, Any] = {
            "core_opened": 0,
            "lab_opened": 0,
            "settlement": None,
            "zombie_symbols_added": len(locals().get("extra_zombies", [])),
        }
        bull_stage_counts: dict[str, int] = {
            "scout_loaded": len(universe),
            "gatekeeper_long_allowed": len(universe),
            "gatekeeper_short_allowed": 0,
            "strategist_evaluated": 0,
            "strategist_qualified": 0,
            "funding_passed": 0,
            "gap_actionable": 0,
            "ml_scored": 0,
            "catalyst_passed": 0,
            "committee_approved": 0,
            "cro_approved": 0,
            "shadow_core_opened": 0,
            "shadow_lab_opened": 0,
        }
        bull_drop_offs: dict[str, int] = {}
        bull_near_misses: list[dict[str, Any]] = []
        qualified_bull_syms: set[str] = set()
        active_watchlist_set: set[str] | None = locals().get("watchlist_set")
        return_series_map.update(_build_return_series_map(universe))
        if db is not None and not body.demo_mode and settings.enable_shadow_ledger:
            bull_shadow_summary["settlement"] = settle_shadow_positions(
                db,
                market=body.market,
                candles_by_symbol=universe,
                current_regime=str((regime_info or {}).get("regime") or "BULL"),
                run_id=run_id,
                settings=settings,
                reflective_service=reflective_service,
                scan_llm_counter=scan_llm_counter,
            )
        open_shadow_cache = (
            get_open_shadow_positions(db)
            if (db is not None and not body.demo_mode and settings.enable_shadow_ledger)
            else []
        )

        for symbol, candles in universe.items():
            if active_watchlist_set is not None and symbol not in active_watchlist_set:
                continue
            bull_stage_counts["strategist_evaluated"] += 1
            emitted_agents.add("strategist")
            plan, rejected_plans = evaluate_strategist_candidates(
                symbol, body.market, candles, min_rr=2.0
            )
            for rej_plan, rej_reason in rejected_plans:
                rejected_count += 1
                _write_telemetry_log(
                    db,
                    run_id,
                    stage="risk_gate",
                    agent_id="strategist",
                    state="REJECT",
                    market=body.market,
                    ticker=symbol,
                    formula="rr_ratio >= 2.0 AND stop_loss < entry_low <= entry_high < target_price",
                    summary=f"{symbol}: {rej_plan.get('strategy', 'RULE')} rejected by risk gate ({rej_reason}).",
                    metrics={
                        "strategy": rej_plan.get("strategy"),
                        "rr_ratio": rej_plan.get("rr_ratio"),
                        "entry_high": rej_plan.get("entry_high"),
                        "stop_loss": rej_plan.get("stop_loss"),
                        "target_price": rej_plan.get("target_price"),
                    },
                    extra_meta={"symbol": symbol, "reason": rej_reason},
                    level="WARN",
                )
            if plan is None:
                if not rejected_plans:
                    miss = diagnose_symbol_near_miss(
                        symbol,
                        body.market,
                        candles,
                        allow_longs=True,
                        enable_bear_short_playbook=settings.enable_bear_short_playbook,
                    )
                    if miss is not None:
                        bull_near_misses.append(miss)
                        bkt = str(miss.get("drop_off_bucket") or "other")
                        bull_drop_offs[bkt] = bull_drop_offs.get(bkt, 0) + 1
                    _write_telemetry_log(
                        db,
                        run_id,
                        stage="evaluate_rule",
                        agent_id="strategist",
                        state="REJECT",
                        market=body.market,
                        ticker=symbol,
                        formula="EMA_PULLBACK OR VOLATILITY_SQUEEZE",
                        summary=f"{symbol}: no EMA20/50 pullback or Volatility Squeeze setup.",
                        metrics=_snapshot_indicator_metrics(candles),
                        extra_meta={"symbol": symbol},
                        level="INFO",
                    )
                continue

            if (
                body.market == "CRYPTO"
                and not body.demo_mode
                and settings.enable_crypto_funding_filter
            ):
                f_dec = evaluate_funding_filter(
                    symbol,
                    "LONG",
                    funding_rates,
                    crowded_long_threshold=settings.crypto_funding_crowded_long_threshold,
                    crowded_short_threshold=settings.crypto_funding_crowded_short_threshold,
                )
                if f_dec.action == "BLOCK_CROWDED_LONG":
                    rejected_count += 1
                    bull_drop_offs["funding_crowded"] = bull_drop_offs.get("funding_crowded", 0) + 1
                    _write_telemetry_log(
                        db,
                        run_id,
                        stage="evaluate_rule",
                        agent_id="strategist",
                        state="REJECT",
                        market=body.market,
                        ticker=symbol,
                        formula=f"funding_rate < {settings.crypto_funding_crowded_long_threshold:.4f}",
                        summary=f"{symbol}: {f_dec.reason}",
                        metrics={"funding_rate": f_dec.funding_rate},
                        level="WARN",
                    )
                    continue

            bull_stage_counts["strategist_qualified"] += 1
            bull_stage_counts["funding_passed"] += 1
            qualified_bull_syms.add(symbol)
            strategy_code = str(plan.get("strategy") or "EMA_PULLBACK")
            _write_telemetry_log(
                db,
                run_id,
                stage="evaluate_rule",
                agent_id="strategist",
                state="PASS",
                market=body.market,
                ticker=symbol,
                formula=(
                    "close > EMA20 > EMA50 AND 42.0 <= RSI14 <= 65.0 AND rr_ratio >= 2.0"
                    if strategy_code == "EMA_PULLBACK"
                    else "squeeze(BBW/KC) AND close > Donchian20 AND vol >= 1.2x AND rr_ratio >= 2.0"
                ),
                summary=(
                    f"{symbol}: {strategy_code} setup passed risk gate "
                    f"(R:R 1:{plan['rr_ratio']}, entry_high={plan['entry_high']})."
                ),
                metrics={
                    **(plan.get("indicators") or {}),
                    "entry_high": plan.get("entry_high"),
                    "stop_loss": plan.get("stop_loss"),
                    "target_price": plan.get("target_price"),
                    "rr_ratio": plan.get("rr_ratio"),
                },
                extra_meta={"symbol": symbol},
                level="INFO",
            )

            # Step 4: Phase 3 Enrichment (ONLY for candidates passing Regime + Rule + Risk Gate)
            headlines = (
                []
                if body.demo_mode
                else fetch_news_headlines(symbol, body.market, max_items=5)
            )
            catalyst_report = catalyst_agent.analyze(plan, headlines=headlines)
            _write_telemetry_log(
                db,
                run_id,
                stage="catalyst_agent",
                agent_id="catalyst",
                state="PASS" if catalyst_report.status == "ok" else "ERROR",
                market=body.market,
                ticker=symbol,
                formula="conviction_score >= 3 AND status == ok",
                summary=(
                    f"{symbol}: catalyst {catalyst_report.status} "
                    f"(conviction {catalyst_report.conviction_score}/5, "
                    f"flags={catalyst_report.risk_flags})."
                ),
                metrics={
                    "conviction_score": catalyst_report.conviction_score,
                    "headlines_count": len(headlines),
                    "risk_flags_count": len(catalyst_report.risk_flags),
                },
                extra_meta={
                    "symbol": symbol,
                    "status": catalyst_report.status,
                    "conviction_score": catalyst_report.conviction_score,
                    "risk_flags": catalyst_report.risk_flags,
                    "model_used": catalyst_report.model_used,
                },
                level="INFO" if catalyst_report.status == "ok" else "WARN",
            )

            live_price = (
                float(candles[-1]["close"])
                if body.demo_mode and candles
                else fetch_latest_price(symbol, body.market)
            )
            raw_atr = (plan.get("indicators") or {}).get("atr14")
            atr14 = float(raw_atr) if raw_atr is not None else None
            prev_close = float(candles[-1]["close"]) if candles else None
            gap_result = evaluate_gap_guardrail(
                planned_entry=float(plan["entry_high"]),
                stop_loss=float(plan["stop_loss"]),
                target_price=float(plan["target_price"]),
                live_price=live_price,
                max_chase_pct=settings.gap_max_chase_pct,
                min_effective_rr=settings.gap_min_effective_rr,
                market=body.market,
                atr=atr14,
                prev_close=prev_close,
            )
            gap_pct_str = (
                f"{gap_result.gap_pct * 100:+.2f}%"
                if gap_result.gap_pct is not None
                else "n/a"
            )
            eff_rr_str = (
                f"1:{gap_result.effective_rr:.2f}"
                if gap_result.effective_rr is not None
                else "n/a"
            )
            gap_state: AgentState = (
                "PASS"
                if gap_result.status == "ACTIONABLE"
                else ("ERROR" if gap_result.status == "UNKNOWN_PRICE" else "REJECT")
            )
            _write_telemetry_log(
                db,
                run_id,
                stage="gap_guardrail",
                agent_id="gap_sentinel",
                state=gap_state,
                market=body.market,
                ticker=symbol,
                formula=gap_result.threshold_formula or "gap_pct <= 2.00% AND effective_rr >= 1.50",
                summary=(
                    f"{symbol}: gap guardrail {gap_result.status} "
                    f"(live={gap_result.live_price}, gap={gap_pct_str}, "
                    f"eff_rr={eff_rr_str})."
                ),
                metrics={
                    "live_price": gap_result.live_price,
                    "planned_entry": gap_result.planned_entry,
                    "gap_pct": gap_result.gap_pct,
                    "gap_atr": gap_result.gap_atr,
                    "overnight_gap_atr": gap_result.overnight_gap_atr,
                    "effective_rr": gap_result.effective_rr,
                },
                extra_meta={
                    "symbol": symbol,
                    **gap_result.model_dump(),
                },
                level="INFO" if gap_result.status == "ACTIONABLE" else "WARN",
            )

            if not pooled_meta_fitted:
                if not body.demo_mode:
                    cached_model, _cache_reason, _meta = load_cached_meta_model(
                        db,
                        body.market,
                        ttl_hours=settings.kairo_model_cache_ttl_hours,
                        force_retrain=body.force_retrain,
                        bucket=settings.kairo_model_cache_bucket,
                    )
                    if cached_model is not None and cached_model.is_fitted:
                        pooled_meta_model = cached_model
                        model_source = "cache"
                if pooled_meta_model is None:
                    bench_map = (
                        {body.market: benchmark_candles}
                        if benchmark_candles is not None
                        else None
                    )
                    pooled_meta_model = fit_pooled_meta_model(
                        universe,
                        market=body.market,
                        benchmark_candles_by_market=bench_map,
                    )
                    model_source = "retrained"
                    if not body.demo_mode and pooled_meta_model.is_fitted:
                        save_cached_meta_model(
                            db,
                            body.market,
                            pooled_meta_model,
                            watchlist_size=len(universe),
                            bucket=settings.kairo_model_cache_bucket,
                        )
                pooled_meta_fitted = True

            meta_pred = score_candidate_with_meta_model(
                candles=candles,
                plan=plan,
                symbol=symbol,
                market=body.market,
                pooled_model=pooled_meta_model,
                macro_regime_bull=macro_bull_flag,
            )
            if meta_pred.status == "ok" and meta_pred.meta_prob is not None:
                ml_state: AgentState = (
                    "PASS" if meta_pred.meta_prob >= meta_pred.threshold else "REJECT"
                )
            elif meta_pred.status == "fallback_error":
                ml_state = "ERROR"
            else:
                ml_state = "IDLE"

            contribs_payload = [
                c.model_dump() for c in meta_pred.feature_contributions
            ]
            pos_drivers = [
                c for c in meta_pred.feature_contributions if c.contribution > 0.0
            ]
            neg_drivers = [
                c for c in meta_pred.feature_contributions if c.contribution < 0.0
            ]
            top_positive_driver = (
                max(pos_drivers, key=lambda c: c.contribution).model_dump()
                if pos_drivers
                else None
            )
            top_negative_driver = (
                min(neg_drivers, key=lambda c: c.contribution).model_dump()
                if neg_drivers
                else None
            )

            _write_telemetry_log(
                db,
                run_id,
                stage="meta_labeling",
                agent_id="ml_oracle",
                state=ml_state,
                market=body.market,
                ticker=symbol,
                formula=(
                    f"pooled_lgbm_prob({body.market}) >= {meta_pred.threshold:.2f} "
                    f"(min_samples >= 20)"
                ),
                summary=(
                    f"{symbol}: meta-label {meta_pred.status} "
                    f"(tier={meta_pred.meta_tier}, prob={meta_pred.meta_prob}, "
                    f"pooled={meta_pred.pooled_samples} across {meta_pred.pooled_tickers} {body.market} tickers)."
                ),
                metrics={
                    "meta_prob": meta_pred.meta_prob,
                    "threshold": meta_pred.threshold,
                    "model_source": model_source,
                    "pooled_samples": meta_pred.pooled_samples,
                    "pooled_tickers": meta_pred.pooled_tickers,
                    "shap_base_value": meta_pred.shap_base_value,
                    "top_positive_driver": top_positive_driver,
                    "top_negative_driver": top_negative_driver,
                    "feature_contributions": contribs_payload,
                },
                extra_meta={"symbol": symbol, **meta_pred.model_dump()},
                level="INFO",
            )

            # Step 5: 06 Catalyst Earnings Blackout & Company News Gate (US equities)
            catalyst_context: dict[str, Any]
            if body.market == "US" and not body.demo_mode:
                finnhub_enabled = is_finnhub_configured()
                upcoming_earnings = (
                    get_upcoming_earnings(symbol, lookahead_days=14)
                    if finnhub_enabled
                    else None
                )
                finnhub_news = (
                    get_company_news(symbol, lookback_days=7, limit=3)
                    if finnhub_enabled
                    else []
                )
                next_earnings_date = (
                    upcoming_earnings.get("date")
                    if isinstance(upcoming_earnings, dict)
                    else None
                )
                blackout = evaluate_earnings_blackout(
                    next_earnings_date=next_earnings_date,
                    blackout_days=5,
                )
                catalyst_context = {
                    "next_earnings_date": blackout.next_earnings_date,
                    "days_until_earnings": blackout.days_until_earnings,
                    "earnings_status": blackout.status,
                    "is_earnings_blackout": blackout.is_blackout,
                    "earnings_hour": (
                        upcoming_earnings.get("hour")
                        if isinstance(upcoming_earnings, dict)
                        else None
                    ),
                    "eps_estimate": (
                        upcoming_earnings.get("eps_estimate")
                        if isinstance(upcoming_earnings, dict)
                        else None
                    ),
                    "news_headlines": finnhub_news[:3],
                    "data_source": "finnhub" if finnhub_enabled else "fallback",
                }
                if blackout.is_blackout:
                    rejected_count += 1
                    _write_telemetry_log(
                        db,
                        run_id,
                        stage="earnings_blackout",
                        agent_id="catalyst",
                        state="REJECT",
                        market=body.market,
                        ticker=symbol,
                        formula=blackout.formula,
                        summary=(
                            f"{symbol}: blocked by 5-day earnings blackout "
                            f"({blackout.summary}) to avoid overnight earnings gap."
                        ),
                        metrics={
                            "days_until_earnings": blackout.days_until_earnings,
                            "next_earnings_date": blackout.next_earnings_date,
                            "news_count": len(finnhub_news),
                            "finnhub_enabled": finnhub_enabled,
                        },
                        extra_meta={
                            "symbol": symbol,
                            **blackout.model_dump(),
                            "catalyst_context": catalyst_context,
                        },
                        level="WARN",
                    )
                    continue

                _write_telemetry_log(
                    db,
                    run_id,
                    stage="earnings_blackout",
                    agent_id="catalyst",
                    state="PASS",
                    market=body.market,
                    ticker=symbol,
                    formula=blackout.formula,
                    summary=(
                        f"{symbol}: {blackout.summary} "
                        f"({len(finnhub_news)} recent headline(s))."
                    ),
                    metrics={
                        "days_until_earnings": blackout.days_until_earnings,
                        "next_earnings_date": blackout.next_earnings_date,
                        "news_count": len(finnhub_news),
                        "finnhub_enabled": finnhub_enabled,
                    },
                    extra_meta={
                        "symbol": symbol,
                        **blackout.model_dump(),
                        "catalyst_context": catalyst_context,
                    },
                    level="INFO",
                )
            else:
                catalyst_context = {
                    "next_earnings_date": None,
                    "days_until_earnings": None,
                    "earnings_status": "NO_SCHEDULED_EARNINGS",
                    "is_earnings_blackout": False,
                    "news_headlines": [],
                    "data_source": "fallback",
                }

            committee_context = {
                "symbol": symbol,
                "market": body.market,
                "strategy": strategy_code,
                "strategy_name": plan["strategy_name"],
                "entry_low": plan["entry_low"],
                "entry_high": plan["entry_high"],
                "stop_loss": plan["stop_loss"],
                "target_price": plan["target_price"],
                "rr_ratio": plan["rr_ratio"],
                "win_prob": plan["win_prob"],
                "meta_prob": meta_pred.meta_prob,
                "meta_tier": meta_pred.meta_tier,
                "gap_status": gap_result.status,
                "effective_rr": gap_result.effective_rr,
                "catalyst_summary": plan["catalyst_summary"],
                "regime": regime_info,
            }
            if body.demo_mode:
                memory_lessons = [
                    "[TP +2.40R | NVDA | GOOD_EXECUTION] Pullbacks to EMA20 with aligned SPY regime delivered clean follow-through."
                ]
                committee_res = committee_service.build_demo_evaluation(
                    symbol, committee_context, memory_lessons=memory_lessons
                )
            elif not settings.enable_investment_committee:
                memory_lessons = []
                committee_res = committee_service.build_degraded_evaluation(
                    symbol, "investment_committee_disabled"
                )
            elif committee_counters["evaluated"] >= settings.committee_max_evals_per_scan:
                memory_lessons = []
                committee_res = committee_service.build_degraded_evaluation(
                    symbol, "max_evals_per_scan_reached"
                )
            else:
                memory_lessons = (
                    reflective_service.fetch_relevant_lessons(
                        symbol,
                        strategy_code,
                        limit=settings.reflective_memory_max_lessons,
                    )
                    if settings.enable_reflective_memory
                    else []
                )
                for lesson in memory_lessons:
                    if lesson not in recent_lessons_seen:
                        recent_lessons_seen.append(lesson)
                committee_counters["evaluated"] += 1
                committee_res = committee_service.evaluate_candidate(
                    committee_context, memory_lessons=memory_lessons
                )

            if committee_res.degraded:
                committee_counters["degraded"] += 1
            elif committee_res.verdict == "APPROVE":
                committee_counters["approved"] += 1
            elif committee_res.verdict == "REDUCE_SIZE":
                committee_counters["reduced"] += 1
            elif committee_res.verdict == "REJECT":
                committee_counters["rejected"] += 1

            committee_state: AgentState = (
                "REJECT"
                if committee_res.verdict == "REJECT"
                else ("ALERT" if committee_res.verdict == "REDUCE_SIZE" else "PASS")
            )
            _write_telemetry_log(
                db,
                run_id,
                stage="investment_committee",
                agent_id="investment_committee",
                state=committee_state,
                market=body.market,
                ticker=symbol,
                formula="verdict in (APPROVE, REDUCE_SIZE)",
                summary=(
                    f"{symbol}: Investment Committee {committee_res.verdict} "
                    f"(size={committee_res.size_multiplier:.2f}x"
                    f"{', degraded=' + str(committee_res.degraded_reason) if committee_res.degraded else ''})."
                ),
                metrics={
                    "verdict": committee_res.verdict,
                    "size_multiplier": committee_res.size_multiplier,
                    "degraded": committee_res.degraded,
                    "confidence": (
                        committee_res.judge_verdict.confidence
                        if committee_res.judge_verdict is not None
                        else None
                    ),
                    "bull_conviction": (
                        committee_res.bull_brief.conviction_score
                        if committee_res.bull_brief is not None
                        else None
                    ),
                    "bear_conviction": (
                        committee_res.bear_brief.conviction_score
                        if committee_res.bear_brief is not None
                        else None
                    ),
                },
                extra_meta={"symbol": symbol, **committee_res.model_dump()},
                level="WARN" if committee_res.verdict == "REJECT" else "INFO",
            )

            size_mult = committee_res.size_multiplier
            proposed_risk_pct = round(settings.default_risk_pct * 100.0 * size_mult, 4)
            cro_decision = None
            if committee_res.verdict != "REJECT" and settings.enable_cro_guard:
                cro_counters["checked"] += 1
                cro_decision = evaluate_portfolio_guard(
                    candidate_symbol=symbol,
                    candidate_asset_class=body.market,
                    proposed_risk_pct=proposed_risk_pct,
                    open_positions=open_position_risks,
                    return_series_map=return_series_map,
                    max_portfolio_heat_pct=settings.cro_max_portfolio_heat_pct,
                    min_viable_risk_pct=settings.cro_min_viable_risk_pct,
                    correlation_threshold=settings.cro_correlation_threshold,
                    max_correlated_positions=settings.cro_max_correlated_positions,
                )
                if cro_decision.action == "APPROVE":
                    cro_counters["approved"] += 1
                elif cro_decision.action == "SCALE_HEAT":
                    cro_counters["scaled"] += 1
                elif cro_decision.action == "REJECT_HEAT":
                    cro_counters["rejected_heat"] += 1
                elif cro_decision.action == "REJECT_CORRELATION":
                    cro_counters["rejected_correlation"] += 1

                cro_state: AgentState = (
                    "REJECT"
                    if cro_decision.action in ("REJECT_HEAT", "REJECT_CORRELATION")
                    else ("ALERT" if cro_decision.action == "SCALE_HEAT" else "PASS")
                )
                _write_telemetry_log(
                    db,
                    run_id,
                    stage="cro_guard",
                    agent_id="risk_coach",
                    state=cro_state,
                    market=body.market,
                    ticker=symbol,
                    formula=(
                        f"projected_heat_pct <= {settings.cro_max_portfolio_heat_pct:.2f} "
                        f"AND correlated_positions < {settings.cro_max_correlated_positions}"
                    ),
                    summary=f"{symbol}: CRO {cro_decision.action} - {cro_decision.reason}",
                    metrics={
                        "action": cro_decision.action,
                        "current_heat_pct": cro_decision.current_heat_pct,
                        "projected_heat_pct": cro_decision.projected_heat_pct,
                        "max_heat_pct": cro_decision.max_heat_pct,
                        "adjusted_risk_pct": cro_decision.adjusted_risk_pct,
                        "correlated_symbols": ", ".join(cro_decision.correlated_symbols),
                        "max_corr": cro_decision.max_corr,
                        "recent_lessons_count": len(memory_lessons),
                    },
                    extra_meta={
                        "symbol": symbol,
                        **cro_decision.model_dump(),
                        "recent_memory_lessons": memory_lessons,
                    },
                    level="WARN" if cro_state == "REJECT" else "INFO",
                )

            cro_blocked = cro_decision is not None and cro_decision.action in (
                "REJECT_HEAT",
                "REJECT_CORRELATION",
            )
            effective_risk_fraction = (
                (cro_decision.adjusted_risk_pct / 100.0)
                if cro_decision is not None
                else (settings.default_risk_pct * size_mult)
            )
            if committee_res.verdict == "REJECT" or cro_blocked:
                sizing_payload = calculate_position_size(
                    equity=float(risk_state.get("starting_equity") or 10000.0),
                    entry_price=float(plan["entry_high"]),
                    stop_loss=float(plan["stop_loss"]),
                    risk_pct=settings.default_risk_pct,
                    max_position_pct=settings.max_position_pct,
                    asset_class=body.market,
                )
                sizing_payload["shares"] = 0
                sizing_payload["notional_usd"] = 0.0
                sizing_payload["risk_usd"] = 0.0
                sizing_payload["size_multiplier"] = 0.0
                sizing_payload["committee_verdict"] = (
                    "REJECT" if committee_res.verdict == "REJECT" else cro_decision.action  # type: ignore[union-attr]
                )
            else:
                sizing_payload = calculate_position_size(
                    equity=float(risk_state.get("starting_equity") or 10000.0),
                    entry_price=float(plan["entry_high"]),
                    stop_loss=float(plan["stop_loss"]),
                    risk_pct=effective_risk_fraction,
                    max_position_pct=settings.max_position_pct * size_mult,
                    asset_class=body.market,
                )
                sizing_payload["size_multiplier"] = size_mult
                sizing_payload["committee_verdict"] = committee_res.verdict
                if cro_decision is not None:
                    open_position_risks.append(
                        OpenPositionRisk(
                            symbol=symbol,
                            asset_class=body.market,
                            risk_pct=cro_decision.adjusted_risk_pct,
                        )
                    )

            committee_dump = committee_res.model_dump()
            catalyst_payload = catalyst_report.model_dump()
            catalyst_payload["investment_committee"] = committee_dump
            catalyst_payload["calculation_trace"] = {
                "regime": regime_info,
                "technical": {
                    "strategy": strategy_code,
                    "strategy_name": plan["strategy_name"],
                    "indicators": plan.get("indicators") or {},
                    "planned_rr": plan["rr_ratio"],
                    "win_prob": plan["win_prob"],
                },
                "gap": {
                    "planned_entry": float(plan["entry_high"]),
                    "live_price": gap_result.live_price,
                    "gap_pct": gap_result.gap_pct,
                    "gap_atr": gap_result.gap_atr,
                    "overnight_gap_atr": gap_result.overnight_gap_atr,
                    "effective_rr": gap_result.effective_rr,
                    "status": gap_result.status,
                    "mode": gap_result.mode,
                    "market": gap_result.market,
                    "max_chase_pct": settings.gap_max_chase_pct,
                    "max_chase_atr": gap_result.max_chase_atr,
                    "max_overnight_shock_atr": gap_result.max_overnight_shock_atr,
                    "min_effective_rr": settings.gap_min_effective_rr,
                    "threshold_formula": gap_result.threshold_formula,
                },
                "meta": {
                    "meta_prob": meta_pred.meta_prob,
                    "meta_tier": meta_pred.meta_tier,
                    "threshold": meta_pred.threshold,
                    "model_source": model_source,
                    "status": meta_pred.status,
                    "pooled_samples": meta_pred.pooled_samples,
                    "pooled_tickers": meta_pred.pooled_tickers,
                    "feature_contributions": contribs_payload,
                    "shap_base_value": meta_pred.shap_base_value,
                },
                "catalyst": catalyst_context,
                "investment_committee": committee_dump,
                "position_sizing": sizing_payload,
            }

            emitted_agents.update(
                {"gap_sentinel", "ml_oracle", "catalyst", "investment_committee", "risk_coach"}
            )
            if gap_result.status == "ACTIONABLE":
                bull_stage_counts["gap_actionable"] += 1
            bull_stage_counts["ml_scored"] += 1
            bull_stage_counts["catalyst_passed"] += 1
            if committee_res.verdict != "REJECT":
                bull_stage_counts["committee_approved"] += 1
            if not cro_blocked:
                bull_stage_counts["cro_approved"] += 1

            # SHADOW_CORE autonomous open (strictly ACTIONABLE, live_price fill, CRO guarded, 0 extra LLM calls)
            if (
                db is not None
                and not body.demo_mode
                and settings.enable_shadow_ledger
                and settings.enable_shadow_core_entries
                and gap_result.status == "ACTIONABLE"
            ):
                opened_core = open_shadow_position(
                    db,
                    tier="SHADOW_CORE",
                    sleeve_code=strategy_code,
                    plan=plan,
                    run_id=run_id,
                    entry_context={
                        "regime": str((regime_info or {}).get("regime") or "BULL"),
                        "regime_aligned": True,
                        "funding_rate": funding_rates.get(symbol),
                        "gap_status": gap_result.status,
                        "committee_verdict": committee_res.verdict,
                        **(plan.get("indicators") or {}),
                    },
                    settings=settings,
                    open_positions_cache=open_shadow_cache,
                    live_price=gap_result.live_price,
                    return_series_map=return_series_map,
                )
                if opened_core is not None:
                    bull_shadow_summary["core_opened"] += 1
                    bull_stage_counts["shadow_core_opened"] += 1

            pick_status = (
                "committee_rejected"
                if committee_res.verdict == "REJECT"
                else ("cro_rejected" if cro_blocked else "pending")
            )
            pick_row: dict[str, Any] = {
                "run_id": run_id,
                "symbol": plan["symbol"],
                "market": plan["market"],
                "strategy": strategy_code,
                "strategy_name": plan["strategy_name"],
                "win_prob": plan["win_prob"],
                "entry_low": plan["entry_low"],
                "entry_high": plan["entry_high"],
                "stop_loss": plan["stop_loss"],
                "target_price": plan["target_price"],
                "rr_ratio": plan["rr_ratio"],
                "catalyst_summary": plan["catalyst_summary"],
                "catalyst_report": catalyst_payload,
                "gap_status": gap_result.status,
                "gap_pct": gap_result.gap_pct,
                "live_price_at_check": gap_result.live_price,
                "effective_rr": gap_result.effective_rr,
                "meta_prob": meta_pred.meta_prob,
                "meta_tier": meta_pred.meta_tier,
                "status": pick_status,
            }
            if db is not None:
                ins = db.table("kairo_trade_picks").insert(pick_row).execute()
                if ins.data:
                    pick_row = ins.data[0]
            if committee_res.verdict == "REJECT" or cro_blocked:
                rejected_count += 1
                _write_log(
                    db,
                    run_id,
                    "WARN",
                    "cro_rejected" if cro_blocked else "committee_rejected",
                    (
                        f"{symbol}: blocked by CRO Portfolio Guard ({cro_decision.action})."
                        if cro_blocked and cro_decision is not None
                        else f"{symbol}: rejected by Investment Committee; paper execution blocked."
                    ),
                    {"symbol": symbol, "investment_committee": committee_dump},
                )
                continue
            created_picks.append(pick_row)
            _write_log(
                db,
                run_id,
                "INFO",
                "pick_created",
                f"{symbol}: setup passed risk gate (R:R 1:{plan['rr_ratio']}, win_prob {plan['win_prob']}%).",
                {
                    "symbol": symbol,
                    "rr_ratio": plan["rr_ratio"],
                    "win_prob": plan["win_prob"],
                },
            )

            line_delivery = dispatch_pick_line_alert(
                pick_row,
                settings=settings,
                db=db,
                demo_mode=body.demo_mode,
            )
            delivery_status = str(line_delivery.get("status") or "dry_run")
            _write_telemetry_log(
                db,
                run_id,
                stage="line_notify",
                agent_id="catalyst",
                state=(
                    "ERROR"
                    if delivery_status == "failed"
                    else (
                        "REJECT"
                        if delivery_status == "skipped_invalidated_gap"
                        else "ALERT"
                    )
                ),
                market=body.market,
                ticker=symbol,
                formula="gap_status != INVALIDATED_GAP AND delivery_status in (sent, dry_run)",
                summary=f"{symbol}: LINE alert {delivery_status}.",
                metrics={
                    "conviction_score": catalyst_report.conviction_score,
                    "effective_rr": gap_result.effective_rr,
                    "meta_prob": meta_pred.meta_prob,
                    "delivery_status": delivery_status,
                },
                extra_meta={"symbol": symbol, "delivery": line_delivery},
                level=(
                    "ERROR"
                    if delivery_status == "failed"
                    else (
                        "WARN"
                        if delivery_status == "skipped_invalidated_gap"
                        else "INFO"
                    )
                ),
            )

        radar_count = 0
        radar_candidates: list[dict[str, Any]] = []
        if db is not None and universe:
            radar_aligned = (
                bool(regime_info["allow_longs"]) if regime_info is not None else True
            )
            radar_scope = (
                {sym: c for sym, c in universe.items() if sym in active_watchlist_set}
                if active_watchlist_set is not None
                else universe
            )
            radar_candidates = compute_proximity_candidates(
                radar_scope,
                body.market,
                regime_aligned=radar_aligned,
                enable_bear_short_playbook=settings.enable_bear_short_playbook,
            )
            persisted_radar = persist_proximity_radar(
                db,
                run_id=run_id,
                market=body.market,
                candidates=radar_candidates,
                limit=5,
            )
            radar_count = len(persisted_radar)

        if (
            db is not None
            and not body.demo_mode
            and settings.enable_shadow_ledger
            and settings.enable_shadow_lab
            and universe
        ):
            lab_candidates = collect_shadow_lab_candidates(
                universe,
                market=body.market,
                regime=str((regime_info or {}).get("regime") or "BULL"),
                radar_candidates=radar_candidates,
                funding_rates=funding_rates,
                exclude_symbols=qualified_bull_syms,
                watchlist_symbols=active_watchlist_set,
                crowded_long_threshold=settings.crypto_funding_crowded_long_threshold,
                crowded_short_threshold=settings.crypto_funding_crowded_short_threshold,
            )
            for lab_plan in lab_candidates:
                if bull_shadow_summary["lab_opened"] >= int(settings.shadow_lab_max_new_per_scan):
                    break
                opened_lab = open_shadow_position(
                    db,
                    tier="SHADOW_LAB",
                    sleeve_code=str(lab_plan["sleeve_code"]),
                    plan=lab_plan,
                    run_id=run_id,
                    entry_context={
                        "regime": str((regime_info or {}).get("regime") or "BULL"),
                        "regime_aligned": bool(lab_plan.get("regime_aligned", True)),
                        "funding_rate": funding_rates.get(lab_plan["symbol"]),
                        "failed_soft_gate": lab_plan.get("failed_soft_gate"),
                        **(lab_plan.get("indicators") or {}),
                    },
                    settings=settings,
                    open_positions_cache=open_shadow_cache,
                    return_series_map=return_series_map,
                )
                if opened_lab is not None:
                    bull_shadow_summary["lab_opened"] += 1
                    bull_stage_counts["shadow_lab_opened"] += 1

        if db is not None and not body.demo_mode:
            _emit_missing_agent_stage_summaries(
                db,
                run_id,
                market=body.market,
                emitted_agents=emitted_agents,
                upstream_blocker="strategist",
                benchmark=str((regime_info or {}).get("benchmark") or ("SPY" if body.market == "US" else "BTCUSDT")),
            )

        bull_funnel = build_scan_funnel(
            regime=str((regime_info or {}).get("regime") or "BULL"),
            benchmark=str((regime_info or {}).get("benchmark") or ("SPY" if body.market == "US" else "BTCUSDT")),
            universe_screened=int((screener_meta or {}).get("universe_scanned_count") or len(universe)),
            shortlist_size=int((screener_meta or {}).get("shortlist_count") or len(universe)),
            candles_loaded=len(universe),
            fetch_errors=fetch_errors,
            universe=universe,
            stage_counts=bull_stage_counts,
            drop_off_reasons=bull_drop_offs,
            near_misses=bull_near_misses,
        )

        us_desk_summary: dict[str, Any] | None = None
        if (
            body.market == "US"
            and not body.demo_mode
            and settings.enable_us_conviction_desk
            and benchmark_candles
        ):
            _u_mode, desk_symbols, u_min_price, u_min_adv50, u_min_atr = (
                resolve_us_desk_universe_config(settings)
            )
            if body.symbols:
                desk_gate = evaluate_us_desk_cash_gate(benchmark_candles)
                earnings_map: dict[str, dict[str, Any]] = {}
                shield_source = "disabled"
                if settings.enable_us_desk_earnings_shield:
                    if desk_gate.allow_entries:
                        earnings_map, shield_source = fetch_us_desk_earnings_map(
                            sorted(universe.keys()),
                            window_trading_days=settings.us_desk_earnings_shield_trading_days,
                        )
                    else:
                        shield_source = "standby_cash"
                desk_scan = evaluate_us_desk_universe(
                    universe,
                    benchmark_candles,
                    slot_usd=settings.us_desk_default_slot_usd,
                    risk_cap_pct=settings.us_desk_risk_cap_pct,
                    min_share_price=u_min_price,
                    min_adv50_usd=u_min_adv50,
                    min_atr_pct=u_min_atr,
                    earnings_map=earnings_map,
                    earnings_shield_enabled=settings.enable_us_desk_earnings_shield,
                    earnings_shield_window_td=settings.us_desk_earnings_shield_trading_days,
                    earnings_shield_source=shield_source,
                )
            else:
                desk_scan = scan_us_desk_chunked(
                    symbols=desk_symbols,
                    spy_candles=benchmark_candles,
                    settings=settings,
                    preloaded_universe=universe,
                )
            us_desk_summary = {
                **persist_us_desk_scan(db, run_id=run_id, scan_result=desk_scan),
                "exit_check": check_us_desk_exits(
                    db,
                    settings=settings,
                    live_prices={
                        sym: float(bars[-1]["close"])
                        for sym, bars in universe.items()
                        if bars
                    },
                ),
            }

        summary = {
            "market": body.market,
            "demo_mode": body.demo_mode,
            "scanned": len(universe),
            "picks_created": len(created_picks),
            "risk_rejected": rejected_count,
            "fetch_errors": fetch_errors,
            "regime_blocked": False,
            "model_source": model_source,
            "proximity_radar_count": radar_count,
            "universe_screener": screener_meta,
            "investment_committee": committee_counters,
            "cro_guard": cro_counters,
            "recent_memory_lessons": recent_lessons_seen,
            "regime": regime_info,
            "funnel": bull_funnel,
            "shadow": bull_shadow_summary,
            "us_desk": us_desk_summary,
            "haa_sleeve": (
                _run_haa_orthogonal_sleeve(db, settings)
                if (
                    body.market == "US"
                    and not body.demo_mode
                    and not body.symbols
                    and settings.enable_haa_orthogonal_sleeve
                )
                else None
            ),
            "settlement": (
                settlement_summary.model_dump()
                if settlement_summary is not None
                else None
            ),
        }
        _write_log(
            db,
            run_id,
            "INFO",
            "scan_complete",
            f"Completed {body.market} {mode_label} scan: {len(created_picks)} pick(s) created.",
            summary,
        )
        _finalize_run(db, run_id, "completed", summary)

        return {
            "status": "ok",
            "run_id": run_id,
            "supabase_persisted": db is not None,
            **summary,
            "picks": created_picks,
        }
    except Exception as exc:
        _write_log(
            db,
            run_id,
            "ERROR",
            "scan_failed",
            f"Scan failed: {exc}",
        )
        _finalize_run(db, run_id, "failed", {"error": str(exc)})
        raise HTTPException(status_code=500, detail=f"Scan failed: {exc}") from exc


def _fmt_alert_price(val: Any) -> str:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return "n/a"
    decimals = 4 if num < 10.0 else 2
    return f"{num:.{decimals}f}"


def open_paper_position_for_pick(
    db: Any,
    pick: dict[str, Any],
    entry_price: float,
    settings: Settings,
    *,
    run_id: str | None = None,
) -> dict[str, Any] | None:
    """Open a cost-adjusted, risk-sized paper position via PaperExecutionAdapter."""
    if db is None or entry_price <= 0.0:
        return None
    risk_state = fetch_risk_state(db)
    if risk_state.get("kill_switch_active"):
        return None

    pick_id = str(pick.get("id") or "").strip() or None
    symbol = str(pick.get("symbol") or "").upper().strip()
    market = str(pick.get("market") or "US").upper().strip() or "US"
    stop_loss = float(pick.get("stop_loss") or 0.0)
    target_price = float(pick.get("target_price") or 0.0)
    if not symbol or stop_loss <= 0.0 or target_price <= 0.0:
        return None

    if pick_id:
        try:
            existing = (
                db.table("kairo_paper_ledger")
                .select("trade_id")
                .eq("pick_id", pick_id)
                .eq("event_type", "OPEN")
                .limit(1)
                .execute()
            )
            if existing.data:
                return None
        except Exception:
            pass

    report = pick.get("catalyst_report")
    report_side = report.get("side") if isinstance(report, dict) else None
    pick_side = resolve_pick_side(
        side=pick.get("side") or report_side,
        entry_low=pick.get("entry_low"),
        entry_high=pick.get("entry_high"),
        stop_loss=stop_loss,
        target_price=target_price,
        strategy=pick.get("strategy"),
        strategy_name=pick.get("strategy_name"),
    )

    # Target-Anchor Fix: if fill price gaps close to SL, re-anchor TP to planned R:R
    actual_risk = (stop_loss - entry_price) if pick_side == "SHORT" else (entry_price - stop_loss)
    if actual_risk > 0.0:
        default_rr = 2.0 if pick_side == "SHORT" else 2.5
        raw_planned_rr = float(pick.get("rr_ratio") or default_rr)
        planned_rr = min(3.5, max(1.5, raw_planned_rr))
        raw_rr = (
            ((entry_price - target_price) / actual_risk)
            if pick_side == "SHORT"
            else ((target_price - entry_price) / actual_risk)
        )
        if raw_rr > planned_rr + 0.5:
            decimals = 4 if entry_price < 10.0 else 2
            target_price = (
                round(entry_price - planned_rr * actual_risk, decimals)
                if pick_side == "SHORT"
                else round(entry_price + planned_rr * actual_risk, decimals)
            )

    eff_risk_pct = (
        settings.default_risk_pct * settings.bear_short_risk_multiplier
        if pick_side == "SHORT"
        else settings.default_risk_pct
    )
    order_side: Literal["BUY", "SELL"] = "SELL" if pick_side == "SHORT" else "BUY"

    adapter = get_execution_adapter(
        db,
        execution_mode=settings.resolved_execution_mode,
        asset_class=market,
        live_broker_enabled=settings.live_broker_enabled,
    )
    equity = adapter.get_account_equity()
    sizing = calculate_position_size(
        equity=equity,
        entry_price=entry_price,
        stop_loss=stop_loss,
        risk_pct=eff_risk_pct,
        max_position_pct=settings.max_position_pct,
        asset_class=market,
    )
    qty = float(sizing.get("quantity") or 0.0)
    if qty <= 0.0:
        return None

    strategy_name = str(pick.get("strategy") or pick.get("strategy_name") or "EMA_PULLBACK")
    ml_prob = pick.get("meta_prob")
    order = adapter.place_order(
        symbol=symbol,
        side=order_side,
        quantity=qty,
        order_type="MARKET",
        stop_loss=stop_loss,
        take_profit=target_price,
        asset_class=market,
        price=entry_price,
        pick_id=pick_id,
        strategy_name=strategy_name,
        ml_prob=ml_prob,
    )
    if run_id and order.get("status") == "filled":
        _write_telemetry_log(
            db,
            run_id,
            stage="paper_order_opened",
            agent_id="catalyst",
            state="ALERT",
            market="CRYPTO" if market == "CRYPTO" else "US",
            ticker=symbol,
            formula="risk_pct == 0.01 AND notional <= 0.20 * equity",
            summary=(
                f"{symbol}: PAPER BUY {qty} @ {order['fill_price']} "
                f"(fee=${order['entry_fee_usd']:.4f}, slip=${order['slippage_usd']:.4f})."
            ),
            metrics={
                "quantity": qty,
                "fill_price": order["fill_price"],
                "entry_fee_usd": order["entry_fee_usd"],
                "slippage_usd": order["slippage_usd"],
            },
            level="INFO",
        )
    return order


def _parse_iso_datetime(raw: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp string into a timezone-aware UTC datetime."""
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _is_target_already_hit(
    current_price: float | None,
    target_price: Any,
    side: Literal["LONG", "SHORT"],
) -> bool:
    """Return True if live price has already reached or passed target_price before entry."""
    if current_price is None or current_price <= 0.0:
        return False
    try:
        tp = float(target_price)
    except (TypeError, ValueError):
        return False
    if tp <= 0.0:
        return False
    return current_price <= tp if side == "SHORT" else current_price >= tp


@router.post("/watch-approved", dependencies=[Depends(verify_cron_secret)])
def watch_approved_picks(
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Fast Sniper Watch for operator-approved picks (no heavy ML or full scan)."""
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    db = get_supabase_admin()
    if db is None:
        return {
            "status": "ok",
            "watched": 0,
            "alerts_sent": 0,
            "entry_triggered": 0,
            "invalidated": 0,
            "expired": 0,
            "checked_at": now_iso,
            "results": [],
            "settlement": None,
        }

    resp = (
        db.table("kairo_trade_picks")
        .select("*")
        .eq("status", "approved")
        .order("created_at", desc=True)
        .execute()
    )
    approved_picks = [
        dict(r)
        for r in (resp.data or [])
        if not r.get("invalidated_at")
        and (
            settings.enable_crypto_market
            or str(r.get("market") or "US").upper().strip() != "CRYPTO"
        )
    ]

    if not approved_picks:
        settlement_summary = settle_open_paper_trades(db, market="US" if not settings.enable_crypto_market else None)
        us_desk_exits = (
            check_us_desk_exits(db, settings=settings)
            if settings.enable_us_conviction_desk
            else None
        )
        return {
            "status": "ok",
            "watched": 0,
            "alerts_sent": 0,
            "entry_triggered": 0,
            "invalidated": 0,
            "expired": 0,
            "checked_at": now_iso,
            "results": [],
            "us_desk_exits": us_desk_exits,
            "settlement": (
                settlement_summary.model_dump()
                if settlement_summary.checked_open_trades > 0
                else None
            ),
        }

    # Fetch live quotes ONLY for the approved tickers (fresh, uncached, batched)
    price_keys = [
        (str(p.get("symbol") or ""), str(p.get("market") or "US"))
        for p in approved_picks
        if p.get("symbol")
    ]
    prices_map = fetch_latest_prices_batch(
        price_keys,
        ttl_seconds=0.0,
        timeout=4.0,
    )

    alerts_sent = 0
    entry_triggered = 0
    invalidated_count = 0
    expired_count = 0
    watch_results: list[dict[str, Any]] = []

    for pick in approved_picks:
        pick_id = str(pick.get("id") or "")
        symbol = str(pick.get("symbol") or "").upper().strip()
        market = str(pick.get("market") or "US").upper().strip() or "US"
        current_price = prices_map.get((symbol, market))

        report = pick.get("catalyst_report")
        report_side = report.get("side") if isinstance(report, dict) else None
        pick_side = resolve_pick_side(
            side=pick.get("side") or report_side,
            entry_low=pick.get("entry_low"),
            entry_high=pick.get("entry_high"),
            stop_loss=pick.get("stop_loss"),
            target_price=pick.get("target_price"),
            strategy=pick.get("strategy"),
            strategy_name=pick.get("strategy_name"),
        )
        live_eval = evaluate_pick_live_status(
            current_price=current_price,
            entry_low=pick.get("entry_low"),
            entry_high=pick.get("entry_high"),
            stop_loss=pick.get("stop_loss"),
            target_price=pick.get("target_price"),
            side=pick_side,
        )

        action = "watching"
        delivery: dict[str, Any] | None = None
        paper_order: dict[str, Any] | None = None

        ttl_expired = False
        if not pick.get("entry_alert_sent_at") and settings.sniper_watch_ttl_hours > 0:
            ref_dt = _parse_iso_datetime(pick.get("approved_at")) or _parse_iso_datetime(
                pick.get("created_at")
            )
            if (
                ref_dt is not None
                and (now_dt - ref_dt).total_seconds()
                >= settings.sniper_watch_ttl_hours * 3600.0
            ):
                ttl_expired = True

        if ttl_expired:
            action = "expired_ttl"
            update_payload: dict[str, Any] = {
                "status": "expired",
                "last_watched_at": now_iso,
            }
            if live_eval.current_price is not None:
                update_payload["last_watched_price"] = live_eval.current_price
            if pick_id:
                db.table("kairo_trade_picks").update(update_payload).eq(
                    "id", pick_id
                ).execute()
            if pick.get("run_id"):
                _write_log(
                    db,
                    str(pick["run_id"]),
                    "INFO",
                    "sniper_watch_expired",
                    f"{symbol}: Sniper Watch auto-expired after TTL ({settings.sniper_watch_ttl_hours:.0f}h).",
                    {"pick_id": pick_id, "reason": "ttl_exceeded"},
                )
            expired_count += 1

        elif live_eval.live_status == "INVALIDATED":
            action = "invalidated"
            update_payload: dict[str, Any] = {
                "status": "invalidated",
                "invalidated_at": now_iso,
                "last_watched_price": live_eval.current_price,
                "last_watched_at": now_iso,
            }
            if pick_id:
                db.table("kairo_trade_picks").update(update_payload).eq(
                    "id", pick_id
                ).execute()
            alert_text = (
                f"PLAN INVALIDATED: {symbol} broke SL at "
                f"${_fmt_alert_price(live_eval.current_price)} "
                f"(SL ${_fmt_alert_price(pick.get('stop_loss'))})"
            )
            delivery = dispatch_sniper_line_alert(
                pick,
                alert_text=alert_text,
                alert_kind="sniper_invalidated",
                settings=settings,
                db=db,
            )
            invalidated_count += 1
            if str(delivery.get("status") or "") in ("sent", "dry_run"):
                alerts_sent += 1

        elif not pick.get("entry_alert_sent_at") and _is_target_already_hit(
            live_eval.current_price,
            pick.get("target_price"),
            pick_side,
        ):
            action = "expired_target_hit"
            update_payload = {
                "status": "expired",
                "last_watched_price": live_eval.current_price,
                "last_watched_at": now_iso,
            }
            if pick_id:
                db.table("kairo_trade_picks").update(update_payload).eq(
                    "id", pick_id
                ).execute()
            if pick.get("run_id"):
                _write_log(
                    db,
                    str(pick["run_id"]),
                    "INFO",
                    "sniper_watch_expired",
                    f"{symbol}: Sniper Watch auto-expired (target already hit before entry).",
                    {
                        "pick_id": pick_id,
                        "reason": "target_already_hit",
                        "side": pick_side,
                        "current_price": live_eval.current_price,
                        "target_price": pick.get("target_price"),
                    },
                )
            expired_count += 1

        elif live_eval.live_status == "IN_ZONE" and not pick.get("entry_alert_sent_at"):
            action = "entry_triggered"
            update_payload = {
                "entry_alert_sent_at": now_iso,
                "last_watched_price": live_eval.current_price,
                "last_watched_at": now_iso,
            }
            if pick_id:
                db.table("kairo_trade_picks").update(update_payload).eq(
                    "id", pick_id
                ).execute()
            alert_text = (
                f"ENTRY ZONE HIT: {symbol} at "
                f"${_fmt_alert_price(live_eval.current_price)} | "
                f"Entry {_fmt_alert_price(pick.get('entry_low'))}-"
                f"{_fmt_alert_price(pick.get('entry_high'))} | "
                f"SL {_fmt_alert_price(pick.get('stop_loss'))} | "
                f"TP {_fmt_alert_price(pick.get('target_price'))}"
            )
            delivery = dispatch_sniper_line_alert(
                pick,
                alert_text=alert_text,
                alert_kind="sniper_entry_hit",
                settings=settings,
                db=db,
            )
            entry_triggered += 1
            if str(delivery.get("status") or "") in ("sent", "dry_run"):
                alerts_sent += 1
            if live_eval.current_price is not None:
                paper_order = open_paper_position_for_pick(
                    db,
                    pick,
                    float(live_eval.current_price),
                    settings,
                )

        else:
            if live_eval.live_status == "IN_ZONE" and pick.get("entry_alert_sent_at"):
                action = "already_alerted"
            if pick_id and live_eval.current_price is not None:
                db.table("kairo_trade_picks").update(
                    {
                        "last_watched_price": live_eval.current_price,
                        "last_watched_at": now_iso,
                    }
                ).eq("id", pick_id).execute()

        watch_results.append(
            {
                "pick_id": pick_id,
                "symbol": symbol,
                "market": market,
                "current_price": live_eval.current_price,
                "live_status": live_eval.live_status,
                "distance_to_entry_pct": live_eval.distance_to_entry_pct,
                "action": action,
                "line_delivery": delivery,
                "paper_order": paper_order,
            }
        )

    # Settle any open paper positions reusing the prices already fetched
    live_prices_by_symbol = {
        sym: price
        for (sym, _mkt), price in prices_map.items()
        if price is not None
    }
    settlement_summary = settle_open_paper_trades(
        db,
        market="US" if not settings.enable_crypto_market else None,
        candles_by_symbol={sym: [] for sym in live_prices_by_symbol},
        live_prices_by_symbol=live_prices_by_symbol,
    )
    us_desk_exits = (
        check_us_desk_exits(
            db,
            settings=settings,
            live_prices=live_prices_by_symbol,
        )
        if settings.enable_us_conviction_desk
        else None
    )

    heartbeat_run_id = next(
        (str(p.get("run_id") or "").strip() for p in approved_picks if p.get("run_id")),
        "",
    )
    if heartbeat_run_id:
        closest_item = min(
            watch_results,
            key=lambda item: (
                abs(float(item["distance_to_entry_pct"]))
                if item.get("distance_to_entry_pct") is not None
                else float("inf")
            ),
        )
        closest_dist = closest_item.get("distance_to_entry_pct")
        _write_telemetry_log(
            db,
            heartbeat_run_id,
            stage="sniper_watch_heartbeat",
            agent_id="catalyst",
            state="ALERT" if (entry_triggered > 0 or invalidated_count > 0) else "PASS",
            market=str(closest_item.get("market") or "US"),
            ticker=str(closest_item.get("symbol") or "") or None,
            formula="entry_low <= live_price <= entry_high",
            summary=(
                f"Sniper Watch checked {len(approved_picks)} approved pick(s): "
                f"{entry_triggered} hit, {invalidated_count} invalidated, {expired_count} expired."
            ),
            metrics={
                "watched": len(approved_picks),
                "entry_triggered": entry_triggered,
                "invalidated": invalidated_count,
                "expired": expired_count,
                "closest_distance_pct": closest_dist,
            },
            level="INFO",
        )

    return {
        "status": "ok",
        "watched": len(approved_picks),
        "alerts_sent": alerts_sent,
        "entry_triggered": entry_triggered,
        "invalidated": invalidated_count,
        "expired": expired_count,
        "checked_at": now_iso,
        "results": watch_results,
        "us_desk_exits": us_desk_exits,
        "settlement": (
            settlement_summary.model_dump()
            if settlement_summary.checked_open_trades > 0
            else None
        ),
    }
