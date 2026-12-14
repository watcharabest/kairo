from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app.engine.backtest import run_backtest
from app.engine.risk_gate import validate_trade_plan
from app.main import app
from app.routers import backtest as backtest_router
from app.services.skill_loader import build_default_skill_registry
from skills_rd.donchian_breakout import DonchianBreakoutSkill


def _make_breakout_candles(total_bars: int = 80) -> list[dict[str, Any]]:
    """Deterministic OHLCV series: gentle uptrend, 20-bar consolidation, then clean breakout + follow-through."""
    candles: list[dict[str, Any]] = []
    price = 100.0
    for i in range(total_bars):
        ts = f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}T00:00:00+00:00"
        if i < 40:
            # Gentle uptrend to establish EMA50 below price
            open_p = price
            close_p = round(price + 0.5, 2)
            high_p = round(close_p + 0.6, 2)
            low_p = round(open_p - 0.4, 2)
            price = close_p
        elif i < 60:
            # 20-bar tight consolidation ceiling at 121.0
            open_p = 119.5
            close_p = 120.0
            high_p = 121.0
            low_p = 118.5
            price = close_p
        elif i == 60:
            # Clean breakout bar above prior 20-bar high (121.0)
            open_p = 120.2
            close_p = 123.0
            high_p = 123.5
            low_p = 119.8
            price = close_p
        else:
            # Follow-through rally so backtest fills and hits target
            open_p = price
            close_p = round(price + 1.4, 2)
            high_p = round(close_p + 0.8, 2)
            low_p = round(open_p - 0.3, 2)
            price = close_p
        candles.append(
            {
                "timestamp": ts,
                "open": open_p,
                "high": high_p,
                "low": low_p,
                "close": close_p,
                "volume": 1_000_000.0,
            }
        )
    return candles


def _make_flat_or_downtrend_candles(total_bars: int = 65) -> list[dict[str, Any]]:
    candles: list[dict[str, Any]] = []
    price = 120.0
    for i in range(total_bars):
        open_p = price
        close_p = round(price - 0.4, 2)
        candles.append(
            {
                "timestamp": f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}T00:00:00+00:00",
                "open": open_p,
                "high": round(open_p + 0.3, 2),
                "low": round(close_p - 0.3, 2),
                "close": close_p,
                "volume": 900_000.0,
            }
        )
        price = close_p
    return candles


# ---------------------------------------------------------------------------
# 1. AST Architectural Boundary Guardrail
# ---------------------------------------------------------------------------


def test_engine_never_imports_skills_rd_ast_guardrail() -> None:
    """Hard boundary: NO file under backend/app/engine/ may import skills_rd."""
    engine_dir = Path(__file__).resolve().parents[1] / "app" / "engine"
    py_files = sorted(engine_dir.rglob("*.py"))
    assert len(py_files) > 0

    violations: list[str] = []
    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if "skills_rd" in alias.name.split("."):
                        violations.append(f"{path.name}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if "skills_rd" in module.split("."):
                    violations.append(f"{path.name}: from {module} import ...")
                for alias in node.names:
                    if "skills_rd" in alias.name.split("."):
                        violations.append(
                            f"{path.name}: from {module} import {alias.name}"
                        )

    assert violations == [], f"Architectural boundary violated: {violations}"


# ---------------------------------------------------------------------------
# 2. Registry & Loader Tests
# ---------------------------------------------------------------------------


def test_default_skill_registry_loads_core_and_rd_skills() -> None:
    registry = build_default_skill_registry()
    metas = {m.skill_id: m for m in registry.list_metadata()}

    assert "ema_pullback" in metas
    assert metas["ema_pullback"].source == "core_engine"
    assert metas["ema_pullback"].enabled_for_live is True

    assert "donchian_breakout_rd" in metas
    assert metas["donchian_breakout_rd"].source == "skills_rd"
    assert metas["donchian_breakout_rd"].enabled_for_live is False

    live_ids = [s.metadata.skill_id for s in registry.list_live_skills()]
    assert live_ids == ["ema_pullback"]

    with pytest.raises(KeyError):
        registry.get("nonexistent_skill")


# ---------------------------------------------------------------------------
# 3. DonchianBreakoutSkill Deterministic Tests
# ---------------------------------------------------------------------------


def test_donchian_breakout_skill_passes_risk_gate_and_rejects_downtrend() -> None:
    skill = DonchianBreakoutSkill()

    # Slice right at the breakout bar (index 60 -> 61 bars)
    breakout_slice = _make_breakout_candles(80)[:61]
    plan = skill.evaluate(breakout_slice, symbol="NVDA", asset_class="US")
    assert plan is not None
    assert plan["symbol"] == "NVDA"
    assert plan["market"] == "US"
    passed, reason = validate_trade_plan(plan, min_rr=2.0)
    assert passed is True, f"Expected plan to pass risk_gate, got: {reason}"

    # Downtrend / flat candles return None
    down_candles = _make_flat_or_downtrend_candles(65)
    assert skill.evaluate(down_candles, symbol="INTC", asset_class="US") is None


# ---------------------------------------------------------------------------
# 4. Backtest Engine & API Integration Tests
# ---------------------------------------------------------------------------


def test_backtest_with_donchian_rd_skill_and_skills_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = build_default_skill_registry()
    rd_skill = registry.get("donchian_breakout_rd")
    candles = _make_breakout_candles(85)

    result = run_backtest(
        symbol="NVDA",
        market="US",
        candles=candles,
        benchmark_candles=None,
        strategy_skill=rd_skill,
    )
    assert result["strategy_id"] == "donchian_breakout_rd"
    assert result["total_trades"] >= 1

    # GET /api/skills returns both core and R&D skills
    client = TestClient(app)
    skills_resp = client.get("/api/skills")
    assert skills_resp.status_code == 200
    body = skills_resp.json()
    assert body["status"] == "ok"
    ids = {item["skill_id"] for item in body["skills"]}
    assert ids == {"ema_pullback", "donchian_breakout_rd"}

    # POST /api/backtest with strategy_id="donchian_breakout_rd" succeeds cleanly
    monkeypatch.setattr(
        backtest_router,
        "fetch_us_candles",
        lambda _sym, period="2y", interval="1d": candles,
    )
    bt_resp = client.post(
        "/api/backtest",
        json={
            "symbol": "NVDA",
            "market": "US",
            "use_regime_gate": False,
            "strategy_id": "donchian_breakout_rd",
        },
    )
    assert bt_resp.status_code == 200
    assert bt_resp.json()["strategy_id"] == "donchian_breakout_rd"
    assert bt_resp.json()["total_trades"] >= 1


def test_backtest_endpoint_rejects_unknown_strategy_id() -> None:
    client = TestClient(app)
    resp = client.post(
        "/api/backtest",
        json={
            "symbol": "NVDA",
            "market": "US",
            "strategy_id": "does_not_exist",
        },
    )
    assert resp.status_code == 400
    assert "unknown strategy" in resp.json()["detail"].lower()
