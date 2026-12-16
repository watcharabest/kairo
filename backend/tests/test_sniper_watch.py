from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings, get_settings
from app.engine.sniper_watch import evaluate_pick_live_status
from app.engine.telemetry import extract_telemetry_event_from_log
from app.main import app
from app.routers import jobs as jobs_module
from app.routers import picks as picks_module
from app.routers import telemetry as telemetry_module
from app.services.market_data import clear_price_cache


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


def _make_bear_candles(count: int = 120, start: float = 600.0, step: float = -1.5) -> list[dict[str, Any]]:
    candles: list[dict[str, Any]] = []
    price = start
    for i in range(count):
        price = max(10.0, price + step)
        candles.append(
            {
                "timestamp": f"2026-01-{(i % 28) + 1:02d}T00:00:00+00:00",
                "open": price + 0.5,
                "high": price * 1.01,
                "low": price * 0.99,
                "close": price,
                "volume": 1_000_000.0,
            }
        )
    return candles


# ---------------------------------------------------------------------------
# 1. Gatekeeper BEAR Telemetry Tests
# ---------------------------------------------------------------------------


def test_gatekeeper_emits_reject_telemetry_on_bear_regime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_db = _FakeDB()
    monkeypatch.setattr(jobs_module, "get_supabase_admin", lambda: fake_db)
    monkeypatch.setattr(telemetry_module, "get_supabase_admin", lambda: fake_db)
    monkeypatch.setattr(
        jobs_module,
        "fetch_benchmark_candles",
        lambda _market: _make_bear_candles(120, start=600.0, step=-1.5),
    )

    client = TestClient(app)
    cron_secret = get_settings().cron_secret
    headers = {"X-Cron-Secret": cron_secret} if cron_secret else {}

    resp = client.post(
        "/jobs/scan",
        json={"market": "US", "demo_mode": False},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["regime_blocked"] is True
    assert body["regime"]["regime"] == "BEAR"
    assert body["regime"]["close"] is not None

    parsed_events = [
        ev
        for row in fake_db.tables["kairo_bot_logs"]
        if (ev := extract_telemetry_event_from_log(row)) is not None
    ]
    gatekeeper_events = [ev for ev in parsed_events if ev.agent_id == "gatekeeper"]
    assert len(gatekeeper_events) >= 1
    assert all(ev.state == "REJECT" for ev in gatekeeper_events)
    gk = gatekeeper_events[0]
    assert gk.state == "REJECT"
    assert gk.ticker == "SPY"
    assert gk.market == "MACRO"
    assert gk.formula == "EMA30 > EMA90"
    assert gk.metrics["ema30"] is not None
    assert gk.metrics["ema90"] is not None
    assert gk.metrics["close"] is not None
    assert gk.metrics["allow_longs"] is False
    assert gk.metrics["regime_blocked"] is True
    assert "BEAR" in gk.summary
    assert "longs blocked" in gk.summary

    # Live telemetry must report unit 02 Gatekeeper as REJECT (never IDLE)
    live_resp = client.get("/api/telemetry/live?include_quotes=false")
    assert live_resp.status_code == 200
    agents_by_id = {a["agent_id"]: a for a in live_resp.json()["agents"]}
    assert agents_by_id["gatekeeper"]["state"] == "REJECT"
    assert agents_by_id["gatekeeper"]["reject_count"] >= 1
    assert agents_by_id["gatekeeper"]["last_formula"] == "EMA30 > EMA90"


# ---------------------------------------------------------------------------
# 2. Live Pick Status Calculation & Picks API Enrichment Tests
# ---------------------------------------------------------------------------


def test_evaluate_pick_live_status_all_states() -> None:
    # Plan: entry 100-105, SL 95, TP 120
    # Case 1: IN_ZONE (middle & exact boundaries)
    ev_in = evaluate_pick_live_status(
        current_price=102.5, entry_low=100.0, entry_high=105.0, stop_loss=95.0, target_price=120.0
    )
    assert ev_in.live_status == "IN_ZONE"
    assert ev_in.distance_to_entry_pct == 0.0
    assert ev_in.is_actionable is True

    ev_low_edge = evaluate_pick_live_status(
        current_price=100.0, entry_low=100.0, entry_high=105.0, stop_loss=95.0
    )
    assert ev_low_edge.live_status == "IN_ZONE"

    ev_high_edge = evaluate_pick_live_status(
        current_price=105.0, entry_low=100.0, entry_high=105.0, stop_loss=95.0
    )
    assert ev_high_edge.live_status == "IN_ZONE"

    # Case 2: INVALIDATED (below SL & exact SL boundary)
    ev_inv = evaluate_pick_live_status(
        current_price=94.0, entry_low=100.0, entry_high=105.0, stop_loss=95.0
    )
    assert ev_inv.live_status == "INVALIDATED"
    assert ev_inv.distance_to_entry_pct == -6.0
    assert ev_inv.is_actionable is False

    ev_sl_edge = evaluate_pick_live_status(
        current_price=95.0, entry_low=100.0, entry_high=105.0, stop_loss=95.0
    )
    assert ev_sl_edge.live_status == "INVALIDATED"
    assert ev_sl_edge.is_actionable is False

    # Case 3: ABOVE_ZONE
    ev_above = evaluate_pick_live_status(
        current_price=110.25, entry_low=100.0, entry_high=105.0, stop_loss=95.0
    )
    assert ev_above.live_status == "ABOVE_ZONE"
    assert ev_above.distance_to_entry_pct == 5.0
    assert ev_above.is_actionable is False

    # Case 4: BELOW_ZONE
    ev_below = evaluate_pick_live_status(
        current_price=97.5, entry_low=100.0, entry_high=105.0, stop_loss=95.0
    )
    assert ev_below.live_status == "BELOW_ZONE"
    assert ev_below.distance_to_entry_pct == -2.5
    assert ev_below.is_actionable is False

    # Case 5: UNKNOWN (missing price)
    ev_unk = evaluate_pick_live_status(
        current_price=None, entry_low=100.0, entry_high=105.0, stop_loss=95.0
    )
    assert ev_unk.live_status == "UNKNOWN"
    assert ev_unk.distance_to_entry_pct is None
    assert ev_unk.is_actionable is False


def test_picks_api_enriches_live_pricing_and_blocks_actionable_below_sl(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_price_cache()
    fake_db = _FakeDB()
    fake_db.tables["kairo_trade_picks"].extend(
        [
            {
                "id": "pick-in-zone",
                "symbol": "NVDA",
                "market": "US",
                "strategy_name": "EMA20/50 Pullback",
                "win_prob": 70.0,
                "entry_low": 130.0,
                "entry_high": 132.0,
                "stop_loss": 125.0,
                "target_price": 148.0,
                "rr_ratio": 2.5,
                "gap_status": "ACTIONABLE",
                "status": "approved",
                "created_at": "2026-12-14T12:00:00+00:00",
            },
            {
                "id": "pick-broken-sl",
                "symbol": "MSFT",
                "market": "US",
                "strategy_name": "EMA20/50 Pullback",
                "win_prob": 68.0,
                "entry_low": 430.0,
                "entry_high": 435.0,
                "stop_loss": 420.0,
                "target_price": 465.0,
                "rr_ratio": 2.5,
                "gap_status": "ACTIONABLE",
                "status": "approved",
                "created_at": "2026-12-14T11:00:00+00:00",
            },
        ]
    )

    monkeypatch.setattr(picks_module, "get_supabase_admin", lambda: fake_db)
    monkeypatch.setattr(
        picks_module,
        "fetch_latest_prices_batch",
        lambda _keys, **_kw: {("NVDA", "US"): 131.0, ("MSFT", "US"): 418.0},
    )

    client = TestClient(app)
    resp = client.get("/api/picks")
    assert resp.status_code == 200
    picks = {p["id"]: p for p in resp.json()["picks"]}

    nvda = picks["pick-in-zone"]
    assert nvda["current_price"] == 131.0
    assert nvda["live_status"] == "IN_ZONE"
    assert nvda["distance_to_entry_pct"] == 0.0
    assert nvda["is_actionable"] is True
    assert nvda["gap_status"] == "ACTIONABLE"

    msft = picks["pick-broken-sl"]
    assert msft["current_price"] == 418.0
    assert msft["live_status"] == "INVALIDATED"
    assert msft["is_actionable"] is False
    # Never report ACTIONABLE when current_price <= stop_loss
    assert msft["gap_status"] == "INVALIDATED_GAP"
    assert msft["calculation_trace"]["gap"]["status"] == "INVALIDATED_GAP"


# ---------------------------------------------------------------------------
# 3. Sniper Watch Endpoint (POST /jobs/watch-approved) Idempotency Tests
# ---------------------------------------------------------------------------


def test_watch_approved_empty_returns_fast_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_db = _FakeDB()
    monkeypatch.setattr(jobs_module, "get_supabase_admin", lambda: fake_db)

    def _must_not_fetch(*_args: Any, **_kwargs: Any) -> dict[Any, Any]:
        raise AssertionError("Should not fetch prices when no approved picks exist")

    monkeypatch.setattr(jobs_module, "fetch_latest_prices_batch", _must_not_fetch)

    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, cron_secret="sniper-secret"  # type: ignore[call-arg]
    )
    try:
        client = TestClient(app)
        # Missing secret -> 401
        unauth = client.post("/jobs/watch-approved")
        assert unauth.status_code == 401

        resp = client.post(
            "/jobs/watch-approved",
            headers={"X-CRON-SECRET": "sniper-secret"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["watched"] == 0
        assert body["alerts_sent"] == 0
    finally:
        app.dependency_overrides.pop(get_settings, None)


def test_watch_approved_in_zone_and_invalidated_idempotency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_db = _FakeDB()
    fake_db.tables["kairo_trade_picks"].extend(
        [
            {
                "id": "pick-nvda",
                "symbol": "NVDA",
                "market": "US",
                "entry_low": 130.0,
                "entry_high": 132.0,
                "stop_loss": 125.0,
                "target_price": 148.0,
                "status": "approved",
                "entry_alert_sent_at": None,
                "invalidated_at": None,
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
            {
                "id": "pick-msft",
                "symbol": "MSFT",
                "market": "US",
                "entry_low": 430.0,
                "entry_high": 435.0,
                "stop_loss": 420.0,
                "target_price": 465.0,
                "status": "approved",
                "entry_alert_sent_at": None,
                "invalidated_at": None,
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
        ]
    )

    sent_alerts: list[dict[str, Any]] = []

    def _fake_sniper_alert(
        pick: dict[str, Any],
        *,
        alert_text: str,
        alert_kind: str,
        settings: Any,
        db: Any = None,
    ) -> dict[str, Any]:
        sent_alerts.append(
            {"symbol": pick["symbol"], "kind": alert_kind, "text": alert_text}
        )
        return {"status": "sent", "message_count": 1}

    monkeypatch.setattr(jobs_module, "get_supabase_admin", lambda: fake_db)
    monkeypatch.setattr(jobs_module, "dispatch_sniper_line_alert", _fake_sniper_alert)
    monkeypatch.setattr(
        jobs_module,
        "fetch_latest_prices_batch",
        lambda _keys, **_kw: {("NVDA", "US"): 131.25, ("MSFT", "US"): 419.50},
    )

    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, cron_secret="sniper-secret"  # type: ignore[call-arg]
    )
    try:
        client = TestClient(app)

        # First run: NVDA hits IN_ZONE (alert once), MSFT breaks SL (invalidated + alert once)
        r1 = client.post(
            "/jobs/watch-approved",
            headers={"X-CRON-SECRET": "sniper-secret"},
        )
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["watched"] == 2
        assert d1["alerts_sent"] == 2
        assert d1["entry_triggered"] == 1
        assert d1["invalidated"] == 1
        assert len(sent_alerts) == 2

        nvda_alert = next(a for a in sent_alerts if a["symbol"] == "NVDA")
        assert nvda_alert["kind"] == "sniper_entry_hit"
        assert "ENTRY ZONE HIT: NVDA at $131.25" in nvda_alert["text"]
        assert "Entry 130.00-132.00" in nvda_alert["text"]
        assert "SL 125.00" in nvda_alert["text"]
        assert "TP 148.00" in nvda_alert["text"]

        msft_alert = next(a for a in sent_alerts if a["symbol"] == "MSFT")
        assert msft_alert["kind"] == "sniper_invalidated"
        assert "PLAN INVALIDATED: MSFT broke SL" in msft_alert["text"]

        # Verify DB state updated
        picks_by_id = {p["id"]: p for p in fake_db.tables["kairo_trade_picks"]}
        assert picks_by_id["pick-nvda"]["entry_alert_sent_at"] is not None
        assert picks_by_id["pick-nvda"]["status"] == "approved"
        assert picks_by_id["pick-msft"]["status"] == "invalidated"
        assert picks_by_id["pick-msft"]["invalidated_at"] is not None

        # Second run: NVDA is still IN_ZONE -> must NOT spam; MSFT is invalidated -> not watched
        r2 = client.post(
            "/jobs/watch-approved",
            headers={"X-CRON-SECRET": "sniper-secret"},
        )
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["watched"] == 1
        assert d2["alerts_sent"] == 0
        assert d2["entry_triggered"] == 0
        assert d2["invalidated"] == 0
        assert d2["results"][0]["symbol"] == "NVDA"
        assert d2["results"][0]["action"] == "already_alerted"
        assert len(sent_alerts) == 2  # Strictly unchanged!
    finally:
        app.dependency_overrides.pop(get_settings, None)


# ---------------------------------------------------------------------------
# 4. Hotfix v0.7.1: Cancel / Stop Watch & Auto-Expiry Guard Tests
# ---------------------------------------------------------------------------


def test_cancel_approved_pick_stops_sniper_watch_and_preserves_paper_ledger(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_db = _FakeDB()
    now_iso = datetime.now(timezone.utc).isoformat()
    fake_db.tables["kairo_trade_picks"].extend(
        [
            {
                "id": "pick-cancel-1",
                "run_id": "run-1",
                "symbol": "NVDA",
                "market": "US",
                "entry_low": 130.0,
                "entry_high": 132.0,
                "stop_loss": 125.0,
                "target_price": 148.0,
                "status": "approved",
                "approved_at": now_iso,
                "created_at": now_iso,
            },
            {
                "id": "pick-pending-1",
                "run_id": "run-1",
                "symbol": "AAPL",
                "market": "US",
                "entry_low": 220.0,
                "entry_high": 225.0,
                "stop_loss": 212.0,
                "target_price": 245.0,
                "status": "pending",
                "created_at": now_iso,
            },
        ]
    )
    fake_db.tables["kairo_paper_ledger"].append(
        {
            "id": "ledger-1",
            "trade_id": "trade-1",
            "pick_id": "pick-cancel-1",
            "symbol": "NVDA",
            "asset_class": "US",
            "event_type": "OPEN",
            "side": "LONG",
            "quantity": 10.0,
            "price": 131.0,
        }
    )

    monkeypatch.setattr(picks_module, "get_supabase_admin", lambda: fake_db)
    monkeypatch.setattr(jobs_module, "get_supabase_admin", lambda: fake_db)
    monkeypatch.setattr(
        jobs_module,
        "fetch_latest_prices_batch",
        lambda _keys, **_kw: {("NVDA", "US"): 131.0},
    )

    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, cron_secret="sniper-secret"  # type: ignore[call-arg]
    )
    try:
        client = TestClient(app)

        # Cancel pending pick -> 409
        r_pending = client.post("/api/picks/pick-pending-1/cancel")
        assert r_pending.status_code == 409

        # Cancel approved pick -> 200 archived
        r_cancel = client.post("/api/picks/pick-cancel-1/cancel")
        assert r_cancel.status_code == 200
        assert r_cancel.json()["status"] == "archived"

        # Idempotent repeat cancel -> 200 archived
        r_repeat = client.post("/api/picks/pick-cancel-1/cancel")
        assert r_repeat.status_code == 200
        assert r_repeat.json()["status"] == "archived"

        # Paper ledger untouched
        assert len(fake_db.tables["kairo_paper_ledger"]) == 1
        assert fake_db.tables["kairo_paper_ledger"][0]["event_type"] == "OPEN"

        # Subsequent watch-approved skips cancelled/archived pick
        r_watch = client.post(
            "/jobs/watch-approved",
            headers={"X-CRON-SECRET": "sniper-secret"},
        )
        assert r_watch.status_code == 200
        assert r_watch.json()["watched"] == 0
        assert r_watch.json()["alerts_sent"] == 0
    finally:
        app.dependency_overrides.pop(get_settings, None)


def test_watch_approved_auto_expires_stale_ttl_without_line_alert(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_db = _FakeDB()
    stale_iso = (datetime.now(timezone.utc) - timedelta(hours=80)).isoformat()
    fake_db.tables["kairo_trade_picks"].append(
        {
            "id": "pick-stale-1",
            "run_id": "run-stale",
            "symbol": "MSFT",
            "market": "US",
            "entry_low": 430.0,
            "entry_high": 435.0,
            "stop_loss": 420.0,
            "target_price": 465.0,
            "status": "approved",
            "entry_alert_sent_at": None,
            "invalidated_at": None,
            "approved_at": stale_iso,
            "created_at": stale_iso,
        }
    )

    sent_alerts: list[dict[str, Any]] = []
    monkeypatch.setattr(jobs_module, "get_supabase_admin", lambda: fake_db)
    monkeypatch.setattr(
        jobs_module,
        "dispatch_sniper_line_alert",
        lambda *a, **kw: sent_alerts.append({"a": a, "kw": kw}) or {"status": "sent"},
    )
    monkeypatch.setattr(
        jobs_module,
        "fetch_latest_prices_batch",
        lambda _keys, **_kw: {("MSFT", "US"): 432.0},
    )

    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, cron_secret="sniper-secret", sniper_watch_ttl_hours=72.0  # type: ignore[call-arg]
    )
    try:
        client = TestClient(app)
        r1 = client.post(
            "/jobs/watch-approved",
            headers={"X-CRON-SECRET": "sniper-secret"},
        )
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["watched"] == 1
        assert d1["expired"] == 1
        assert d1["alerts_sent"] == 0
        assert d1["results"][0]["action"] == "expired_ttl"
        assert fake_db.tables["kairo_trade_picks"][0]["status"] == "expired"
        assert len(sent_alerts) == 0

        # Next run must not watch it again
        r2 = client.post(
            "/jobs/watch-approved",
            headers={"X-CRON-SECRET": "sniper-secret"},
        )
        assert r2.status_code == 200
        assert r2.json()["watched"] == 0
    finally:
        app.dependency_overrides.pop(get_settings, None)


def test_watch_approved_auto_expires_target_already_hit_long_and_short(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_db = _FakeDB()
    now_iso = datetime.now(timezone.utc).isoformat()
    fake_db.tables["kairo_trade_picks"].extend(
        [
            {
                "id": "pick-long-tp",
                "run_id": "run-tp",
                "symbol": "NVDA",
                "market": "US",
                "side": "LONG",
                "entry_low": 130.0,
                "entry_high": 132.0,
                "stop_loss": 125.0,
                "target_price": 148.0,
                "status": "approved",
                "entry_alert_sent_at": None,
                "invalidated_at": None,
                "approved_at": now_iso,
                "created_at": now_iso,
            },
            {
                "id": "pick-short-tp",
                "run_id": "run-tp",
                "symbol": "ORCL",
                "market": "US",
                "side": "SHORT",
                "entry_low": 104.0,
                "entry_high": 107.0,
                "stop_loss": 117.0,
                "target_price": 75.0,
                "status": "approved",
                "entry_alert_sent_at": None,
                "invalidated_at": None,
                "approved_at": now_iso,
                "created_at": now_iso,
            },
        ]
    )

    sent_alerts: list[dict[str, Any]] = []
    monkeypatch.setattr(jobs_module, "get_supabase_admin", lambda: fake_db)
    monkeypatch.setattr(
        jobs_module,
        "dispatch_sniper_line_alert",
        lambda *a, **kw: sent_alerts.append({"a": a, "kw": kw}) or {"status": "sent"},
    )
    monkeypatch.setattr(
        jobs_module,
        "fetch_latest_prices_batch",
        lambda _keys, **_kw: {("NVDA", "US"): 150.0, ("ORCL", "US"): 74.0},
    )

    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, cron_secret="sniper-secret"  # type: ignore[call-arg]
    )
    try:
        client = TestClient(app)
        r1 = client.post(
            "/jobs/watch-approved",
            headers={"X-CRON-SECRET": "sniper-secret"},
        )
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["watched"] == 2
        assert d1["expired"] == 2
        assert d1["alerts_sent"] == 0
        assert all(res["action"] == "expired_target_hit" for res in d1["results"])
        assert all(p["status"] == "expired" for p in fake_db.tables["kairo_trade_picks"])
        assert len(sent_alerts) == 0

        r2 = client.post(
            "/jobs/watch-approved",
            headers={"X-CRON-SECRET": "sniper-secret"},
        )
        assert r2.status_code == 200
        assert r2.json()["watched"] == 0
    finally:
        app.dependency_overrides.pop(get_settings, None)


def test_watch_approved_emits_sniper_heartbeat_when_active(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_db = _FakeDB()
    now_iso = datetime.now(timezone.utc).isoformat()
    fake_db.tables["kairo_trade_picks"].append(
        {
            "id": "pick-hb-1",
            "run_id": "run-hb-1",
            "symbol": "SOLUSDT",
            "market": "CRYPTO",
            "entry_low": 140.0,
            "entry_high": 145.0,
            "stop_loss": 132.0,
            "target_price": 165.0,
            "status": "approved",
            "entry_alert_sent_at": None,
            "invalidated_at": None,
            "approved_at": now_iso,
            "created_at": now_iso,
        }
    )

    monkeypatch.setattr(jobs_module, "get_supabase_admin", lambda: fake_db)
    monkeypatch.setattr(
        jobs_module,
        "fetch_latest_prices_batch",
        lambda _keys, **_kw: {("SOLUSDT", "CRYPTO"): 150.0},
    )

    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, cron_secret="sniper-secret"  # type: ignore[call-arg]
    )
    try:
        client = TestClient(app)
        resp = client.post(
            "/jobs/watch-approved",
            headers={"X-Cron-Secret": "sniper-secret"},
        )
        assert resp.status_code == 200
        assert resp.json()["watched"] == 1
        hb_logs = [
            row
            for row in fake_db.tables["kairo_bot_logs"]
            if row.get("stage") == "sniper_watch_heartbeat"
        ]
        assert len(hb_logs) == 1
        assert hb_logs[0]["meta"]["telemetry"]["agent_id"] == "catalyst"
    finally:
        app.dependency_overrides.pop(get_settings, None)
