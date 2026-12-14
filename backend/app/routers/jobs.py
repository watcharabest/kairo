from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.core.supabase import get_supabase_admin
from app.engine.catalyst_agent import CatalystAgent
from app.engine.gap_guardrail import evaluate_gap_guardrail
from app.engine.meta_labeling import (
    MetaLabelingModel,
    fit_pooled_meta_model,
    score_candidate_with_meta_model,
)
from app.engine.news_fetcher import fetch_news_headlines
from app.engine.regime_gate import evaluate_macro_regime
from app.engine.risk_gate import validate_trade_plan
from app.engine.rules.ema_pullback import evaluate_ema_pullback
from app.routers.ledger import fetch_risk_state
from app.services.line_client import dispatch_pick_line_alert
from app.services.market_data import (
    DEFAULT_CRYPTO_WATCHLIST,
    DEFAULT_US_WATCHLIST,
    fetch_benchmark_candles,
    fetch_crypto_candles,
    fetch_latest_price,
    fetch_us_candles,
)

router = APIRouter(prefix="/jobs", tags=["jobs"])


class ScanRequest(BaseModel):
    market: Literal["US", "CRYPTO"]
    demo_mode: bool = False
    symbols: list[str] | None = None
    bypass_regime: bool = False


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
            _write_log(
                db,
                run_id,
                "WARN",
                "kill_switch",
                f"Scan aborted: Kill Switch active ({ks_reason}).",
                summary,
            )
            _finalize_run(db, run_id, "completed", summary)
            return {
                "status": "ok",
                "run_id": run_id,
                "supabase_persisted": db is not None,
                **summary,
                "picks": [],
            }

        mode_label = "DEMO" if body.demo_mode else "LIVE"
        _write_log(
            db,
            run_id,
            "INFO",
            "scan_start",
            f"Starting {body.market} {mode_label} rule scan (bypass_regime={body.bypass_regime}).",
            {
                "market": body.market,
                "demo_mode": body.demo_mode,
                "bypass_regime": body.bypass_regime,
            },
        )

        universe: dict[str, list[dict[str, Any]]] = {}
        benchmark_candles: list[dict[str, Any]] | None = None

        if body.demo_mode:
            universe = _get_demo_universe(body.market)
            _write_log(
                db,
                run_id,
                "INFO",
                "fetch_candles",
                f"Loaded {len(universe)} synthetic demo symbols for {body.market}.",
                {"symbols": list(universe.keys())},
            )
        else:
            # Step 1: Macro Regime Gate (SPY 1d / BTCUSDT 1d)
            benchmark_candles = fetch_benchmark_candles(body.market)
            regime_info = evaluate_macro_regime(body.market, benchmark_candles)
            _write_log(
                db,
                run_id,
                "INFO" if regime_info["allow_longs"] else "WARN",
                "regime_gate",
                (
                    f"Macro Regime {regime_info['benchmark']}: {regime_info['regime']} "
                    f"(EMA30={regime_info['ema30']}, EMA90={regime_info['ema90']})."
                ),
                regime_info,
            )

            if not regime_info["allow_longs"] and not body.bypass_regime:
                summary = {
                    "market": body.market,
                    "demo_mode": False,
                    "scanned": 0,
                    "picks_created": 0,
                    "risk_rejected": 0,
                    "fetch_errors": 0,
                    "regime_blocked": True,
                    "regime": regime_info,
                }
                _write_log(
                    db,
                    run_id,
                    "WARN",
                    "scan_complete",
                    f"{regime_info['benchmark']} is BEAR — skipping long setups to protect capital.",
                    summary,
                )
                _finalize_run(db, run_id, "completed", summary)
                return {
                    "status": "ok",
                    "run_id": run_id,
                    "supabase_persisted": db is not None,
                    **summary,
                    "picks": [],
                }

            # Step 2: Fetch real candles for watchlist symbols
            raw_symbols = (
                body.symbols
                if body.symbols
                else (
                    DEFAULT_US_WATCHLIST
                    if body.market == "US"
                    else DEFAULT_CRYPTO_WATCHLIST
                )
            )
            watchlist = [s.upper().strip() for s in raw_symbols if s.strip()]
            _write_log(
                db,
                run_id,
                "INFO",
                "fetch_candles",
                f"Fetching live {body.market} candles for {len(watchlist)} symbols.",
                {"symbols": watchlist},
            )

            for symbol in watchlist:
                try:
                    candles = (
                        fetch_us_candles(symbol)
                        if body.market == "US"
                        else fetch_crypto_candles(symbol)
                    )
                    if not candles:
                        fetch_errors += 1
                        _write_log(
                            db,
                            run_id,
                            "WARN",
                            "fetch_candles",
                            f"{symbol}: empty candle series returned; skipping.",
                            {"symbol": symbol},
                        )
                        continue
                    universe[symbol] = candles
                except Exception as sym_exc:
                    fetch_errors += 1
                    _write_log(
                        db,
                        run_id,
                        "WARN",
                        "fetch_candles",
                        f"{symbol}: fetch failed ({sym_exc}); skipping.",
                        {"symbol": symbol, "error": str(sym_exc)},
                    )

        # Step 3: Evaluate EMA20/50 pullback + Risk Gatekeeper
        # Lazily fit one pooled multi-ticker LightGBM model for the scan universe
        pooled_meta_model: MetaLabelingModel | None = None
        pooled_meta_fitted = False
        macro_bull_flag: bool | None = (
            bool(regime_info["allow_longs"]) if regime_info is not None else None
        )

        for symbol, candles in universe.items():
            plan = evaluate_ema_pullback(symbol, body.market, candles)
            if plan is None:
                _write_log(
                    db,
                    run_id,
                    "INFO",
                    "evaluate_rule",
                    f"{symbol}: no EMA20/50 pullback setup.",
                    {"symbol": symbol},
                )
                continue

            passed, reason = validate_trade_plan(plan, min_rr=2.0)
            if not passed:
                rejected_count += 1
                _write_log(
                    db,
                    run_id,
                    "WARN",
                    "risk_gate",
                    f"{symbol}: rejected by risk gate ({reason}).",
                    {"symbol": symbol, "reason": reason},
                )
                continue

            # Step 4: Phase 3 Enrichment (ONLY for candidates passing Regime + Rule + Risk Gate)
            headlines = (
                []
                if body.demo_mode
                else fetch_news_headlines(symbol, body.market, max_items=5)
            )
            catalyst_report = catalyst_agent.analyze(plan, headlines=headlines)
            _write_log(
                db,
                run_id,
                "INFO" if catalyst_report.status == "ok" else "WARN",
                "catalyst_agent",
                (
                    f"{symbol}: catalyst {catalyst_report.status} "
                    f"(conviction {catalyst_report.conviction_score}/5, "
                    f"flags={catalyst_report.risk_flags})."
                ),
                {
                    "symbol": symbol,
                    "status": catalyst_report.status,
                    "conviction_score": catalyst_report.conviction_score,
                    "risk_flags": catalyst_report.risk_flags,
                    "model_used": catalyst_report.model_used,
                },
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
            _write_log(
                db,
                run_id,
                "INFO" if gap_result.status == "ACTIONABLE" else "WARN",
                "gap_guardrail",
                (
                    f"{symbol}: gap guardrail {gap_result.status} "
                    f"(live={gap_result.live_price}, gap={gap_pct_str}, "
                    f"eff_rr={eff_rr_str})."
                ),
                {
                    "symbol": symbol,
                    **gap_result.model_dump(),
                },
            )

            if not pooled_meta_fitted:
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
                pooled_meta_fitted = True

            meta_pred = score_candidate_with_meta_model(
                candles=candles,
                plan=plan,
                symbol=symbol,
                market=body.market,
                pooled_model=pooled_meta_model,
                macro_regime_bull=macro_bull_flag,
            )
            _write_log(
                db,
                run_id,
                "INFO",
                "meta_labeling",
                (
                    f"{symbol}: meta-label {meta_pred.status} "
                    f"(tier={meta_pred.meta_tier}, prob={meta_pred.meta_prob})."
                ),
                {"symbol": symbol, **meta_pred.model_dump()},
            )

            catalyst_payload = catalyst_report.model_dump()
            catalyst_payload["calculation_trace"] = {
                "regime": regime_info,
                "technical": {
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
                    "status": meta_pred.status,
                    "pooled_samples": meta_pred.pooled_samples,
                    "pooled_tickers": meta_pred.pooled_tickers,
                },
            }

            pick_row: dict[str, Any] = {
                "run_id": run_id,
                "symbol": plan["symbol"],
                "market": plan["market"],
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
                "status": "pending",
            }
            if db is not None:
                ins = db.table("kairo_trade_picks").insert(pick_row).execute()
                if ins.data:
                    pick_row = ins.data[0]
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
            _write_log(
                db,
                run_id,
                (
                    "ERROR"
                    if delivery_status == "failed"
                    else (
                        "WARN"
                        if delivery_status == "skipped_invalidated_gap"
                        else "INFO"
                    )
                ),
                "line_notify",
                f"{symbol}: LINE alert {delivery_status}.",
                {"symbol": symbol, "delivery": line_delivery},
            )

        summary = {
            "market": body.market,
            "demo_mode": body.demo_mode,
            "scanned": len(universe),
            "picks_created": len(created_picks),
            "risk_rejected": rejected_count,
            "fetch_errors": fetch_errors,
            "regime_blocked": False,
            "regime": regime_info,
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
