from __future__ import annotations

import json
import logging
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.services.gemini_router import (
    GeminiModelRouter,
    GeminiRouterError,
    Tier,
)

logger = logging.getLogger(__name__)


class TradeLessonOutput(BaseModel):
    mistake_category: Literal[
        "NONE",
        "GOOD_EXECUTION",
        "FAKEOUT",
        "REGIME_HEADWIND",
        "SQUEEZE_TRAP",
        "OVEREXTENDED",
        "CORRELATION_RISK",
        "TIME_DECAY",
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

    def fetch_relevant_lessons(
        self,
        symbol: str,
        strategy: str | None = None,
        limit: int = 5,
    ) -> list[str]:
        """Fetch recent lessons from kairo_agent_memory, prioritizing symbol/strategy matches."""
        if self._db is None or not self._settings.enable_reflective_memory or limit <= 0:
            return []

        sym_upper = symbol.upper().strip()
        strat_upper = (strategy or "").upper().strip()

        try:
            resp = (
                self._db.table("kairo_agent_memory")
                .select("*")
                .order("created_at", desc=True)
                .limit(max(limit * 4, 20))
                .execute()
            )
            rows = [dict(r) for r in (resp.data or [])]
        except Exception as exc:
            logger.warning("Reflective memory fetch skipped (%s).", exc)
            return []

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
