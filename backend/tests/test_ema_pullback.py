from fastapi.testclient import TestClient
import pytest

from app.core.config import get_settings
from app.engine.risk_gate import validate_trade_plan
from app.engine.rules.ema_pullback import evaluate_ema_pullback
from app.main import app
from app.routers import jobs as jobs_module
from app.routers.jobs import (
    _generate_downtrend_candles,
    _generate_uptrend_pullback_candles,
)


def test_ema_pullback_detects_valid_us_setup() -> None:
    candles = _generate_uptrend_pullback_candles(115.0, step_pct=0.005, pullback_bars=4)
    plan = evaluate_ema_pullback("NVDA", "US", candles)
    assert plan is not None
    assert plan["symbol"] == "NVDA"
    assert plan["market"] == "US"
    assert plan["strategy_name"] == "EMA20/50 Pullback"
    assert 55.0 <= plan["win_prob"] <= 78.0
    assert plan["stop_loss"] < plan["entry_low"] <= plan["entry_high"] < plan["target_price"]
    assert plan["rr_ratio"] >= 2.0

    passed, reason = validate_trade_plan(plan, min_rr=2.0)
    assert passed is True, reason


def test_ema_pullback_detects_valid_crypto_setup() -> None:
    candles = _generate_uptrend_pullback_candles(78_000.0, step_pct=0.0048, pullback_bars=4)
    plan = evaluate_ema_pullback("BTCUSDT", "CRYPTO", candles)
    assert plan is not None
    assert plan["market"] == "CRYPTO"
    assert plan["rr_ratio"] >= 2.0


def test_ema_pullback_returns_none_on_downtrend() -> None:
    candles = _generate_downtrend_candles(100.0)
    assert evaluate_ema_pullback("INTC", "US", candles) is None


def test_ema_pullback_returns_none_on_insufficient_candles() -> None:
    candles = _generate_uptrend_pullback_candles(100.0, total_bars=30)
    assert evaluate_ema_pullback("AAPL", "US", candles) is None


def test_jobs_scan_endpoint_demo_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(jobs_module, "get_supabase_admin", lambda: None)
    client = TestClient(app)
    cron_secret = get_settings().cron_secret
    headers = {"X-Cron-Secret": cron_secret} if cron_secret else {}
    resp = client.post("/jobs/scan", json={"market": "US", "demo_mode": True}, headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["market"] == "US"
    assert data["scanned"] == 3
    assert data["picks_created"] >= 1
    assert len(data["picks"]) == data["picks_created"]
