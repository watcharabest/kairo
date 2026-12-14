from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings, get_settings
from app.engine.catalyst_agent import CatalystReport, NewsHeadline
from app.engine.telemetry import AGENT_ORDER, extract_telemetry_event_from_log
from app.main import app
from app.routers import jobs as jobs_module
from app.routers import ledger as ledger_module
from app.routers import telemetry as telemetry_module
from app.services.settlement import (
    evaluate_position_settlement,
    settle_open_paper_trades,
)


# ---------------------------------------------------------------------------
# In-Memory Fake Supabase for Settlement & Telemetry Tests
# ---------------------------------------------------------------------------


class _FakeTable:
    def __init__(self, name: str, store: dict[str, list[dict[str, Any]]]) -> None:
        self._name = name
        self._store = store
        self._op = ""
        self._payload: dict[str, Any] | None = None
        self._filters: list[tuple[str, Any]] = []
        self._order_col: str | None = None
        self._order_desc: bool = False
        self._limit: int | None = None

    def select(self, *_args: Any) -> _FakeTable:
        self._op = "select"
        return self

    def insert(self, row: dict[str, Any]) -> _FakeTable:
        self._op = "insert"
        self._payload = dict(row)
        return self

    def update(self, row: dict[str, Any]) -> _FakeTable:
        self._op = "update"
        self._payload = dict(row)
        return self

    def eq(self, col: str, val: Any) -> _FakeTable:
        self._filters.append((col, val))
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
                    "kill_switch_reason": None,
                    "triggered_at": None,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
            ],
            "kairo_paper_ledger": [],
            "kairo_trade_picks": [],
            "kairo_bot_runs": [],
            "kairo_bot_logs": [],
            "kairo_notification_logs": [],
        }

    def table(self, name: str) -> _FakeTable:
        return _FakeTable(name, self.tables)


# ---------------------------------------------------------------------------
# 1. Auto-Settlement Unit Tests
# ---------------------------------------------------------------------------


def test_evaluate_position_settlement_tp_sl_same_bar_conservative_and_open() -> None:
    # Setup: entry=100, sl=95 (risk=5), tp=112.5 (2.5R), qty=10
    # Case A: TP hit cleanly
    dec_tp = evaluate_position_settlement(
        entry_price=100.0,
        stop_loss=95.0,
        target_price=112.5,
        quantity=10.0,
        candles=[
            {
                "timestamp": "2026-03-02T00:00:00+00:00",
                "low": 98.0,
                "high": 113.0,
                "close": 112.0,
            }
        ],
        opened_at="2026-03-01T00:00:00+00:00",
    )
    assert dec_tp.should_settle is True
    assert dec_tp.event_type == "CLOSE_TP"
    assert dec_tp.exit_reason == "TP_HIT"
    assert dec_tp.exit_price == pytest.approx(112.44375, rel=1e-5)
    assert dec_tp.realized_pnl == pytest.approx(124.4375, rel=1e-4)
    assert dec_tp.realized_pnl_pct == pytest.approx(12.4438, rel=1e-4)
    assert dec_tp.realized_r == pytest.approx(2.4888, rel=1e-4)

    # Case B: SL hit cleanly
    dec_sl = evaluate_position_settlement(
        entry_price=100.0,
        stop_loss=95.0,
        target_price=112.5,
        quantity=10.0,
        candles=[
            {
                "timestamp": "2026-03-02T00:00:00+00:00",
                "low": 94.2,
                "high": 103.0,
                "close": 96.0,
            }
        ],
        opened_at="2026-03-01T00:00:00+00:00",
    )
    assert dec_sl.should_settle is True
    assert dec_sl.event_type == "CLOSE_SL"
    assert dec_sl.exit_reason == "SL_HIT"
    assert dec_sl.exit_price == pytest.approx(94.9525, rel=1e-5)
    assert dec_sl.realized_pnl == pytest.approx(-50.475, rel=1e-4)
    assert dec_sl.realized_pnl_pct == pytest.approx(-5.0475, rel=1e-4)
    assert dec_sl.realized_r == pytest.approx(-1.0095, rel=1e-4)

    # Case C: Conservative same-bar tie-breaker -> BOTH SL and TP touched => SL_HIT first
    dec_tie = evaluate_position_settlement(
        entry_price=100.0,
        stop_loss=95.0,
        target_price=112.5,
        quantity=10.0,
        candles=[
            {
                "timestamp": "2026-03-02T00:00:00+00:00",
                "low": 94.0,
                "high": 115.0,
                "close": 114.0,
            }
        ],
        opened_at="2026-03-01T00:00:00+00:00",
    )
    assert dec_tie.should_settle is True
    assert dec_tie.event_type == "CLOSE_SL"
    assert dec_tie.exit_reason == "SL_HIT"
    assert dec_tie.exit_price == pytest.approx(94.9525, rel=1e-5)
    assert dec_tie.realized_r == pytest.approx(-1.0095, rel=1e-4)

    # Case D: Remains OPEN when price stays strictly inside (SL, TP)
    dec_open = evaluate_position_settlement(
        entry_price=100.0,
        stop_loss=95.0,
        target_price=112.5,
        quantity=10.0,
        candles=[
            {
                "timestamp": "2026-03-02T00:00:00+00:00",
                "low": 96.5,
                "high": 110.0,
                "close": 105.0,
            }
        ],
        live_price=106.0,
        opened_at="2026-03-01T00:00:00+00:00",
    )
    assert dec_open.should_settle is False
    assert dec_open.breakeven_triggered is True


def test_settle_open_paper_trades_idempotency_and_pick_resolution() -> None:
    db = _FakeDB()
    pick_id = str(uuid4())
    trade_tp_id = str(uuid4())
    trade_sl_id = str(uuid4())

    # Pick supplies SL/TP for trade_tp_id
    db.tables["kairo_trade_picks"].append(
        {
            "id": pick_id,
            "symbol": "NVDA",
            "market": "US",
            "stop_loss": 120.0,
            "target_price": 150.0,
        }
    )
    # Trade 1 (via pick_id): hits TP
    db.tables["kairo_paper_ledger"].append(
        {
            "id": str(uuid4()),
            "trade_id": trade_tp_id,
            "pick_id": pick_id,
            "symbol": "NVDA",
            "asset_class": "US",
            "event_type": "OPEN",
            "side": "LONG",
            "quantity": 10.0,
            "price": 130.0,
            "created_at": "2026-03-01T00:00:00+00:00",
        }
    )
    # Trade 2 (direct stop_loss/target_price): hits SL
    db.tables["kairo_paper_ledger"].append(
        {
            "id": str(uuid4()),
            "trade_id": trade_sl_id,
            "pick_id": None,
            "symbol": "AAPL",
            "asset_class": "US",
            "event_type": "OPEN",
            "side": "LONG",
            "quantity": 5.0,
            "price": 200.0,
            "stop_loss": 190.0,
            "target_price": 225.0,
            "created_at": "2026-03-01T00:00:00+00:00",
        }
    )

    candles = {
        "NVDA": [
            {
                "timestamp": "2026-03-02T00:00:00+00:00",
                "low": 128.0,
                "high": 152.0,
                "close": 151.0,
            }
        ],
        "AAPL": [
            {
                "timestamp": "2026-03-02T00:00:00+00:00",
                "low": 188.0,
                "high": 202.0,
                "close": 189.0,
            }
        ],
    }
    prices = {"NVDA": 151.0, "AAPL": 189.0}

    first = settle_open_paper_trades(
        db,
        market="US",
        candles_by_symbol=candles,
        live_prices_by_symbol=prices,
    )
    assert first.checked_open_trades == 2
    assert first.settled_count == 2
    assert first.tp_hits == 1
    assert first.sl_hits == 1
    assert len(db.tables["kairo_paper_ledger"]) == 4

    nvda_rec = next(r for r in first.settled_trades if r.symbol == "NVDA")
    assert nvda_rec.exit_reason == "TP_HIT"
    assert nvda_rec.realized_r == pytest.approx(1.9925, rel=1e-4)
    assert nvda_rec.realized_pnl == pytest.approx(199.25, rel=1e-4)

    aapl_rec = next(r for r in first.settled_trades if r.symbol == "AAPL")
    assert aapl_rec.exit_reason == "SL_HIT"
    assert aapl_rec.realized_r == pytest.approx(-1.0095, rel=1e-4)
    assert aapl_rec.realized_pnl == pytest.approx(-50.475, rel=1e-4)

    # Strict idempotency: running a second time must settle 0 trades
    second = settle_open_paper_trades(
        db,
        market="US",
        candles_by_symbol=candles,
        live_prices_by_symbol=prices,
    )
    assert second.checked_open_trades == 0
    assert second.settled_count == 0
    assert len(db.tables["kairo_paper_ledger"]) == 4


def test_ledger_settle_endpoint_manual_trigger(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _FakeDB()
    monkeypatch.setattr(ledger_module, "get_supabase_admin", lambda: db)
    client = TestClient(app)
    cron_secret = get_settings().cron_secret
    headers = {"X-CRON-SECRET": cron_secret} if cron_secret else {}

    resp = client.post("/api/ledger/settle", json={"market": "US"}, headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["checked_open_trades"] == 0
    assert body["settled_count"] == 0


# ---------------------------------------------------------------------------
# 2. 6-Agent Telemetry, Per-Market Pooling, and Live/Replay API Tests
# ---------------------------------------------------------------------------


def test_scan_emits_six_agent_telemetry_and_per_market_pooling_and_live_replay_apis(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_db = _FakeDB()
    monkeypatch.setattr(jobs_module, "get_supabase_admin", lambda: fake_db)
    monkeypatch.setattr(telemetry_module, "get_supabase_admin", lambda: fake_db)
    monkeypatch.setattr(
        telemetry_module,
        "fetch_latest_price",
        lambda sym, _mkt, timeout=2.0: {"SPY": 594.2, "NVDA": 139.5, "AAPL": 228.1, "MSFT": 422.0}.get(sym, 100.0),
    )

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

    monkeypatch.setattr(
        jobs_module,
        "fetch_us_candles",
        lambda sym: passing_candles if sym == "NVDA" else failing_candles,
    )
    monkeypatch.setattr(
        jobs_module,
        "fetch_news_headlines",
        lambda sym, _m, max_items=5: [
            NewsHeadline(title=f"{sym} datacenter demand surges", publisher="Reuters")
        ],
    )
    monkeypatch.setattr(
        jobs_module,
        "fetch_latest_price",
        lambda _sym, _m: round(float(passing_candles[-1]["close"]) * 1.004, 2),
    )

    # Spy on fit_pooled_meta_model to verify strict per-market pooling ("US" only)
    pooled_calls: list[tuple[str, list[str]]] = []
    orig_fit_pooled = jobs_module.fit_pooled_meta_model

    def _spy_fit_pooled(universe: dict[str, Any], **kwargs: Any) -> Any:
        pooled_calls.append((str(kwargs.get("market")), sorted(universe.keys())))
        return orig_fit_pooled(universe, **kwargs)

    monkeypatch.setattr(jobs_module, "fit_pooled_meta_model", _spy_fit_pooled)

    class _FakeCatalystAgent:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        def analyze(self, signal: dict[str, Any], headlines: Any = None) -> CatalystReport:
            return CatalystReport(
                symbol=str(signal["symbol"]),
                catalyst_summary="Datacenter catalyst aligns with pullback.",
                bull_case=["Strong demand."],
                bear_case=["Macro rates."],
                invalidation_trigger=f"Close below {signal['stop_loss']}.",
                conviction_score=4,
                risk_flags=[],
                status="ok",
                model_used="gemini-2.5-flash",
            )

    monkeypatch.setattr(jobs_module, "CatalystAgent", _FakeCatalystAgent)

    client = TestClient(app)
    cron_secret = get_settings().cron_secret
    headers = {"X-Cron-Secret": cron_secret} if cron_secret else {}

    scan_resp = client.post(
        "/jobs/scan",
        json={"market": "US", "demo_mode": False, "symbols": ["NVDA", "INTC"]},
        headers=headers,
    )
    assert scan_resp.status_code == 200
    scan_data = scan_resp.json()
    assert scan_data["picks_created"] == 1
    assert scan_data["settlement"] is not None
    assert scan_data["settlement"]["checked_open_trades"] == 0

    # Verify per-market LightGBM pooling was called strictly for US
    assert pooled_calls == [("US", ["INTC", "NVDA"])]

    # Verify all 6 autonomous agents emitted structured telemetry into kairo_bot_logs
    parsed_events = [
        ev
        for row in fake_db.tables["kairo_bot_logs"]
        if (ev := extract_telemetry_event_from_log(row)) is not None
    ]
    emitted_agents = {ev.agent_id for ev in parsed_events}
    assert emitted_agents == set(AGENT_ORDER)
    for ev in parsed_events:
        assert ev.run_id == scan_data["run_id"]
        assert ev.formula != ""
        assert ev.summary != ""
        assert ev.timestamp != ""

    # Verify GET /api/telemetry/live
    live_resp = client.get("/api/telemetry/live")
    assert live_resp.status_code == 200
    live = live_resp.json()
    assert live["status"] == "ok"
    assert live["latest_run"]["run_id"] == scan_data["run_id"]
    assert [a["agent_id"] for a in live["agents"]] == list(AGENT_ORDER)
    assert live["macro_regime"]["us"]["regime"] == "BULL"
    assert len(live["quote_snapshot"]) == 4
    assert live["paper_ledger"]["open_positions_count"] == 0
    assert live["next_patrol"]["seconds_until_next"] >= 0

    # Verify GET /api/telemetry/replay returns the real database run
    replay_resp = client.get("/api/telemetry/replay")
    assert replay_resp.status_code == 200
    replay = replay_resp.json()
    assert replay["status"] == "ok"
    assert replay["source"] == "database"
    assert replay["run_id"] == scan_data["run_id"]
    assert replay["total_events"] == len(replay["events"])
    assert {e["agent_id"] for e in replay["events"]} == set(AGENT_ORDER)


def test_telemetry_replay_deterministic_fallback_when_db_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(telemetry_module, "get_supabase_admin", lambda: None)
    client = TestClient(app)

    replay_resp = client.get("/api/telemetry/replay")
    assert replay_resp.status_code == 200
    replay = replay_resp.json()
    assert replay["status"] == "ok"
    assert replay["source"] == "deterministic_replay"
    assert replay["total_events"] >= 6
    assert {e["agent_id"] for e in replay["events"]} == set(AGENT_ORDER)

    # Verify default CORS allowlist includes both Vercel frontend and localhost
    cfg = Settings(_env_file=None)  # type: ignore[call-arg]
    assert "https://kairo-delta-khaki.vercel.app" in cfg.resolved_cors_origins
    assert "http://localhost:3000" in cfg.resolved_cors_origins
