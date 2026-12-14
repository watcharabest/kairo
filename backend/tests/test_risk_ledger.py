from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from app.core.config import get_settings
from app.engine.risk_ledger import (
    PortfolioMetrics,
    compute_portfolio_metrics,
    evaluate_kill_switch,
    extract_open_trades,
)
from app.main import app
from app.routers import jobs as jobs_module
from app.routers import ledger as ledger_module


# ---------------------------------------------------------------------------
# Pure Engine Tests (compute_portfolio_metrics + evaluate_kill_switch)
# ---------------------------------------------------------------------------


def test_compute_portfolio_metrics_drawdown_streak_and_open_count() -> None:
    events = [
        # Trade 1: +500 win -> equity 10500, peak 10500, streak 0
        {
            "trade_id": "t1",
            "event_type": "OPEN",
            "symbol": "NVDA",
            "quantity": 10.0,
            "price": 100.0,
            "realized_pnl": None,
            "created_at": "2026-02-01T10:00:00Z",
        },
        {
            "trade_id": "t1",
            "event_type": "CLOSE_TP",
            "symbol": "NVDA",
            "quantity": 10.0,
            "price": 150.0,
            "realized_pnl": 500.0,
            "created_at": "2026-02-01T15:00:00Z",
        },
        # Trade 2: -210 loss -> equity 10290, peak 10500, streak 1
        {
            "trade_id": "t2",
            "event_type": "OPEN",
            "symbol": "MSFT",
            "quantity": 10.0,
            "price": 400.0,
            "realized_pnl": None,
            "created_at": "2026-02-02T10:00:00Z",
        },
        {
            "trade_id": "t2",
            "event_type": "CLOSE_SL",
            "symbol": "MSFT",
            "quantity": 10.0,
            "price": 379.0,
            "realized_pnl": -210.0,
            "created_at": "2026-02-02T15:00:00Z",
        },
        # Trade 3: +100 win -> resets loss streak to 0! equity 10390, peak 10500
        {
            "trade_id": "t3",
            "event_type": "OPEN",
            "symbol": "AAPL",
            "quantity": 10.0,
            "price": 200.0,
            "realized_pnl": None,
            "created_at": "2026-02-03T10:00:00Z",
        },
        {
            "trade_id": "t3",
            "event_type": "CLOSE_MANUAL",
            "symbol": "AAPL",
            "quantity": 10.0,
            "price": 210.0,
            "realized_pnl": 100.0,
            "created_at": "2026-02-03T15:00:00Z",
        },
        # Trade 4: -315 loss -> equity 10075, streak 1, dd = (10500-10075)/10500 = 0.040476
        {
            "trade_id": "t4",
            "event_type": "OPEN",
            "symbol": "AMD",
            "quantity": 10.0,
            "price": 150.0,
            "realized_pnl": None,
            "created_at": "2026-02-04T10:00:00Z",
        },
        {
            "trade_id": "t4",
            "event_type": "CLOSE_SL",
            "symbol": "AMD",
            "quantity": 10.0,
            "price": 118.5,
            "realized_pnl": -315.0,
            "created_at": "2026-02-04T15:00:00Z",
        },
        # Trade 5: still OPEN
        {
            "trade_id": "t5",
            "event_type": "OPEN",
            "symbol": "BTCUSDT",
            "quantity": 0.1,
            "price": 85000.0,
            "realized_pnl": None,
            "created_at": "2026-02-05T10:00:00Z",
        },
    ]

    # Pass intentionally shuffled to prove chronological sorting
    metrics = compute_portfolio_metrics(list(reversed(events)), starting_equity=10000.0)
    assert isinstance(metrics, PortfolioMetrics)
    assert metrics.starting_equity == 10000.0
    assert metrics.current_equity == 10075.0
    assert metrics.peak_equity == 10500.0
    assert metrics.realized_pnl == 75.0
    assert metrics.drawdown_pct == pytest.approx(425.0 / 10500.0, rel=1e-4)
    assert metrics.consecutive_losses == 1
    assert metrics.total_closed_trades == 4
    assert metrics.open_positions_count == 1
    assert metrics.win_rate == 0.5

    open_trades = extract_open_trades(events)
    assert len(open_trades) == 1
    assert open_trades[0]["trade_id"] == "t5"


def test_evaluate_kill_switch_drawdown_streak_and_safe() -> None:
    safe_metrics = PortfolioMetrics(
        starting_equity=10000.0,
        current_equity=9700.0,
        peak_equity=10000.0,
        realized_pnl=-300.0,
        drawdown_pct=0.03,
        consecutive_losses=2,
        total_closed_trades=4,
        open_positions_count=0,
        win_rate=0.5,
    )
    tripped, reason = evaluate_kill_switch(
        safe_metrics, max_drawdown_pct=0.05, max_consecutive_losses=3
    )
    assert tripped is False
    assert reason is None

    # Drawdown breach (>= 5%)
    dd_metrics = safe_metrics.model_copy(update={"drawdown_pct": 0.054})
    tripped_dd, reason_dd = evaluate_kill_switch(
        dd_metrics, max_drawdown_pct=0.05, max_consecutive_losses=3
    )
    assert tripped_dd is True
    assert reason_dd is not None and "drawdown" in reason_dd.lower()

    # Consecutive losses breach (>= 3)
    streak_metrics = safe_metrics.model_copy(update={"consecutive_losses": 3})
    tripped_streak, reason_streak = evaluate_kill_switch(
        streak_metrics, max_drawdown_pct=0.05, max_consecutive_losses=3
    )
    assert tripped_streak is True
    assert reason_streak is not None and "consecutive losses" in reason_streak.lower()


# ---------------------------------------------------------------------------
# In-Memory Fake Supabase for Ledger & Scan Kill Switch Integration Tests
# ---------------------------------------------------------------------------


class _FakeLedgerTable:
    def __init__(self, name: str, store: dict[str, list[dict[str, Any]]]) -> None:
        self._name = name
        self._store = store
        self._op = ""
        self._payload: dict[str, Any] | None = None
        self._filters: list[tuple[str, Any]] = []
        self._order_col: str | None = None
        self._order_desc: bool = False
        self._limit: int | None = None

    def select(self, *_args: Any) -> _FakeLedgerTable:
        self._op = "select"
        return self

    def insert(self, row: dict[str, Any]) -> _FakeLedgerTable:
        self._op = "insert"
        self._payload = dict(row)
        return self

    def update(self, row: dict[str, Any]) -> _FakeLedgerTable:
        self._op = "update"
        self._payload = dict(row)
        return self

    def eq(self, col: str, val: Any) -> _FakeLedgerTable:
        self._filters.append((col, val))
        return self

    def order(self, col: str, desc: bool = False) -> _FakeLedgerTable:
        self._order_col = col
        self._order_desc = desc
        return self

    def limit(self, n: int) -> _FakeLedgerTable:
        self._limit = n
        return self

    def execute(self) -> Any:
        rows = self._store.setdefault(self._name, [])
        if self._op == "insert" and self._payload is not None:
            row = dict(self._payload)
            row.setdefault("id", str(uuid4()))
            row.setdefault("created_at", datetime.now(timezone.utc).isoformat())
            rows.append(row)
            return type("_Resp", (), {"data": [row]})()

        if self._op == "update" and self._payload is not None:
            updated: list[dict[str, Any]] = []
            for r in rows:
                if all(r.get(k) == v for k, v in self._filters):
                    r.update(self._payload)
                    updated.append(dict(r))
            return type("_Resp", (), {"data": updated})()

        # select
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


class _FakeLedgerDB:
    def __init__(self, *, kill_switch_active: bool = False, reason: str | None = None) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {
            "kairo_risk_state": [
                {
                    "id": 1,
                    "starting_equity": 10000.0,
                    "max_drawdown_pct": 0.05,
                    "max_consecutive_losses": 3,
                    "kill_switch_active": kill_switch_active,
                    "kill_switch_reason": reason,
                    "triggered_at": None,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
            ],
            "kairo_paper_ledger": [],
            "kairo_bot_runs": [
                {
                    "id": "run-seed-1",
                    "market": "US",
                    "status": "completed",
                    "started_at": "2026-02-01T00:00:00Z",
                }
            ],
            "kairo_bot_logs": [],
        }

    def table(self, name: str) -> _FakeLedgerTable:
        return _FakeLedgerTable(name, self.tables)


def test_ledger_api_blocks_open_when_kill_switch_active(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_db = _FakeLedgerDB(
        kill_switch_active=True,
        reason="Max drawdown breached: 6.00% >= 5.00%",
    )
    monkeypatch.setattr(ledger_module, "get_supabase_admin", lambda: fake_db)

    client = TestClient(app)
    resp = client.post(
        "/api/ledger/open",
        json={
            "symbol": "NVDA",
            "asset_class": "US",
            "price": 130.0,
            "quantity": 10.0,
        },
    )
    assert resp.status_code == 409
    assert "kill switch" in resp.json()["detail"].lower()
    assert len(fake_db.tables["kairo_paper_ledger"]) == 0


def test_ledger_api_auto_trips_kill_switch_after_consecutive_losses_and_manual_unlock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_db = _FakeLedgerDB(kill_switch_active=False)
    monkeypatch.setattr(ledger_module, "get_supabase_admin", lambda: fake_db)

    client = TestClient(app)

    # Open & close 3 consecutive small losing trades (-$50 each -> drawdown only 1.5%, streak = 3)
    for idx in range(3):
        open_resp = client.post(
            "/api/ledger/open",
            json={
                "symbol": f"SYM{idx}",
                "asset_class": "US",
                "price": 100.0,
                "quantity": 10.0,
            },
        )
        assert open_resp.status_code == 200
        trade_id = open_resp.json()["trade_id"]

        close_resp = client.post(
            "/api/ledger/close",
            json={
                "trade_id": trade_id,
                "event_type": "CLOSE_SL",
                "exit_price": 95.0,
            },
        )
        assert close_resp.status_code == 200
        if idx < 2:
            assert close_resp.json()["kill_switch_triggered"] is False
        else:
            assert close_resp.json()["kill_switch_triggered"] is True
            assert close_resp.json()["risk_state"]["kill_switch_active"] is True

    # Append-only verification: 3 OPEN + 3 CLOSE_SL = 6 immutable rows
    assert len(fake_db.tables["kairo_paper_ledger"]) == 6
    # Audit log written to kairo_bot_logs
    assert any(
        log["stage"] == "kill_switch" and log["level"] == "WARN"
        for log in fake_db.tables["kairo_bot_logs"]
    )

    # Subsequent open is blocked with 409
    blocked = client.post(
        "/api/ledger/open",
        json={"symbol": "AAPL", "asset_class": "US", "price": 200.0, "quantity": 5.0},
    )
    assert blocked.status_code == 409

    # Manual unlock via /api/ledger/kill-switch
    unlock = client.post(
        "/api/ledger/kill-switch",
        json={"active": False, "reason": "Operator reviewed losses and unlocked."},
    )
    assert unlock.status_code == 200
    assert unlock.json()["risk_state"]["kill_switch_active"] is False

    # Summary endpoint reflects updated state & metrics
    summary = client.get("/api/ledger/summary")
    assert summary.status_code == 200
    data = summary.json()
    assert data["metrics"]["total_closed_trades"] == 3
    assert data["metrics"]["realized_pnl"] == -150.0
    assert data["risk_state"]["kill_switch_active"] is False


def test_run_market_scan_aborts_early_when_kill_switch_active(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_db = _FakeLedgerDB(
        kill_switch_active=True,
        reason="Max consecutive losses reached: 3 >= 3",
    )
    monkeypatch.setattr(jobs_module, "get_supabase_admin", lambda: fake_db)

    def _must_not_run(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("Scan must abort before fetching candles, LLM, or LINE")

    monkeypatch.setattr(jobs_module, "fetch_benchmark_candles", _must_not_run)
    monkeypatch.setattr(jobs_module, "fetch_us_candles", _must_not_run)
    monkeypatch.setattr(jobs_module, "fetch_news_headlines", _must_not_run)
    monkeypatch.setattr(jobs_module, "dispatch_pick_line_alert", _must_not_run)

    client = TestClient(app)
    cron_secret = get_settings().cron_secret
    headers = {"X-Cron-Secret": cron_secret} if cron_secret else {}
    resp = client.post(
        "/jobs/scan",
        json={"market": "US", "demo_mode": False},
        headers=headers,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["kill_switch_blocked"] is True
    assert data["scanned"] == 0
    assert data["picks_created"] == 0
    assert data["picks"] == []
    assert any(
        log["stage"] == "kill_switch" and log["level"] == "WARN"
        for log in fake_db.tables["kairo_bot_logs"]
    )
