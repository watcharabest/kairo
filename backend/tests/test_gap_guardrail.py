from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.core.config import get_settings
from app.engine.catalyst_agent import CatalystReport, NewsHeadline
from app.engine.gap_guardrail import GapGuardrailResult, evaluate_gap_guardrail
from app.main import app
from app.routers import jobs as jobs_module
from app.services import market_data


# ---------------------------------------------------------------------------
# Gap Guardrail Unit Tests
# ---------------------------------------------------------------------------


def test_gap_guardrail_actionable_within_chase_and_on_dip() -> None:
    # Exact planned entry -> gap 0%, R:R 2.5
    res_exact = evaluate_gap_guardrail(
        planned_entry=100.0,
        stop_loss=95.0,
        target_price=112.5,
        live_price=100.0,
        max_chase_pct=0.02,
        min_effective_rr=1.5,
    )
    assert isinstance(res_exact, GapGuardrailResult)
    assert res_exact.status == "ACTIONABLE"
    assert res_exact.gap_pct == 0.0
    assert res_exact.effective_rr == 2.5

    # Small +1% gap up -> still within 2% chase and R:R = (112.5 - 101) / (101 - 95) = 1.92 >= 1.5
    res_up = evaluate_gap_guardrail(
        planned_entry=100.0,
        stop_loss=95.0,
        target_price=112.5,
        live_price=101.0,
        max_chase_pct=0.02,
        min_effective_rr=1.5,
    )
    assert res_up.status == "ACTIONABLE"
    assert res_up.gap_pct == 0.01
    assert res_up.effective_rr == 1.92

    # Slight dip above stop loss (98.0) -> better entry, R:R = (112.5 - 98) / (98 - 95) = 4.83
    res_dip = evaluate_gap_guardrail(
        planned_entry=100.0,
        stop_loss=95.0,
        target_price=112.5,
        live_price=98.0,
        max_chase_pct=0.02,
        min_effective_rr=1.5,
    )
    assert res_dip.status == "ACTIONABLE"
    assert res_dip.gap_pct == -0.02
    assert res_dip.effective_rr == 4.83


def test_gap_guardrail_wait_pullback_exceeds_max_chase() -> None:
    # +3% gap up exceeds 2% max chase, even though effective R:R is still >= 1.5
    res = evaluate_gap_guardrail(
        planned_entry=100.0,
        stop_loss=90.0,
        target_price=130.0,
        live_price=103.0,
        max_chase_pct=0.02,
        min_effective_rr=1.5,
    )
    assert res.status == "WAIT_PULLBACK"
    assert res.gap_pct == 0.03
    assert res.effective_rr == 2.08
    assert "max chase" in res.reason.lower()


def test_gap_guardrail_wait_pullback_degraded_effective_rr() -> None:
    # Tight stop setup: +1.5% gap is within 2% chase,
    # but effective R:R = (105 - 101.5) / (101.5 - 98) = 3.5 / 3.5 = 1.0 < 1.5
    res = evaluate_gap_guardrail(
        planned_entry=100.0,
        stop_loss=98.0,
        target_price=105.0,
        live_price=101.5,
        max_chase_pct=0.02,
        min_effective_rr=1.5,
    )
    assert res.status == "WAIT_PULLBACK"
    assert res.gap_pct == 0.015
    assert res.effective_rr == 1.0
    assert "r:r" in res.reason.lower()


def test_gap_guardrail_wait_pullback_at_or_above_target() -> None:
    res = evaluate_gap_guardrail(
        planned_entry=100.0,
        stop_loss=95.0,
        target_price=112.5,
        live_price=113.0,
    )
    assert res.status == "WAIT_PULLBACK"
    assert res.gap_pct == 0.13
    assert res.effective_rr is not None and res.effective_rr <= 0.0
    assert "target" in res.reason.lower()


def test_gap_guardrail_invalidated_gap_below_stop_loss() -> None:
    res = evaluate_gap_guardrail(
        planned_entry=100.0,
        stop_loss=95.0,
        target_price=112.5,
        live_price=94.5,
    )
    assert res.status == "INVALIDATED_GAP"
    assert res.gap_pct == -0.055
    assert res.effective_rr is None
    assert "stop loss" in res.reason.lower()

    # Exact stop loss also invalidates
    res_exact = evaluate_gap_guardrail(
        planned_entry=100.0,
        stop_loss=95.0,
        target_price=112.5,
        live_price=95.0,
    )
    assert res_exact.status == "INVALIDATED_GAP"
    assert res_exact.effective_rr is None


def test_gap_guardrail_unknown_price() -> None:
    for bad_price in (None, 0.0, -12.5, float("nan")):
        res = evaluate_gap_guardrail(
            planned_entry=100.0,
            stop_loss=95.0,
            target_price=112.5,
            live_price=bad_price,
        )
        assert res.status == "UNKNOWN_PRICE"
        assert res.live_price is None
        assert res.gap_pct is None
        assert res.effective_rr is None


def test_gap_guardrail_atr_asset_class_us_overnight_vs_shock_vs_crypto() -> None:
    # Setup: planned_entry=100, stop_loss=92, target=120, ATR=4.0, prev_close=101.5
    # Live price = 103.0 -> chase = +0.75 ATR, overnight = +0.375 ATR, eff_rr = 17 / 11 = 1.55
    # US allows chase <= 0.85 ATR and overnight <= 1.25 ATR -> ACTIONABLE
    res_us_normal = evaluate_gap_guardrail(
        planned_entry=100.0,
        stop_loss=92.0,
        target_price=120.0,
        live_price=103.0,
        market="US",
        atr=4.0,
        prev_close=101.5,
    )
    assert res_us_normal.status == "ACTIONABLE"
    assert res_us_normal.mode == "atr_normalized"
    assert res_us_normal.market == "US"
    assert res_us_normal.gap_atr == 0.75
    assert res_us_normal.overnight_gap_atr == 0.375
    assert "chase_atr <= 0.85" in res_us_normal.threshold_formula
    assert "overnight_gap_atr" in res_us_normal.threshold_formula

    # Same +0.75 ATR chase on CRYPTO (24/7 tighter cap 0.60 ATR) -> WAIT_PULLBACK
    res_crypto_chase = evaluate_gap_guardrail(
        planned_entry=100.0,
        stop_loss=92.0,
        target_price=120.0,
        live_price=103.0,
        market="CRYPTO",
        atr=4.0,
        prev_close=102.8,
    )
    assert res_crypto_chase.status == "WAIT_PULLBACK"
    assert res_crypto_chase.mode == "atr_normalized"
    assert res_crypto_chase.market == "CRYPTO"
    assert res_crypto_chase.max_chase_atr == 0.60
    assert "max chase 0.60 atr" in res_crypto_chase.reason.lower()

    # US abnormal overnight earnings shock: prev_close=97.0, live=103.0 -> +1.50 ATR overnight > 1.25 ATR
    res_us_shock = evaluate_gap_guardrail(
        planned_entry=100.0,
        stop_loss=92.0,
        target_price=120.0,
        live_price=103.0,
        market="US",
        atr=4.0,
        prev_close=97.0,
    )
    assert res_us_shock.status == "WAIT_PULLBACK"
    assert res_us_shock.overnight_gap_atr == 1.5
    assert "shock limit" in res_us_shock.reason.lower()


# ---------------------------------------------------------------------------
# Live Price Fetcher Unit Tests
# ---------------------------------------------------------------------------


def test_fetch_latest_price_us_and_crypto(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeTicker:
        def __init__(self, _symbol: str) -> None:
            self.fast_info = {"last_price": 142.75}

    monkeypatch.setattr(market_data.yf, "Ticker", _FakeTicker)
    assert market_data.fetch_latest_price("NVDA", "US") == 142.75

    def _boom(_symbol: str) -> Any:
        raise RuntimeError("yfinance error")

    monkeypatch.setattr(market_data.yf, "Ticker", _boom)
    assert market_data.fetch_latest_price("NVDA", "US") is None

    def _binance_ok(request: httpx.Request) -> httpx.Response:
        assert request.url.params["symbol"] == "BTCUSDT"
        return httpx.Response(200, json={"symbol": "BTCUSDT", "price": "88420.50"})

    assert (
        market_data.fetch_latest_price(
            "BTCUSDT",
            "CRYPTO",
            transport=httpx.MockTransport(_binance_ok),
        )
        == 88420.5
    )

    def _binance_timeout(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout")

    assert (
        market_data.fetch_latest_price(
            "BTCUSDT",
            "CRYPTO",
            transport=httpx.MockTransport(_binance_timeout),
        )
        is None
    )


# ---------------------------------------------------------------------------
# Pipeline Integration Test (Cost Control + Enrichment + Logging)
# ---------------------------------------------------------------------------


class _FakeTable:
    def __init__(self, name: str, store: dict[str, list[dict[str, Any]]]) -> None:
        self._name = name
        self._store = store
        self._pending: dict[str, Any] | None = None
        self._op: str = ""

    def insert(self, row: dict[str, Any]) -> _FakeTable:
        self._op = "insert"
        self._pending = dict(row)
        return self

    def update(self, row: dict[str, Any]) -> _FakeTable:
        self._op = "update"
        self._pending = dict(row)
        return self

    def eq(self, _col: str, _val: Any) -> _FakeTable:
        return self

    def execute(self) -> Any:
        if self._op == "insert" and self._pending is not None:
            row = dict(self._pending)
            if self._name == "kairo_bot_runs" and "id" not in row:
                row["id"] = "run-test-123"
            self._store.setdefault(self._name, []).append(row)
            return type("_Resp", (), {"data": [row]})()
        return type("_Resp", (), {"data": []})()


class _FakeSupabase:
    def __init__(self) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {}

    def table(self, name: str) -> _FakeTable:
        return _FakeTable(name, self.tables)


def test_live_scan_enriches_passing_pick_and_skips_rejected_for_cost_control(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_db = _FakeSupabase()
    monkeypatch.setattr(jobs_module, "get_supabase_admin", lambda: fake_db)

    # Bull macro regime
    bull_benchmark = [
        {
            "timestamp": f"2026-01-{(i % 28) + 1:02d}T00:00:00+00:00",
            "open": 400.0 + i * 1.5,
            "high": 402.0 + i * 1.5,
            "low": 399.0 + i * 1.5,
            "close": 401.0 + i * 1.5,
            "volume": 1_000_000.0,
        }
        for i in range(120)
    ]
    monkeypatch.setattr(jobs_module, "fetch_benchmark_candles", lambda _m: bull_benchmark)

    passing_candles = jobs_module._generate_uptrend_pullback_candles(
        120.0, step_pct=0.005, pullback_bars=4
    )
    failing_candles = jobs_module._generate_downtrend_candles(32.0)

    def _fake_fetch_us(symbol: str) -> list[dict[str, Any]]:
        return passing_candles if symbol == "NVDA" else failing_candles

    monkeypatch.setattr(jobs_module, "fetch_us_candles", _fake_fetch_us)

    # Track calls to prove cost control (INTC must never invoke news/LLM/live quote)
    news_calls: list[str] = []
    llm_calls: list[str] = []
    price_calls: list[str] = []

    def _fake_fetch_news(symbol: str, _asset_class: str, max_items: int = 5) -> list[NewsHeadline]:
        news_calls.append(symbol)
        return [NewsHeadline(title=f"{symbol} beats datacenter outlook", publisher="Reuters")]

    def _fake_fetch_price(symbol: str, _asset_class: str) -> float | None:
        price_calls.append(symbol)
        # Return slight +0.5% above latest candle close -> ACTIONABLE
        return round(float(passing_candles[-1]["close"]) * 1.005, 2)

    class _FakeCatalystAgent:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        def analyze(
            self,
            signal: dict[str, Any],
            headlines: list[NewsHeadline] | None = None,
        ) -> CatalystReport:
            llm_calls.append(str(signal["symbol"]))
            return CatalystReport(
                symbol=str(signal["symbol"]),
                catalyst_summary="Strong datacenter catalyst aligns with EMA20 pullback.",
                bull_case=["Datacenter revenue beat confirms momentum."],
                bear_case=["Macro yield volatility can widen intraday swings."],
                invalidation_trigger=f"Close below {signal['stop_loss']}.",
                conviction_score=4,
                risk_flags=["HIGH_VOLATILITY"],
                status="ok",
                model_used="gemini-2.5-flash",
            )

    monkeypatch.setattr(jobs_module, "fetch_news_headlines", _fake_fetch_news)
    monkeypatch.setattr(jobs_module, "fetch_latest_price", _fake_fetch_price)
    monkeypatch.setattr(jobs_module, "CatalystAgent", _FakeCatalystAgent)

    client = TestClient(app)
    cron_secret = get_settings().cron_secret
    headers = {"X-Cron-Secret": cron_secret} if cron_secret else {}
    resp = client.post(
        "/jobs/scan",
        json={
            "market": "US",
            "demo_mode": False,
            "symbols": ["NVDA", "INTC"],
        },
        headers=headers,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["picks_created"] == 1

    # Cost control: ONLY NVDA invoked news, LLM, and live quote
    assert news_calls == ["NVDA"]
    assert llm_calls == ["NVDA"]
    assert price_calls == ["NVDA"]

    # Pick persisted with both catalyst_report and gap guardrail fields
    persisted_picks = fake_db.tables["kairo_trade_picks"]
    assert len(persisted_picks) == 1
    pick = persisted_picks[0]
    assert pick["symbol"] == "NVDA"
    assert pick["catalyst_report"]["status"] == "ok"
    assert pick["catalyst_report"]["conviction_score"] == 4
    assert pick["catalyst_report"]["risk_flags"] == ["HIGH_VOLATILITY"]
    assert pick["gap_status"] == "ACTIONABLE"
    assert pick["gap_pct"] is not None
    assert pick["live_price_at_check"] is not None
    assert pick["effective_rr"] is not None and pick["effective_rr"] >= 1.5

    # Quant numbers preserved intact (entry_low <= entry_high, stop_loss < entry_low < target_price)
    assert pick["stop_loss"] < pick["entry_low"] <= pick["entry_high"] < pick["target_price"]

    # Bot logs contain both catalyst_agent and gap_guardrail stages
    log_stages = [row["stage"] for row in fake_db.tables["kairo_bot_logs"]]
    assert "catalyst_agent" in log_stages
    assert "gap_guardrail" in log_stages
