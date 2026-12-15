from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings, get_settings
from app.engine.portfolio_guard import OpenPositionRisk, evaluate_portfolio_guard
from app.main import app
from app.routers import jobs as jobs_module
from app.services.gemini_router import (
    GeminiCallTelemetry,
    GeminiQuotaExhaustedError,
    StructuredGenerationResult,
    Tier,
)
from app.services.investment_committee import CommitteeEvaluationResult
from app.services.reflective_coach import ReflectiveMemoryService, TradeLessonOutput


def test_portfolio_guard_approve_scale_and_reject_heat() -> None:
    open_pos = [OpenPositionRisk(symbol="AAPL", asset_class="US", risk_pct=1.0)]

    approved = evaluate_portfolio_guard(
        candidate_symbol="NVDA",
        candidate_asset_class="US",
        proposed_risk_pct=1.0,
        open_positions=open_pos,
        max_portfolio_heat_pct=3.5,
        min_viable_risk_pct=0.25,
    )
    assert approved.action == "APPROVE"
    assert approved.adjusted_risk_pct == 1.0
    assert approved.current_heat_pct == 1.0
    assert approved.projected_heat_pct == 2.0

    near_cap = [
        OpenPositionRisk(symbol="AAPL", asset_class="US", risk_pct=1.5),
        OpenPositionRisk(symbol="MSFT", asset_class="US", risk_pct=1.5),
    ]
    scaled = evaluate_portfolio_guard(
        candidate_symbol="NVDA",
        candidate_asset_class="US",
        proposed_risk_pct=1.0,
        open_positions=near_cap,
        max_portfolio_heat_pct=3.5,
        min_viable_risk_pct=0.25,
    )
    assert scaled.action == "SCALE_HEAT"
    assert scaled.adjusted_risk_pct == 0.5
    assert scaled.projected_heat_pct == 3.5

    full_cap = [
        OpenPositionRisk(symbol="AAPL", asset_class="US", risk_pct=1.7),
        OpenPositionRisk(symbol="MSFT", asset_class="US", risk_pct=1.6),
    ]
    rejected = evaluate_portfolio_guard(
        candidate_symbol="NVDA",
        candidate_asset_class="US",
        proposed_risk_pct=1.0,
        open_positions=full_cap,
        max_portfolio_heat_pct=3.5,
        min_viable_risk_pct=0.25,
    )
    assert rejected.action == "REJECT_HEAT"
    assert rejected.adjusted_risk_pct == 0.0


def test_portfolio_guard_correlation_rejection_and_cluster_fallback() -> None:
    base_series = [0.01 * ((i % 5) - 2) for i in range(15)]
    series_map = {
        "NVDA": base_series,
        "AMD": list(base_series),
        "AVGO": list(base_series),
    }
    open_pos = [
        OpenPositionRisk(symbol="AMD", asset_class="US", risk_pct=0.8),
        OpenPositionRisk(symbol="AVGO", asset_class="US", risk_pct=0.8),
    ]

    rejected_corr = evaluate_portfolio_guard(
        candidate_symbol="NVDA",
        candidate_asset_class="US",
        proposed_risk_pct=1.0,
        open_positions=open_pos,
        return_series_map=series_map,
        correlation_threshold=0.75,
        max_correlated_positions=2,
    )
    assert rejected_corr.action == "REJECT_CORRELATION"
    assert rejected_corr.adjusted_risk_pct == 0.0
    assert rejected_corr.correlated_symbols == ["AMD", "AVGO"]
    assert rejected_corr.max_corr is not None and rejected_corr.max_corr >= 0.99

    crypto_open = [
        OpenPositionRisk(symbol="BTCUSDT", asset_class="CRYPTO", risk_pct=0.8),
        OpenPositionRisk(symbol="ETHUSDT", asset_class="CRYPTO", risk_pct=0.8),
    ]
    rejected_cluster = evaluate_portfolio_guard(
        candidate_symbol="SOLUSDT",
        candidate_asset_class="CRYPTO",
        proposed_risk_pct=1.0,
        open_positions=crypto_open,
        return_series_map=None,
        max_correlated_positions=2,
    )
    assert rejected_cluster.action == "REJECT_CORRELATION"
    assert rejected_cluster.correlated_symbols == ["BTCUSDT", "ETHUSDT"]


class _FakeMemoryTable:
    def __init__(self, rows: list[dict[str, Any]], *, fail_all: bool = False) -> None:
        self._rows = rows
        self._fail_all = fail_all

    def insert(self, row: dict[str, Any] | list[dict[str, Any]]) -> _FakeMemoryTable:
        if self._fail_all:
            raise RuntimeError("relation kairo_agent_memory does not exist")
        if isinstance(row, list):
            self._rows.extend(row)
            self._last = row
        else:
            row.setdefault("id", f"mem-{len(self._rows) + 1}")
            row.setdefault("created_at", f"2026-12-15T10:{len(self._rows):02d}:00+00:00")
            self._rows.append(row)
            self._last = [row]
        return self

    def update(self, _row: dict[str, Any]) -> _FakeMemoryTable:
        self._last = []
        return self

    def eq(self, *_args: Any, **_kwargs: Any) -> _FakeMemoryTable:
        return self

    def select(self, *_args: Any, **_kwargs: Any) -> _FakeMemoryTable:
        if self._fail_all:
            raise RuntimeError("relation kairo_agent_memory does not exist")
        self._last = list(self._rows)
        return self

    def order(self, *_args: Any, **_kwargs: Any) -> _FakeMemoryTable:
        return self

    def limit(self, *_args: Any, **_kwargs: Any) -> _FakeMemoryTable:
        return self

    def execute(self) -> Any:
        return type("_Resp", (), {"data": getattr(self, "_last", list(self._rows))})()


class _FakeMemoryDB:
    def __init__(self, *, fail_memory_table: bool = False) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {
            "kairo_agent_memory": [],
            "kairo_bot_runs": [],
            "kairo_bot_logs": [],
            "kairo_trade_picks": [],
            "kairo_risk_state": [],
            "kairo_paper_ledger": [],
            "kairo_proximity_radar": [],
        }
        self._fail_memory_table = fail_memory_table

    def table(self, name: str) -> _FakeMemoryTable:
        return _FakeMemoryTable(
            self.tables.setdefault(name, []),
            fail_all=(self._fail_memory_table and name == "kairo_agent_memory"),
        )


class _StubMemoryRouter:
    def __init__(self, *, raise_quota: bool = False) -> None:
        self.raise_quota = raise_quota

    def generate_structured(
        self,
        tier: Tier,
        _prompt: str,
        _response_schema: type[Any],
        **_kwargs: Any,
    ) -> StructuredGenerationResult[TradeLessonOutput]:
        if self.raise_quota:
            raise GeminiQuotaExhaustedError("429 quota exhausted")
        out = TradeLessonOutput(
            mistake_category="FAKEOUT",
            lesson_summary="Avoid chasing extended breakouts when 4H RSI exceeds 70.",
            tags=["fakeout", "rsi"],
        )
        return StructuredGenerationResult(
            data=out,
            telemetry=GeminiCallTelemetry(
                model_used="gemini-3.5-flash-lite",
                tier=tier.value,
                attempts=1,
                latency_ms=10.0,
                fallback_triggered=False,
                error_chain=[],
            ),
        )


def test_reflective_memory_record_and_graceful_degradation() -> None:
    db = _FakeMemoryDB()
    svc = ReflectiveMemoryService(
        router=_StubMemoryRouter(),  # type: ignore[arg-type]
        db=db,
        settings=Settings(_env_file=None, enable_reflective_memory=True),  # type: ignore[call-arg]
    )
    saved = svc.record_closed_trade_lesson(
        {
            "trade_id": "tr-1",
            "symbol": "BTCUSDT",
            "asset_class": "CRYPTO",
            "strategy_name": "EMA_PULLBACK",
            "exit_reason": "SL_HIT",
            "realized_r": -1.0,
            "realized_pnl": -100.0,
        }
    )
    assert saved is not None
    assert len(db.tables["kairo_agent_memory"]) == 1
    assert db.tables["kairo_agent_memory"][0]["mistake_category"] == "FAKEOUT"

    lessons = svc.fetch_relevant_lessons("BTCUSDT", "EMA_PULLBACK", limit=5)
    assert len(lessons) == 1
    assert "BTCUSDT" in lessons[0]
    assert "FAKEOUT" in lessons[0]

    # Quota failure degrades safely
    svc_quota = ReflectiveMemoryService(
        router=_StubMemoryRouter(raise_quota=True),  # type: ignore[arg-type]
        db=db,
        settings=Settings(_env_file=None, enable_reflective_memory=True),  # type: ignore[call-arg]
    )
    assert svc_quota.record_closed_trade_lesson({"symbol": "ETHUSDT"}) is None

    # Missing table degrades safely
    missing_db = _FakeMemoryDB(fail_memory_table=True)
    svc_missing = ReflectiveMemoryService(
        router=_StubMemoryRouter(),  # type: ignore[arg-type]
        db=missing_db,
        settings=Settings(_env_file=None, enable_reflective_memory=True),  # type: ignore[call-arg]
    )
    assert svc_missing.record_closed_trade_lesson({"symbol": "ETHUSDT"}) is not None
    assert svc_missing.fetch_relevant_lessons("ETHUSDT") == []


def test_reflective_memory_fetch_and_scan_injection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_db = _FakeMemoryDB()
    fake_db.tables["kairo_agent_memory"].append(
        {
            "id": "mem-1",
            "created_at": "2026-12-15T09:00:00+00:00",
            "symbol": "NVDA",
            "asset_class": "US",
            "strategy": "EMA_PULLBACK",
            "outcome": "SL_HIT",
            "pnl_r": -1.0,
            "mistake_category": "OVEREXTENDED",
            "lesson_summary": "Do not enter NVDA when price is > 1.0 ATR above EMA20.",
        }
    )
    monkeypatch.setattr(jobs_module, "get_supabase_admin", lambda: fake_db)
    valid_candles = jobs_module._generate_uptrend_pullback_candles(
        130.0, step_pct=0.005, pullback_bars=4
    )
    monkeypatch.setattr(jobs_module, "fetch_us_candles", lambda _s: valid_candles)
    monkeypatch.setattr(jobs_module, "fetch_news_headlines", lambda _s, _m, max_items=5: [])
    monkeypatch.setattr(jobs_module, "fetch_latest_price", lambda _s, _m: float(valid_candles[-1]["close"]))

    seen_lessons: list[list[str]] = []

    class _CapturingCommittee:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        def evaluate_candidate(
            self, context: dict[str, Any], memory_lessons: list[str] | None = None
        ) -> CommitteeEvaluationResult:
            seen_lessons.append(list(memory_lessons or []))
            return CommitteeEvaluationResult(
                symbol=str(context["symbol"]),
                verdict="APPROVE",
                size_multiplier=1.0,
                memory_lessons_used=list(memory_lessons or []),
                degraded=False,
            )

    monkeypatch.setattr(jobs_module, "InvestmentCommitteeService", _CapturingCommittee)
    monkeypatch.setattr(
        jobs_module,
        "dispatch_pick_line_alert",
        lambda *_args, **_kwargs: {"status": "dry_run"},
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
    assert len(seen_lessons) == 1
    assert any("OVEREXTENDED" in item for item in seen_lessons[0])
    assert data["cro_guard"]["approved"] == 1
    assert len(data["recent_memory_lessons"]) == 1
