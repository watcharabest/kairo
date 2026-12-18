from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import threading
from typing import Any, Literal, Sequence

from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.engine.post_mortem import analyze_closed_trade_forensics
from app.services.gemini_router import (
    GeminiModelRouter,
    GeminiRouterError,
    Tier,
)

logger = logging.getLogger(__name__)

_POST_MORTEM_LLM_LOCK = threading.Lock()
_POST_MORTEM_LLM_USAGE: tuple[str, int] = ("", 0)


def reset_post_mortem_llm_budget() -> None:
    """Reset in-memory daily post-mortem LLM counter (useful for tests)."""
    global _POST_MORTEM_LLM_USAGE
    with _POST_MORTEM_LLM_LOCK:
        _POST_MORTEM_LLM_USAGE = ("", 0)


def _consume_post_mortem_llm_slot(
    *,
    daily_cap: int,
    per_scan_cap: int,
    scan_llm_counter: dict[str, int] | None,
) -> bool:
    """Atomically reserve one Stage-2 Tier-1 LLM slot if under daily and per-scan caps."""
    global _POST_MORTEM_LLM_USAGE
    if daily_cap <= 0 or per_scan_cap <= 0:
        return False
    if scan_llm_counter is not None and int(scan_llm_counter.get("used", 0)) >= per_scan_cap:
        return False
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with _POST_MORTEM_LLM_LOCK:
        day, count = _POST_MORTEM_LLM_USAGE
        if day != today:
            day, count = today, 0
        if count >= daily_cap:
            return False
        _POST_MORTEM_LLM_USAGE = (day, count + 1)
    if scan_llm_counter is not None:
        scan_llm_counter["used"] = int(scan_llm_counter.get("used", 0)) + 1
    return True


class TradeLessonOutput(BaseModel):
    mistake_category: Literal[
        "NONE",
        "GOOD_EXECUTION",
        "BREAKEVEN_PROTECTED",
        "STOP_TOO_TIGHT",
        "GAVE_BACK_PROFIT",
        "FAKEOUT",
        "REGIME_HEADWIND",
        "FUNDING_DRAG",
        "SQUEEZE_TRAP",
        "OVEREXTENDED",
        "CORRELATION_RISK",
        "TIME_DECAY",
        "BAD_RR_REALIZATION",
    ]
    lesson_summary: str
    tags: list[str] = Field(default_factory=list)


class ReflectiveMemoryService:
    """Sub-Agent 08-B: Reflective Memory Coach backed by Tier 1 Gemini + kairo_agent_memory."""

    def __init__(
        self,
        *,
        router: GeminiModelRouter | None = None,
        db: Any | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._router = router
        self._db = db

    def _get_router(self) -> GeminiModelRouter:
        if self._router is None:
            self._router = GeminiModelRouter(settings=self._settings)
        return self._router

    def record_closed_trade_lesson(
        self, closed_trade: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Distill a closed trade into a concise lesson and persist to kairo_agent_memory."""
        if not self._settings.enable_reflective_memory:
            return None

        symbol = str(closed_trade.get("symbol") or "UNKNOWN").upper().strip()
        asset_class = str(closed_trade.get("asset_class") or "US").upper().strip()
        strategy = str(closed_trade.get("strategy_name") or closed_trade.get("strategy") or "EMA_PULLBACK")
        outcome = str(closed_trade.get("exit_reason") or closed_trade.get("outcome") or "CLOSED")
        pnl_r = closed_trade.get("realized_r")
        pnl_usd = closed_trade.get("realized_pnl")

        prompt = (
            f"You are Sub-Agent 08-B (Reflective Memory Coach) for Kairo.\n"
            f"Distill this closed trade into a crisp 1-2 sentence actionable rule for future Investment Committee decisions.\n"
            f"Trade Details:\n{json.dumps(closed_trade, default=str, indent=2)}"
        )

        try:
            res = self._get_router().generate_structured(
                Tier.WORKER,
                prompt,
                TradeLessonOutput,
                system_instruction="You are a quantitative trading post-mortem coach. Return valid JSON only.",
                temperature=0.2,
            )
            row: dict[str, Any] = {
                "trade_id": str(closed_trade.get("trade_id") or "") or None,
                "symbol": symbol,
                "asset_class": "CRYPTO" if asset_class == "CRYPTO" else "US",
                "strategy": strategy,
                "regime": closed_trade.get("regime"),
                "outcome": outcome,
                "pnl_r": pnl_r,
                "pnl_usd": pnl_usd,
                "mistake_category": res.data.mistake_category,
                "lesson_summary": res.data.lesson_summary.strip(),
                "tags": [str(t).strip().lower() for t in res.data.tags[:4] if str(t).strip()],
                "model_used": res.telemetry.model_used,
            }
            if self._db is not None:
                try:
                    self._db.table("kairo_agent_memory").insert(row).execute()
                except Exception as db_exc:
                    logger.warning(
                        "Reflective memory DB insert skipped for %s (%s).",
                        symbol,
                        db_exc,
                    )
            return row
        except (GeminiRouterError, Exception) as exc:
            logger.warning(
                "Reflective memory generation skipped for %s (%s).",
                symbol,
                exc,
            )
            return None

    def record_post_mortem_lesson(
        self,
        closed_trade: dict[str, Any],
        *,
        open_trade: dict[str, Any] | None = None,
        candles: list[dict[str, Any]] | None = None,
        current_regime: str | None = None,
        ledger_tier: Literal["OPERATOR", "SHADOW_CORE", "SHADOW_LAB"] = "OPERATOR",
        sleeve_code: str | None = None,
        scan_llm_counter: dict[str, int] | None = None,
    ) -> dict[str, Any]:
        """2-stage post-mortem: Stage 1 deterministic forensics always persists; Stage 2 bounded Tier-1 LLM enriches."""
        open_ev = dict(open_trade or {})
        symbol = str(closed_trade.get("symbol") or open_ev.get("symbol") or "UNKNOWN").upper().strip()
        asset_class = str(closed_trade.get("asset_class") or open_ev.get("asset_class") or "US").upper().strip()
        asset_norm = "CRYPTO" if asset_class == "CRYPTO" else "US"
        strategy = str(
            sleeve_code
            or closed_trade.get("sleeve_code")
            or closed_trade.get("strategy_name")
            or closed_trade.get("strategy")
            or open_ev.get("sleeve_code")
            or open_ev.get("strategy_name")
            or "EMA_PULLBACK"
        )
        side = str(closed_trade.get("side") or open_ev.get("side") or "LONG").upper().strip()
        outcome = str(closed_trade.get("exit_reason") or closed_trade.get("outcome") or "CLOSED")
        entry_price = float(open_ev.get("price") or closed_trade.get("entry_price") or closed_trade.get("price") or 0.0)
        exit_price = float(closed_trade.get("price") or closed_trade.get("exit_price") or entry_price)
        initial_sl = float(
            closed_trade.get("initial_stop_loss")
            or open_ev.get("initial_stop_loss")
            or closed_trade.get("stop_loss")
            or open_ev.get("stop_loss")
            or 0.0
        )
        target_price = closed_trade.get("target_price") or open_ev.get("target_price")
        realized_r = float(closed_trade.get("realized_r") or 0.0)
        realized_pnl = float(closed_trade.get("realized_pnl") or 0.0)
        entry_context = (
            open_ev.get("entry_context")
            if isinstance(open_ev.get("entry_context"), dict)
            else (
                closed_trade.get("entry_context")
                if isinstance(closed_trade.get("entry_context"), dict)
                else {}
            )
        )

        # Stage 1: Deterministic Forensics (0 LLM calls, always runs & persists)
        pm = analyze_closed_trade_forensics(
            symbol=symbol,
            asset_class=asset_norm,
            side=side,
            strategy=strategy,
            entry_price=entry_price,
            exit_price=exit_price,
            initial_stop_loss=initial_sl,
            target_price=float(target_price) if target_price is not None else None,
            exit_reason=outcome,
            realized_r=realized_r,
            realized_pnl=realized_pnl,
            opened_at=str(open_ev.get("created_at") or "") or None,
            closed_at=str(closed_trade.get("closed_at") or closed_trade.get("created_at") or "") or None,
            candles=candles,
            entry_context=entry_context,
            current_regime=current_regime,
            breakeven_armed=bool(
                closed_trade.get("breakeven_armed") or open_ev.get("breakeven_armed")
            ),
        )

        row: dict[str, Any] = {
            "trade_id": str(closed_trade.get("trade_id") or open_ev.get("trade_id") or "") or None,
            "symbol": symbol,
            "asset_class": asset_norm,
            "strategy": strategy,
            "regime": pm.regime_at_exit,
            "outcome": outcome,
            "pnl_r": realized_r,
            "pnl_usd": realized_pnl,
            "mistake_category": pm.mistake_category,
            "lesson_summary": pm.lesson_summary,
            "tags": pm.tags[:4],
            "model_used": "deterministic-v081",
            "ledger_tier": ledger_tier,
            "sleeve_code": sleeve_code or strategy,
            "rule_source": "DETERMINISTIC",
            "mfe_r": pm.mfe_r,
            "mae_r": pm.mae_r,
            "hold_hours": pm.hold_hours,
            "forensics": pm.forensics,
        }

        persisted_id: str | None = None
        if self._db is not None:
            try:
                ins = self._db.table("kairo_agent_memory").insert(row).execute()
                if ins.data and isinstance(ins.data, list):
                    persisted_id = str(ins.data[0].get("id") or "") or None
            except Exception as db_exc:
                logger.warning("Post-mortem DB insert skipped for %s (%s).", symbol, db_exc)

        # Stage 2: Bounded Tier-1 LLM synthesis (fail-open, <=10/day, <=3/scan, >=10s Gemini deadline)
        llm_eligible = (
            self._settings.enable_reflective_memory
            and (
                ledger_tier in ("OPERATOR", "SHADOW_CORE")
                or (ledger_tier == "SHADOW_LAB" and realized_r <= -0.95)
            )
            and (self._router is not None or bool(self._settings.resolved_llm_api_key))
        )
        if llm_eligible:
            if not _consume_post_mortem_llm_slot(
                daily_cap=self._settings.post_mortem_llm_daily_cap,
                per_scan_cap=self._settings.post_mortem_llm_per_scan_cap,
                scan_llm_counter=scan_llm_counter,
            ):
                logger.info(
                    "Post-mortem Stage 2 LLM cap reached [symbol=%s tier=%s sleeve=%s daily_cap=%d per_scan_cap=%d]; keeping Stage 1 DETERMINISTIC.",
                    symbol,
                    ledger_tier,
                    strategy,
                    self._settings.post_mortem_llm_daily_cap,
                    self._settings.post_mortem_llm_per_scan_cap,
                )
            else:
                effective_timeout = max(
                    10.0,
                    min(
                        float(self._settings.gemini_request_timeout_sec),
                        float(self._settings.post_mortem_llm_timeout_sec),
                    ),
                )
                try:
                    router = self._router
                    if router is None:
                        capped_settings = self._settings.model_copy(
                            update={"gemini_request_timeout_sec": effective_timeout}
                        )
                        router = GeminiModelRouter(settings=capped_settings)
                    prompt = (
                        f"You are Sub-Agent 08-B (Reflective Memory Coach) for Kairo.\n"
                        f"Refine this deterministic trade post-mortem into a crisp 1-2 sentence actionable rule.\n"
                        f"Deterministic Forensics:\n{json.dumps(pm.forensics, default=str, indent=2)}\n"
                        f"Initial Classification: {pm.mistake_category}\n"
                        f"Initial Summary: {pm.lesson_summary}"
                    )
                    res = router.generate_structured(
                        Tier.WORKER,
                        prompt,
                        TradeLessonOutput,
                        system_instruction="You are a quantitative trading post-mortem coach. Return valid JSON only.",
                        temperature=0.2,
                    )
                    refined_summary = res.data.lesson_summary.strip()
                    if refined_summary:
                        row["lesson_summary"] = refined_summary
                        row["rule_source"] = "LLM_TIER1"
                        row["model_used"] = res.telemetry.model_used
                        if self._db is not None and persisted_id:
                            try:
                                self._db.table("kairo_agent_memory").update(
                                    {
                                        "lesson_summary": refined_summary,
                                        "rule_source": "LLM_TIER1",
                                        "model_used": res.telemetry.model_used,
                                    }
                                ).eq("id", persisted_id).execute()
                            except Exception as upd_exc:
                                logger.warning("Post-mortem Stage 2 DB update skipped (%s).", upd_exc)
                except (GeminiRouterError, Exception) as exc:
                    logger.warning(
                        "Post-mortem Stage 2 LLM failed [symbol=%s tier=%s sleeve=%s error_type=%s timeout_sec=%.1f]: %s; keeping Stage 1 DETERMINISTIC.",
                        symbol,
                        ledger_tier,
                        strategy,
                        type(exc).__name__,
                        effective_timeout,
                        exc,
                    )

        return row

    def fetch_relevant_lessons(
        self,
        symbol: str,
        strategy: str | None = None,
        limit: int = 5,
        *,
        allowed_tiers: Sequence[str] = ("OPERATOR", "SHADOW_CORE"),
    ) -> list[str]:
        """Fetch recent lessons from kairo_agent_memory, prioritizing symbol/strategy matches."""
        if self._db is None or not self._settings.enable_reflective_memory or limit <= 0:
            return []

        sym_upper = symbol.upper().strip()
        strat_upper = (strategy or "").upper().strip()
        allowed_set = {str(t).upper().strip() for t in allowed_tiers if str(t).strip()}

        try:
            resp = (
                self._db.table("kairo_agent_memory")
                .select("*")
                .order("created_at", desc=True)
                .limit(max(limit * 6, 30))
                .execute()
            )
            rows = [dict(r) for r in (resp.data or [])]
        except Exception as exc:
            logger.warning("Reflective memory fetch skipped (%s).", exc)
            return []

        if allowed_set:
            rows = [
                r
                for r in rows
                if str(r.get("ledger_tier") or "OPERATOR").upper().strip() in allowed_set
            ]

        if not rows:
            return []

        def _priority(row: dict[str, Any]) -> tuple[int, str]:
            r_sym = str(row.get("symbol") or "").upper().strip()
            r_strat = str(row.get("strategy") or "").upper().strip()
            score = 0
            if r_sym == sym_upper:
                score += 2
            if strat_upper and r_strat == strat_upper:
                score += 1
            return (score, str(row.get("created_at") or ""))

        rows.sort(key=_priority, reverse=True)
        formatted: list[str] = []
        for row in rows[:limit]:
            outcome = str(row.get("outcome") or "CLOSED").strip()
            pnl_r = row.get("pnl_r")
            r_str = f" {float(pnl_r):+.2f}R" if isinstance(pnl_r, (int, float)) else ""
            r_sym = str(row.get("symbol") or sym_upper).upper().strip()
            cat = str(row.get("mistake_category") or "NONE").strip()
            summary = str(row.get("lesson_summary") or "").strip()
            if summary:
                formatted.append(f"[{outcome}{r_str} | {r_sym} | {cat}] {summary}")
        return formatted
