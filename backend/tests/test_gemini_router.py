from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from pydantic import BaseModel
import pytest

from app.core.config import Settings
from app.services.gemini_router import (
    GeminiConfigError,
    GeminiModelRouter,
    GeminiQuotaExhaustedError,
    Tier,
)


class _SampleVerdict(BaseModel):
    decision: str
    confidence: float


@dataclass
class _FakeResponse:
    text: str = ""
    parsed: Any = None


class _FakeModelsNamespace:
    def __init__(self, handler: Callable[[str, Any, Any], _FakeResponse]) -> None:
        self._handler = handler
        self.calls: list[str] = []

    def generate_content(self, *, model: str, contents: Any, config: Any) -> _FakeResponse:
        self.calls.append(model)
        return self._handler(model, contents, config)


class _FakeGenAIClient:
    def __init__(self, handler: Callable[[str, Any, Any], _FakeResponse]) -> None:
        self.models = _FakeModelsNamespace(handler)


class _FakeAPIError(RuntimeError):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def test_tier1_and_tier2_structured_output_primary_success() -> None:
    cfg = Settings(_env_file=None, gemini_api_key="test-key")  # type: ignore[call-arg]

    def _handler(model: str, _contents: Any, _config: Any) -> _FakeResponse:
        if model == "gemini-3.5-flash-lite":
            return _FakeResponse(
                text='{"decision": "BULL", "confidence": 0.82}',
                parsed=_SampleVerdict(decision="BULL", confidence=0.82),
            )
        if model == "gemini-4-hydrogen":
            return _FakeResponse(
                text='{"decision": "APPROVE", "confidence": 0.91}',
                parsed=None,
            )
        raise AssertionError(f"Unexpected model {model}")

    fake_client = _FakeGenAIClient(_handler)
    router = GeminiModelRouter(settings=cfg, client=fake_client)

    res1 = router.generate_structured(Tier.WORKER, "Analyze catalyst", _SampleVerdict)
    assert res1.data.decision == "BULL"
    assert res1.data.confidence == 0.82
    assert res1.telemetry.model_used == "gemini-3.5-flash-lite"
    assert res1.telemetry.tier == Tier.WORKER.value
    assert res1.telemetry.attempts == 1
    assert res1.telemetry.fallback_triggered is False
    assert res1.telemetry.latency_ms >= 0.0

    res2 = router.generate_structured(Tier.JUDGE, "Final verdict", _SampleVerdict)
    assert res2.data.decision == "APPROVE"
    assert res2.data.confidence == 0.91
    assert res2.telemetry.model_used == "gemini-4-hydrogen"
    assert res2.telemetry.tier == Tier.JUDGE.value
    assert res2.telemetry.fallback_triggered is False

    snap = router.get_usage_snapshot()
    assert snap["tier_counts"][Tier.WORKER.value] == 1
    assert snap["tier_counts"][Tier.JUDGE.value] == 1


def test_plain_text_generation_and_fallback_on_429_503_404() -> None:
    cfg = Settings(_env_file=None, gemini_api_key="test-key")  # type: ignore[call-arg]

    def _handler(model: str, _contents: Any, _config: Any) -> _FakeResponse:
        if model == "gemini-4-hydrogen":
            raise _FakeAPIError(429, "RESOURCE_EXHAUSTED")
        if model == "gemini-3.8-flash":
            raise _FakeAPIError(503, "Service Unavailable")
        if model == "gemini-3.6-flash":
            return _FakeResponse(text="Judge fallback text")
        if model == "gemini-3.5-flash-lite":
            raise _FakeAPIError(404, "Model not found")
        if model == "gemini-3.1-flash-lite":
            return _FakeResponse(text="Worker fallback text")
        raise AssertionError(f"Unexpected model {model}")

    fake_client = _FakeGenAIClient(_handler)
    router = GeminiModelRouter(settings=cfg, client=fake_client)

    res_judge = router.generate_text(Tier.JUDGE, "Judge prompt")
    assert res_judge.text == "Judge fallback text"
    assert res_judge.telemetry.model_used == "gemini-3.6-flash"
    assert res_judge.telemetry.attempts == 3
    assert res_judge.telemetry.fallback_triggered is True
    assert len(res_judge.telemetry.error_chain) == 2

    res_worker = router.generate_text(Tier.WORKER, "Worker prompt")
    assert res_worker.text == "Worker fallback text"
    assert res_worker.telemetry.model_used == "gemini-3.1-flash-lite"
    assert res_worker.telemetry.attempts == 2
    assert res_worker.telemetry.fallback_triggered is True


def test_cooldown_skips_rate_limited_model_until_expiry() -> None:
    now = {"t": 100.0}
    cfg = Settings(
        _env_file=None,  # type: ignore[call-arg]
        gemini_api_key="test-key",
        gemini_cooldown_seconds=60.0,
    )

    def _handler(model: str, _contents: Any, _config: Any) -> _FakeResponse:
        if model == "gemini-3.5-flash-lite" and now["t"] < 150.0:
            raise _FakeAPIError(429, "Rate limit exceeded")
        return _FakeResponse(text=f"ok:{model}")

    fake_client = _FakeGenAIClient(_handler)
    router = GeminiModelRouter(settings=cfg, client=fake_client, clock=lambda: now["t"])

    first = router.generate_text(Tier.WORKER, "call 1")
    assert first.telemetry.model_used == "gemini-3.1-flash-lite"
    assert fake_client.models.calls == ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]

    now["t"] = 120.0
    second = router.generate_text(Tier.WORKER, "call 2")
    assert second.telemetry.model_used == "gemini-3.1-flash-lite"
    assert fake_client.models.calls == [
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
        "gemini-3.1-flash-lite",
    ]
    assert "cooldown" in second.telemetry.error_chain[0]

    now["t"] = 165.0
    third = router.generate_text(Tier.WORKER, "call 3")
    assert third.telemetry.model_used == "gemini-3.5-flash-lite"


def test_strict_tier_isolation_tier1_never_calls_tier2() -> None:
    cfg = Settings(_env_file=None, gemini_api_key="test-key")  # type: ignore[call-arg]

    def _handler(_model: str, _contents: Any, _config: Any) -> _FakeResponse:
        raise _FakeAPIError(429, "RESOURCE_EXHAUSTED")

    fake_client = _FakeGenAIClient(_handler)
    router = GeminiModelRouter(settings=cfg, client=fake_client)

    with pytest.raises(GeminiQuotaExhaustedError):
        router.generate_text(Tier.WORKER, "Worker task")

    assert fake_client.models.calls == ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
    assert "gemini-4-hydrogen" not in fake_client.models.calls


def test_tier2_optional_emergency_fallback_to_tier1() -> None:
    cfg = Settings(_env_file=None, gemini_api_key="test-key")  # type: ignore[call-arg]

    def _handler(model: str, _contents: Any, _config: Any) -> _FakeResponse:
        if model in ("gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.6-flash"):
            raise _FakeAPIError(429, "RESOURCE_EXHAUSTED")
        return _FakeResponse(text=f"emergency:{model}")

    fake_client = _FakeGenAIClient(_handler)
    router = GeminiModelRouter(settings=cfg, client=fake_client)

    with pytest.raises(GeminiQuotaExhaustedError):
        router.generate_text(Tier.JUDGE, "Judge strict")

    res = router.generate_text(
        Tier.JUDGE,
        "Judge emergency",
        allow_tier1_emergency_fallback=True,
    )
    assert res.text == "emergency:gemini-3.5-flash-lite"
    assert res.telemetry.fallback_triggered is True


def test_daily_budget_guard_and_utc_rollover() -> None:
    day = {"d": "2026-12-15"}
    cfg = Settings(
        _env_file=None,  # type: ignore[call-arg]
        gemini_api_key="test-key",
        gemini_tier2_daily_budget=2,
    )
    fake_client = _FakeGenAIClient(lambda model, _c, _cfg: _FakeResponse(text=f"ok:{model}"))
    router = GeminiModelRouter(settings=cfg, client=fake_client, utc_date_fn=lambda: day["d"])

    assert router.generate_text(Tier.JUDGE, "1").text == "ok:gemini-4-hydrogen"
    assert router.generate_text(Tier.JUDGE, "2").text == "ok:gemini-4-hydrogen"

    with pytest.raises(GeminiQuotaExhaustedError):
        router.generate_text(Tier.JUDGE, "3")

    day["d"] = "2026-12-16"
    assert router.generate_text(Tier.JUDGE, "4").text == "ok:gemini-4-hydrogen"


def test_missing_api_key_raises_config_error_without_import_crash() -> None:
    cfg = Settings(_env_file=None, gemini_api_key="", llm_api_key="")  # type: ignore[call-arg]
    router = GeminiModelRouter(settings=cfg)

    with pytest.raises(GeminiConfigError):
        router.generate_text(Tier.WORKER, "hello")

    with pytest.raises(GeminiConfigError):
        router.generate_structured(Tier.JUDGE, "hello", _SampleVerdict)


def test_tier2_proactive_rpm_cap_routes_to_38_flash() -> None:
    now = {"t": 100.0}
    cfg = Settings(
        _env_file=None,  # type: ignore[call-arg]
        gemini_api_key="test-key",
        gemini_tier2_per_model_rpm_cap=4,
    )
    fake_client = _FakeGenAIClient(lambda model, _c, _cfg: _FakeResponse(text=f"ok:{model}"))
    router = GeminiModelRouter(settings=cfg, client=fake_client, clock=lambda: now["t"])

    for _ in range(4):
        res = router.generate_text(Tier.JUDGE, "judge")
        assert res.telemetry.model_used == "gemini-4-hydrogen"

    fifth = router.generate_text(Tier.JUDGE, "judge-5")
    assert fifth.telemetry.model_used == "gemini-3.8-flash"
    assert fifth.telemetry.fallback_triggered is True


def test_tier2_proactive_daily_cap_routes_to_38_flash() -> None:
    now = {"t": 100.0}
    cfg = Settings(
        _env_file=None,  # type: ignore[call-arg]
        gemini_api_key="test-key",
        gemini_tier2_per_model_rpm_cap=10,
        gemini_tier2_per_model_daily_cap=18,
    )
    fake_client = _FakeGenAIClient(lambda model, _c, _cfg: _FakeResponse(text=f"ok:{model}"))
    router = GeminiModelRouter(settings=cfg, client=fake_client, clock=lambda: now["t"])

    for _ in range(18):
        now["t"] += 70.0
        res = router.generate_text(Tier.JUDGE, "judge")
        assert res.telemetry.model_used == "gemini-4-hydrogen"

    now["t"] += 70.0
    nineteenth = router.generate_text(Tier.JUDGE, "judge-19")
    assert nineteenth.telemetry.model_used == "gemini-3.8-flash"
    assert nineteenth.telemetry.fallback_triggered is True


def test_tier2_daily_429_cooldown_persists_until_utc_rollover() -> None:
    now = {"t": 100.0}
    day = {"d": "2026-12-15"}
    cfg = Settings(_env_file=None, gemini_api_key="test-key")  # type: ignore[call-arg]

    def _handler(model: str, _c: Any, _cfg: Any) -> _FakeResponse:
        if model == "gemini-4-hydrogen" and day["d"] == "2026-12-15":
            raise _FakeAPIError(429, "Quota exceeded for metric: GenerateRequestsPerDay")
        return _FakeResponse(text=f"ok:{model}")

    fake_client = _FakeGenAIClient(_handler)
    router = GeminiModelRouter(
        settings=cfg,
        client=fake_client,
        clock=lambda: now["t"],
        utc_date_fn=lambda: day["d"],
    )

    first = router.generate_text(Tier.JUDGE, "1")
    assert first.telemetry.model_used == "gemini-3.8-flash"

    now["t"] += 120.0
    second = router.generate_text(Tier.JUDGE, "2")
    assert second.telemetry.model_used == "gemini-3.8-flash"
    assert "daily quota exhausted" in second.telemetry.error_chain[0]

    day["d"] = "2026-12-16"
    third = router.generate_text(Tier.JUDGE, "3")
    assert third.telemetry.model_used == "gemini-4-hydrogen"
