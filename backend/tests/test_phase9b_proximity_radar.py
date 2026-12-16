from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from app.core.config import get_settings
from app.engine.proximity_radar import (
    classify_proximity_status,
    compute_proximity_candidates,
    compute_proximity_score,
    rank_proximity_candidates,
)
from app.main import app
from app.routers import jobs as jobs_module
from app.services.proximity_store import persist_proximity_radar


class _FakeTable:
    def __init__(self, name: str, store: dict[str, list[dict[str, Any]]]) -> None:
        self._name = name
        self._store = store
        self._op = ""
        self._payload: Any = None
        self._filters: list[tuple[str, Any]] = []
        self._neq_filters: list[tuple[str, Any]] = []
        self._order_col: str | None = None
        self._order_desc: bool = False
        self._limit: int | None = None

    def select(self, *_args: Any) -> _FakeTable:
        self._op = "select"
        return self

    def insert(self, rows: Any) -> _FakeTable:
        self._op = "insert"
        self._payload = rows
        return self

    def update(self, row: dict[str, Any]) -> _FakeTable:
        self._op = "update"
        self._payload = dict(row)
        return self

    def delete(self) -> _FakeTable:
        self._op = "delete"
        return self

    def eq(self, col: str, val: Any) -> _FakeTable:
        self._filters.append((col, val))
        return self

    def neq(self, col: str, val: Any) -> _FakeTable:
        self._neq_filters.append((col, val))
        return self

    def order(self, col: str, desc: bool = False) -> _FakeTable:
        self._order_col = col
        self._order_desc = desc
        return self

    def limit(self, n: int) -> _FakeTable:
        self._limit = n
        return self

    def execute(self) -> Any:
        rows = self._store.setdefault(self._name, [])
        if self._op == "insert" and self._payload is not None:
            items = self._payload if isinstance(self._payload, list) else [self._payload]
            inserted: list[dict[str, Any]] = []
            for item in items:
                row = dict(item)
                row.setdefault("id", str(uuid4()))
                row.setdefault("created_at", datetime.now(timezone.utc).isoformat())
                rows.append(row)
                inserted.append(row)
            return type("_Resp", (), {"data": inserted})()

        if self._op == "update" and self._payload is not None:
            updated: list[dict[str, Any]] = []
            for r in rows:
                if all(r.get(k) == v for k, v in self._filters):
                    r.update(self._payload)
                    updated.append(dict(r))
            return type("_Resp", (), {"data": updated})()

        if self._op == "delete":
            kept = [
                r for r in rows
                if not all(r.get(k) != v for k, v in self._neq_filters)
            ]
            self._store[self._name] = kept
            return type("_Resp", (), {"data": []})()

        matched = [
            dict(r)
            for r in rows
            if all(r.get(k) == v for k, v in self._filters)
        ]
        if self._order_col:
            matched.sort(
                key=lambda r: str(r.get(self._order_col) or ""),
                reverse=self._order_desc,
            )
        if self._limit is not None:
            matched = matched[: self._limit]
        return type("_Resp", (), {"data": matched})()


class _FakeDB:
    def __init__(self) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {
            "kairo_risk_state": [
                {
                    "id": 1,
                    "starting_equity": 10000.0,
                    "max_drawdown_pct": 0.05,
                    "max_consecutive_losses": 3,
                    "kill_switch_active": False,
                }
            ],
            "kairo_paper_ledger": [],
            "kairo_trade_picks": [],
            "kairo_bot_runs": [],
            "kairo_bot_logs": [],
            "kairo_proximity_radar": [],
        }

    def table(self, name: str) -> _FakeTable:
        return _FakeTable(name, self.tables)


def test_proximity_status_score_and_ranking() -> None:
    assert classify_proximity_status(0.0) == "AT_ZONE"
    assert classify_proximity_status(-1.0) == "AT_ZONE"
    assert classify_proximity_status(2.4) == "APPROACHING"
    assert classify_proximity_status(4.2) == "WATCHING"

    assert compute_proximity_score(0.0) == 100.0
    assert compute_proximity_score(20.0) == 5.0

    ranked = rank_proximity_candidates(
        [
            {"symbol": "AAPL", "market": "US", "distance_pct": 0.4, "proximity_score": 95.2, "regime_aligned": False},
            {"symbol": "BTCUSDT", "market": "CRYPTO", "distance_pct": 1.8, "proximity_score": 78.4, "regime_aligned": True},
            {"symbol": "SOLUSDT", "market": "CRYPTO", "distance_pct": -0.5, "proximity_score": 94.0, "regime_aligned": True},
        ],
        limit=5,
    )
    assert [r["symbol"] for r in ranked] == ["SOLUSDT", "BTCUSDT", "AAPL"]


def test_compute_proximity_candidates_and_persist_merges_markets() -> None:
    universe = {
        "NVDA": jobs_module._generate_uptrend_pullback_candles(120.0, step_pct=0.005, pullback_bars=4),
        "MSFT": jobs_module._generate_uptrend_pullback_candles(395.0, step_pct=0.004, pullback_bars=3),
    }
    candidates = compute_proximity_candidates(universe, "US", regime_aligned=True)
    assert len(candidates) == 2

    db = _FakeDB()
    # Seed 1 recent CRYPTO row
    db.tables["kairo_proximity_radar"].append(
        {
            "id": str(uuid4()),
            "symbol": "BTCUSDT",
            "market": "CRYPTO",
            "strategy": "EMA_PULLBACK",
            "current_price": 95000.0,
            "entry_zone_low": 94000.0,
            "entry_zone_high": 95200.0,
            "trigger_price": 95200.0,
            "distance_pct": 0.0,
            "proximity_score": 100.0,
            "regime_aligned": True,
            "status": "AT_ZONE",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
    )

    persisted = persist_proximity_radar(
        db,
        run_id="run-123",
        market="US",
        candidates=candidates,
        limit=5,
    )
    assert len(persisted) == 3
    assert len(db.tables["kairo_proximity_radar"]) == 3
    assert any(r["symbol"] == "BTCUSDT" for r in persisted)


def test_bear_regime_scan_persists_regime_hold_radar_when_db_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_db = _FakeDB()
    monkeypatch.setattr(jobs_module, "get_supabase_admin", lambda: fake_db)
    bear_candles = jobs_module._generate_downtrend_candles(500.0, total_bars=120)
    monkeypatch.setattr(jobs_module, "fetch_benchmark_candles", lambda _m: bear_candles)
    us_candles = jobs_module._generate_uptrend_pullback_candles(130.0, step_pct=0.005, pullback_bars=4)
    monkeypatch.setattr(jobs_module, "fetch_us_candles", lambda _sym: us_candles)

    client = TestClient(app)
    cron_secret = get_settings().cron_secret
    headers = {"X-Cron-Secret": cron_secret} if cron_secret else {}
    resp = client.post(
        "/jobs/scan",
        json={"market": "US", "demo_mode": False, "symbols": ["NVDA", "MSFT"]},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["regime_blocked"] is True
    assert body["picks_created"] == 0
    assert body["proximity_radar_count"] == 2
    assert len(fake_db.tables["kairo_proximity_radar"]) == 2
    assert all(r["regime_aligned"] is False for r in fake_db.tables["kairo_proximity_radar"])


def test_bear_short_proximity_radar_and_db_sanitization() -> None:
    universe = {
        "BTCUSDT": jobs_module._generate_downtrend_candles(90000.0, total_bars=90),
    }
    enabled = compute_proximity_candidates(
        universe,
        "CRYPTO",
        regime_aligned=False,
        enable_bear_short_playbook=True,
    )
    assert len(enabled) == 1
    assert enabled[0]["strategy"] == "EMA_PULLBACK_SHORT"
    assert enabled[0]["side"] == "SHORT"
    assert enabled[0]["regime_aligned"] is True

    disabled = compute_proximity_candidates(
        universe,
        "CRYPTO",
        regime_aligned=False,
        enable_bear_short_playbook=False,
    )
    assert all(c["strategy"] != "EMA_PULLBACK_SHORT" for c in disabled)

    db = _FakeDB()
    persisted = persist_proximity_radar(
        db,
        run_id="run-bear-1",
        market="CRYPTO",
        candidates=enabled,
        limit=5,
    )
    assert len(persisted) == 1
    assert len(db.tables["kairo_proximity_radar"]) == 1
    db_row = db.tables["kairo_proximity_radar"][0]
    assert db_row["strategy"] == "EMA_PULLBACK_SHORT"
    assert db_row["side"] == "SHORT"
    assert db_row["regime_aligned"] is True


def test_bear_regime_scan_emits_honest_telemetry_logs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_db = _FakeDB()
    monkeypatch.setattr(jobs_module, "get_supabase_admin", lambda: fake_db)
    bear_candles = jobs_module._generate_downtrend_candles(500.0, total_bars=120)
    monkeypatch.setattr(jobs_module, "fetch_benchmark_candles", lambda _m: bear_candles)
    monkeypatch.setattr(jobs_module, "fetch_crypto_candles", lambda _sym: bear_candles)
    monkeypatch.setattr(jobs_module, "fetch_binance_funding_rates", lambda: {"BTCUSDT": 0.0001})

    client = TestClient(app)
    cron_secret = get_settings().cron_secret
    headers = {"X-Cron-Secret": cron_secret} if cron_secret else {}
    resp = client.post(
        "/jobs/scan",
        json={"market": "CRYPTO", "demo_mode": False, "symbols": ["BTCUSDT"]},
        headers=headers,
    )
    assert resp.status_code == 200
    stages = [row.get("stage") for row in fake_db.tables["kairo_bot_logs"]]
    assert "fetch_candles" in stages
    assert "evaluate_rule" in stages
