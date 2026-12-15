from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings, get_settings
from app.main import app
from app.routers import jobs as jobs_module
from app.services.gemini_router import (
    GeminiCallTelemetry,
    GeminiConfigError,
    GeminiQuotaExhaustedError,
    StructuredGenerationResult,
    Tier,
)
from app.services.investment_committee import (
    AdvocateBrief,
    CommitteeEvaluationResult,
    InvestmentCommitteeService,
    JudgeVerdict,
)


class _StubRouter:
    def __init__(
        self,
        *,
        verdict: str = "APPROVE",
        size_multiplier: float = 1.0,
        raise_on_judge: Exception | None = None,
    ) -> None:
        self.verdict = verdict
        self.size_multiplier = size_multiplier
        self.raise_on_judge = raise_on_judge
        self.prompts: list[tuple[Tier, str]] = []

    def generate_structured(
        self,
        tier: Tier,
        prompt: str,
        response_schema: type[Any],
        **_kwargs: Any,
    ) -> StructuredGenerationResult[Any]:
        self.prompts.append((tier, prompt))
        if tier == Tier.WORKER:
            stance = "BULL" if "Bull Advocate" in prompt else "BEAR"
            brief = AdvocateBrief(
                stance=stance,
                thesis=f"{stance} thesis for candidate.",
                key_points=[f"{stance} point 1", f"{stance} point 2"],
                invalidation_risk=f"{stance} invalidation.",
                conviction_score=80 if stance == "BULL" else 55,
            )
            return StructuredGenerationResult(
                data=brief,
                telemetry=GeminiCallTelemetry(
                    model_used="gemini-3.5-flash-lite",
                    tier=tier.value,
                    attempts=1,
                    latency_ms=12.0,
                    fallback_triggered=False,
                    error_chain=[],
                ),
            )

        if self.raise_on_judge is not None:
            raise self.raise_on_judge

        judge = JudgeVerdict(
            verdict=self.verdict,  # type: ignore[arg-type]
            size_multiplier=self.size_multiplier,
            confidence=85,
            key_deciding_factor="Risk-reward and regime alignment",
            rationale="Synthesized Bull and Bear briefs.",
            dissent_note="Monitor stop-loss.",
        )
        return StructuredGenerationResult(
            data=judge,
            telemetry=GeminiCallTelemetry(
                model_used="gemini-4-hydrogen",
                tier=tier.value,
                attempts=1,
                latency_ms=25.0,
                fallback_triggered=False,
                error_chain=[],
            ),
        )


def test_committee_approve_reduce_size_and_reject_verdicts() -> None:
    cfg = Settings(_env_file=None, committee_reduce_size_multiplier=0.5)  # type: ignore[call-arg]
    ctx = {"symbol": "NVDA", "rr_ratio": 2.5}

    svc_approve = InvestmentCommitteeService(
        router=_StubRouter(verdict="APPROVE", size_multiplier=0.8),  # type: ignore[arg-type]
        settings=cfg,
    )
    res_approve = svc_approve.evaluate_candidate(ctx)
    assert res_approve.verdict == "APPROVE"
    assert res_approve.size_multiplier == 1.0
    assert res_approve.degraded is False
    assert res_approve.telemetry["bull_model"] == "gemini-3.5-flash-lite"
    assert res_approve.telemetry["judge_model"] == "gemini-4-hydrogen"

    svc_reduce = InvestmentCommitteeService(
        router=_StubRouter(verdict="REDUCE_SIZE", size_multiplier=0.10),  # type: ignore[arg-type]
        settings=cfg,
    )
    res_reduce = svc_reduce.evaluate_candidate(ctx)
    assert res_reduce.verdict == "REDUCE_SIZE"
    assert res_reduce.size_multiplier == 0.25

    svc_reject = InvestmentCommitteeService(
        router=_StubRouter(verdict="REJECT", size_multiplier=0.9),  # type: ignore[arg-type]
        settings=cfg,
    )
    res_reject = svc_reject.evaluate_candidate(ctx)
    assert res_reject.verdict == "REJECT"
    assert res_reject.size_multiplier == 0.0


def test_committee_injects_memory_lessons_into_judge_prompt() -> None:
    router = _StubRouter(verdict="APPROVE", size_multiplier=1.0)
    svc = InvestmentCommitteeService(router=router)  # type: ignore[arg-type]
    lessons = ["Avoid chasing NVDA > 1.0 ATR above EMA20."]

    res = svc.evaluate_candidate({"symbol": "NVDA"}, memory_lessons=lessons)
    assert res.memory_lessons_used == lessons
    judge_prompts = [p for tier, p in router.prompts if tier == Tier.JUDGE]
    assert len(judge_prompts) == 1
    assert "Avoid chasing NVDA > 1.0 ATR above EMA20." in judge_prompts[0]


def test_committee_graceful_degradation_on_quota_and_config_error() -> None:
    svc_quota = InvestmentCommitteeService(
        router=_StubRouter(raise_on_judge=GeminiQuotaExhaustedError("429 exhausted")),  # type: ignore[arg-type]
    )
    res_quota = svc_quota.evaluate_candidate({"symbol": "AAPL"})
    assert res_quota.verdict == "APPROVE"
    assert res_quota.size_multiplier == 1.0
    assert res_quota.degraded is True
    assert "429 exhausted" in (res_quota.degraded_reason or "")

    svc_cfg = InvestmentCommitteeService(
        router=_StubRouter(raise_on_judge=GeminiConfigError("missing key")),  # type: ignore[arg-type]
    )
    res_cfg = svc_cfg.evaluate_candidate({"symbol": "MSFT"})
    assert res_cfg.verdict == "APPROVE"
    assert res_cfg.degraded is True
    assert "missing key" in (res_cfg.degraded_reason or "")


class _FakeTable:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def insert(self, row: dict[str, Any] | list[dict[str, Any]]) -> _FakeTable:
        if isinstance(row, list):
            self._rows.extend(row)
            self._last = row
        else:
            row.setdefault("id", f"fake-{len(self._rows) + 1}")
            self._rows.append(row)
            self._last = [row]
        return self

    def update(self, _row: dict[str, Any]) -> _FakeTable:
        self._last = []
        return self

    def select(self, *_args: Any, **_kwargs: Any) -> _FakeTable:
        self._last = list(self._rows)
        return self

    def eq(self, *_args: Any, **_kwargs: Any) -> _FakeTable:
        return self

    def order(self, *_args: Any, **_kwargs: Any) -> _FakeTable:
        return self

    def limit(self, *_args: Any, **_kwargs: Any) -> _FakeTable:
        return self

    def execute(self) -> Any:
        return type("_Resp", (), {"data": getattr(self, "_last", list(self._rows))})()


class _FakeDB:
    def __init__(self) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {
            "kairo_bot_runs": [],
            "kairo_bot_logs": [],
            "kairo_trade_picks": [],
            "kairo_risk_state": [],
            "kairo_paper_ledger": [],
            "kairo_proximity_radar": [],
        }

    def table(self, name: str) -> _FakeTable:
        return _FakeTable(self.tables.setdefault(name, []))


def test_jobs_scan_committee_reject_blocks_execution_and_persists_audit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_db = _FakeDB()
    monkeypatch.setattr(jobs_module, "get_supabase_admin", lambda: fake_db)
    monkeypatch.setattr(
        jobs_module,
        "fetch_benchmark_candles",
        lambda _m: jobs_module._generate_uptrend_pullback_candles(450.0, step_pct=0.005, pullback_bars=0),
    )
    valid_candles = jobs_module._generate_uptrend_pullback_candles(
        130.0, step_pct=0.005, pullback_bars=4
    )
    monkeypatch.setattr(jobs_module, "fetch_us_candles", lambda _s: valid_candles)
    monkeypatch.setattr(jobs_module, "fetch_news_headlines", lambda _s, _m, max_items=5: [])
    monkeypatch.setattr(jobs_module, "fetch_latest_price", lambda _s, _m: float(valid_candles[-1]["close"]))

    class _RejectCommittee:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        def evaluate_candidate(self, context: dict[str, Any], memory_lessons: list[str] | None = None) -> CommitteeEvaluationResult:
            return CommitteeEvaluationResult(
                symbol=str(context["symbol"]),
                verdict="REJECT",
                size_multiplier=0.0,
                degraded=False,
            )

    monkeypatch.setattr(jobs_module, "InvestmentCommitteeService", _RejectCommittee)

    line_calls: list[str] = []
    monkeypatch.setattr(
        jobs_module,
        "dispatch_pick_line_alert",
        lambda *_args, **_kwargs: line_calls.append("called") or {"status": "sent"},
    )

    client = TestClient(app)
    cron_secret = get_settings().cron_secret
    headers = {"X-Cron-Secret": cron_secret} if cron_secret else {}
    resp = client.post(
        "/jobs/scan",
        json={"market": "US", "demo_mode": False, "bypass_regime": True, "symbols": ["NVDA"]},
        headers=headers,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["picks_created"] == 0
    assert data["investment_committee"]["rejected"] == 1
    assert len(line_calls) == 0
    assert len(fake_db.tables["kairo_trade_picks"]) == 1
    assert fake_db.tables["kairo_trade_picks"][0]["status"] == "committee_rejected"


def test_jobs_scan_demo_mode_bypasses_live_committee(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(jobs_module, "get_supabase_admin", lambda: None)

    def _boom(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("Live committee should not be called in demo_mode")

    monkeypatch.setattr(InvestmentCommitteeService, "evaluate_candidate", _boom)

    client = TestClient(app)
    cron_secret = get_settings().cron_secret
    headers = {"X-Cron-Secret": cron_secret} if cron_secret else {}
    resp = client.post("/jobs/scan", json={"market": "US", "demo_mode": True}, headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["demo_mode"] is True
    assert data["picks_created"] >= 1
    first_pick = data["picks"][0]
    assert first_pick["catalyst_report"]["investment_committee"]["verdict"] == "APPROVE"


def test_jobs_scan_committee_max_evals_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_db = _FakeDB()
    monkeypatch.setattr(jobs_module, "get_supabase_admin", lambda: fake_db)
    valid_candles = jobs_module._generate_uptrend_pullback_candles(
        130.0, step_pct=0.005, pullback_bars=4
    )
    monkeypatch.setattr(jobs_module, "fetch_us_candles", lambda _s: valid_candles)
    monkeypatch.setattr(jobs_module, "fetch_news_headlines", lambda _s, _m, max_items=5: [])
    monkeypatch.setattr(jobs_module, "fetch_latest_price", lambda _s, _m: float(valid_candles[-1]["close"]))

    base_cfg = get_settings()
    capped_cfg = base_cfg.model_copy(update={"committee_max_evals_per_scan": 1})
    monkeypatch.setattr(jobs_module, "get_settings", lambda: capped_cfg)

    eval_calls: list[str] = []

    class _CountingCommittee:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        def evaluate_candidate(
            self, context: dict[str, Any], memory_lessons: list[str] | None = None
        ) -> CommitteeEvaluationResult:
            sym = str(context["symbol"])
            eval_calls.append(sym)
            return CommitteeEvaluationResult(
                symbol=sym,
                verdict="APPROVE",
                size_multiplier=1.0,
                degraded=False,
            )

        def build_degraded_evaluation(
            self, symbol: str, reason: str, memory_lessons: list[str] | None = None
        ) -> CommitteeEvaluationResult:
            return CommitteeEvaluationResult(
                symbol=symbol,
                verdict="APPROVE",
                size_multiplier=1.0,
                degraded=True,
                degraded_reason=reason,
            )

    monkeypatch.setattr(jobs_module, "InvestmentCommitteeService", _CountingCommittee)
    monkeypatch.setattr(
        jobs_module,
        "dispatch_pick_line_alert",
        lambda *_args, **_kwargs: {"status": "dry_run"},
    )

    client = TestClient(app)
    headers = {"X-Cron-Secret": capped_cfg.cron_secret} if capped_cfg.cron_secret else {}
    resp = client.post(
        "/jobs/scan",
        json={"market": "US", "demo_mode": False, "bypass_regime": True, "symbols": ["NVDA", "MSFT"]},
        headers=headers,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert len(eval_calls) == 1
    assert data["investment_committee"]["evaluated"] == 1
    assert data["investment_committee"]["degraded"] == 1
    assert data["picks_created"] == 2
    second_ic = data["picks"][1]["catalyst_report"]["investment_committee"]
    assert second_ic["degraded"] is True
    assert second_ic["degraded_reason"] == "max_evals_per_scan_reached"
