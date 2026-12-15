from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import logging
import time
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.services.gemini_router import (
    GeminiModelRouter,
    GeminiRouterError,
    Tier,
)

logger = logging.getLogger(__name__)


class AdvocateBrief(BaseModel):
    stance: Literal["BULL", "BEAR"]
    thesis: str
    key_points: list[str]
    invalidation_risk: str
    conviction_score: int = Field(ge=1, le=100)


class JudgeVerdict(BaseModel):
    verdict: Literal["APPROVE", "REDUCE_SIZE", "REJECT"]
    size_multiplier: float = Field(ge=0.0, le=1.0)
    confidence: int = Field(ge=1, le=100)
    key_deciding_factor: str
    rationale: str
    dissent_note: str


class CommitteeEvaluationResult(BaseModel):
    symbol: str
    verdict: Literal["APPROVE", "REDUCE_SIZE", "REJECT"]
    size_multiplier: float
    bull_brief: AdvocateBrief | None = None
    bear_brief: AdvocateBrief | None = None
    judge_verdict: JudgeVerdict | None = None
    memory_lessons_used: list[str] = Field(default_factory=list)
    degraded: bool = False
    degraded_reason: str | None = None
    telemetry: dict[str, Any] = Field(default_factory=dict)


class InvestmentCommitteeService:
    """Agent #07 Investment Committee: Bull/Bear Tier 1 debate + Tier 2 Portfolio Judge."""

    def __init__(
        self,
        *,
        router: GeminiModelRouter | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._router = router

    def _get_router(self) -> GeminiModelRouter:
        if self._router is None:
            self._router = GeminiModelRouter(settings=self._settings)
        return self._router

    def _normalize_size_multiplier(
        self,
        verdict: Literal["APPROVE", "REDUCE_SIZE", "REJECT"],
        raw_multiplier: float,
    ) -> float:
        if verdict == "REJECT":
            return 0.0
        if verdict == "APPROVE":
            return 1.0
        try:
            val = float(raw_multiplier)
        except (TypeError, ValueError):
            val = float(self._settings.committee_reduce_size_multiplier)
        if val <= 0.0 or val >= 1.0:
            val = float(self._settings.committee_reduce_size_multiplier)
        return round(max(0.25, min(0.75, val)), 2)

    def build_demo_evaluation(
        self,
        symbol: str,
        context: dict[str, Any],
        memory_lessons: list[str] | None = None,
    ) -> CommitteeEvaluationResult:
        """Deterministic zero-network committee evaluation for demo_mode=True."""
        lessons = list(memory_lessons or [])
        rr = context.get("rr_ratio", 2.5)
        bull = AdvocateBrief(
            stance="BULL",
            thesis=f"{symbol} presents a clean trend pullback with {rr}:1 planned R:R.",
            key_points=[
                "Price structure aligned with macro regime",
                "Risk-reward satisfies minimum 2.0:1 threshold",
            ],
            invalidation_risk="Break below planned stop-loss invalidates setup.",
            conviction_score=82,
        )
        bear = AdvocateBrief(
            stance="BEAR",
            thesis=f"{symbol} remains exposed to broader market volatility around entry.",
            key_points=[
                "Synthetic demo fixture; live orderbook liquidity not tested",
                "Monitor gap risk at market open",
            ],
            invalidation_risk="Sharp reversal through EMA support.",
            conviction_score=44,
        )
        judge = JudgeVerdict(
            verdict="APPROVE",
            size_multiplier=1.0,
            confidence=84,
            key_deciding_factor="Favorable R:R and aligned trend structure.",
            rationale="Bull thesis outweighs Bear concerns in synthetic demo validation.",
            dissent_note="Monitor stop-loss discipline on entry.",
        )
        return CommitteeEvaluationResult(
            symbol=symbol,
            verdict="APPROVE",
            size_multiplier=1.0,
            bull_brief=bull,
            bear_brief=bear,
            judge_verdict=judge,
            memory_lessons_used=lessons,
            degraded=False,
            degraded_reason=None,
            telemetry={
                "bull_model": "demo-fixture",
                "bear_model": "demo-fixture",
                "judge_model": "demo-fixture",
                "total_latency_ms": 0.0,
                "fallback_triggered": False,
            },
        )

    def build_degraded_evaluation(
        self,
        symbol: str,
        reason: str,
        memory_lessons: list[str] | None = None,
    ) -> CommitteeEvaluationResult:
        """Graceful pass-through when committee is disabled, capped, or quota-exhausted."""
        return CommitteeEvaluationResult(
            symbol=symbol,
            verdict="APPROVE",
            size_multiplier=1.0,
            bull_brief=None,
            bear_brief=None,
            judge_verdict=None,
            memory_lessons_used=list(memory_lessons or []),
            degraded=True,
            degraded_reason=reason,
            telemetry={
                "bull_model": None,
                "bear_model": None,
                "judge_model": None,
                "total_latency_ms": 0.0,
                "fallback_triggered": False,
            },
        )

    def evaluate_candidate(
        self,
        context: dict[str, Any],
        memory_lessons: list[str] | None = None,
    ) -> CommitteeEvaluationResult:
        """Run Bull/Bear Tier 1 debate and Tier 2 Portfolio Judge synthesis."""
        started = time.monotonic()
        symbol = str(context.get("symbol") or "UNKNOWN").upper().strip()
        lessons = [str(item).strip() for item in (memory_lessons or []) if str(item).strip()]
        router = self._get_router()

        context_json = json.dumps(context, default=str, indent=2)
        bull_prompt = (
            f"You are Sub-Agent 07-A (Bull Advocate) for {symbol}.\n"
            "Argue the strongest objective case FOR taking this trade based on the setup, R:R, ML Oracle edge, and catalyst.\n"
            "Set stance='BULL'. Provide 2-4 crisp key_points, a 1-2 sentence thesis, invalidation_risk, and conviction_score (1-100).\n\n"
            f"Candidate Context:\n{context_json}"
        )
        bear_prompt = (
            f"You are Sub-Agent 07-B (Bear Devil's Advocate) for {symbol}.\n"
            "Actively stress-test and attack this trade setup. Flag trap risks, weak liquidity/momentum, macro/catalyst risks, or overextension.\n"
            "Set stance='BEAR'. Provide 2-4 crisp key_points, a 1-2 sentence thesis, invalidation_risk, and conviction_score (1-100).\n\n"
            f"Candidate Context:\n{context_json}"
        )

        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                bull_fut = pool.submit(
                    router.generate_structured,
                    Tier.WORKER,
                    bull_prompt,
                    AdvocateBrief,
                    system_instruction="You are a disciplined quantitative Bull Advocate. Return valid JSON only.",
                    temperature=0.2,
                )
                bear_fut = pool.submit(
                    router.generate_structured,
                    Tier.WORKER,
                    bear_prompt,
                    AdvocateBrief,
                    system_instruction="You are a skeptical quantitative Bear Devil's Advocate. Return valid JSON only.",
                    temperature=0.2,
                )
                bull_res = bull_fut.result()
                bear_res = bear_fut.result()

            lessons_block = (
                "\n".join(f"- {lesson}" for lesson in lessons)
                if lessons
                else "None recorded."
            )
            judge_prompt = (
                f"You are the Chair (Portfolio Judge) for {symbol}.\n"
                "Synthesize the candidate setup, Bull Advocate brief, Bear Devil's Advocate brief, and past lessons.\n"
                "Issue a binding verdict: APPROVE (size_multiplier=1.0), REDUCE_SIZE (size_multiplier 0.25-0.75), or REJECT (size_multiplier=0.0).\n\n"
                f"Candidate Context:\n{context_json}\n\n"
                f"Bull Advocate Brief:\n{bull_res.data.model_dump_json(indent=2)}\n\n"
                f"Bear Devil's Advocate Brief:\n{bear_res.data.model_dump_json(indent=2)}\n\n"
                f"Reflective Memory Lessons:\n{lessons_block}"
            )
            judge_res = router.generate_structured(
                Tier.JUDGE,
                judge_prompt,
                JudgeVerdict,
                system_instruction="You are the final Portfolio Judge. Be decisive, concise, and risk-aware. Return valid JSON only.",
                temperature=0.15,
            )

            final_verdict = judge_res.data.verdict
            final_mult = self._normalize_size_multiplier(
                final_verdict, judge_res.data.size_multiplier
            )
            normalized_judge = judge_res.data.model_copy(
                update={"size_multiplier": final_mult}
            )
            total_ms = round((time.monotonic() - started) * 1000.0, 2)
            fallback_used = any(
                [
                    bull_res.telemetry.fallback_triggered,
                    bear_res.telemetry.fallback_triggered,
                    judge_res.telemetry.fallback_triggered,
                ]
            )

            return CommitteeEvaluationResult(
                symbol=symbol,
                verdict=final_verdict,
                size_multiplier=final_mult,
                bull_brief=bull_res.data,
                bear_brief=bear_res.data,
                judge_verdict=normalized_judge,
                memory_lessons_used=lessons,
                degraded=False,
                degraded_reason=None,
                telemetry={
                    "bull_model": bull_res.telemetry.model_used,
                    "bear_model": bear_res.telemetry.model_used,
                    "judge_model": judge_res.telemetry.model_used,
                    "total_latency_ms": total_ms,
                    "fallback_triggered": fallback_used,
                },
            )
        except (GeminiRouterError, Exception) as exc:
            logger.warning(
                "Investment Committee degraded for %s (%s); passing through at 1.0x.",
                symbol,
                exc,
            )
            return self.build_degraded_evaluation(symbol, str(exc), lessons)
