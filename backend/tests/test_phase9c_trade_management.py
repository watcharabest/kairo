from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from app.engine.execution_adapter import (
    AlpacaExecutionAdapter,
    BinanceCCXTExecutionAdapter,
    PaperExecutionAdapter,
    get_execution_adapter,
)
from app.engine.risk_ledger import compute_strategy_edge_metrics
from app.main import app
from app.routers import telemetry as telemetry_module
from app.services.settlement import (
    evaluate_position_settlement,
    settle_open_paper_trades,
)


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
                }
            ],
            "kairo_paper_ledger": [],
            "kairo_trade_picks": [],
            "kairo_bot_runs": [
                {"id": "run-be-001", "market": "US", "started_at": "2026-12-01T00:00:00+00:00"}
            ],
            "kairo_bot_logs": [],
        }

    def table(self, name: str) -> _FakeTable:
        return _FakeTable(name, self.tables)


def test_auto_breakeven_1r_rule_and_telemetry() -> None:
    db = _FakeDB()
    trade_id = str(uuid4())
    # Entry 100, SL 95 (1R = 5), TP 115 (3R), qty 20
    db.tables["kairo_paper_ledger"].append(
        {
            "id": str(uuid4()),
            "trade_id": trade_id,
            "symbol": "NVDA",
            "asset_class": "US",
            "event_type": "OPEN",
            "side": "LONG",
            "quantity": 20.0,
            "price": 100.0,
            "stop_loss": 95.0,
            "initial_stop_loss": 95.0,
            "target_price": 115.0,
            "entry_fee_usd": 0.0,
            "breakeven_armed": False,
            "strategy_name": "EMA_PULLBACK",
            "created_at": "2026-12-10T00:00:00+00:00",
        }
    )

    # Price reaches 105.5 (>= 100 + 5 = 1R), below TP 115
    summary = settle_open_paper_trades(
        db,
        market="US",
        candles_by_symbol={
            "NVDA": [
                {
                    "timestamp": "2026-12-10T04:00:00+00:00",
                    "low": 99.0,
                    "high": 105.5,
                    "close": 104.0,
                }
            ]
        },
        live_prices_by_symbol={"NVDA": 104.0},
        run_id="run-be-001",
    )

    assert summary.settled_count == 0
    assert summary.breakeven_armed_count == 1
    assert summary.breakeven_events[0]["new_stop_loss"] == pytest.approx(100.10, rel=1e-5)

    # OPEN row updated in DB
    open_row = db.tables["kairo_paper_ledger"][0]
    assert open_row["breakeven_armed"] is True
    assert open_row["stop_loss"] == pytest.approx(100.10, rel=1e-5)
    assert open_row["initial_stop_loss"] == 95.0

    # BREAKEVEN_ARMED telemetry logged
    be_logs = [
        r for r in db.tables["kairo_bot_logs"] if r.get("stage") == "breakeven_armed"
    ]
    assert len(be_logs) == 1
    assert be_logs[0]["meta"]["event_type"] == "BREAKEVEN_ARMED"

    # Subsequent stop-out at breakeven SL yields net PnL >= 0 after exit slippage
    summary_sl = settle_open_paper_trades(
        db,
        market="US",
        candles_by_symbol={
            "NVDA": [
                {
                    "timestamp": "2026-12-10T08:00:00+00:00",
                    "low": 100.05,
                    "high": 103.0,
                    "close": 100.2,
                }
            ]
        },
        live_prices_by_symbol={"NVDA": 100.2},
    )
    assert summary_sl.settled_count == 1
    assert summary_sl.sl_hits == 1
    assert summary_sl.settled_trades[0].realized_pnl >= 0.0


def test_time_stop_crypto_72h_and_us_168h() -> None:
    now = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)
    opened_73h_ago = (now - timedelta(hours=73)).isoformat()
    opened_169h_ago = (now - timedelta(hours=169)).isoformat()

    # Crypto held 73h and NOT in profit -> TIME_STOP
    crypto_dec = evaluate_position_settlement(
        entry_price=100.0,
        stop_loss=90.0,
        target_price=125.0,
        quantity=10.0,
        live_price=98.0,
        opened_at=opened_73h_ago,
        asset_class="CRYPTO",
        now=now,
    )
    assert crypto_dec.should_settle is True
    assert crypto_dec.event_type == "CLOSE_TIME_STOP"
    assert crypto_dec.exit_reason == "TIME_STOP"

    # US held 73h (< 168h) -> remains OPEN
    us_early = evaluate_position_settlement(
        entry_price=100.0,
        stop_loss=90.0,
        target_price=125.0,
        quantity=10.0,
        live_price=98.0,
        opened_at=opened_73h_ago,
        asset_class="US",
        now=now,
    )
    assert us_early.should_settle is False

    # US held 169h (> 168h) and NOT in profit -> TIME_STOP
    us_expired = evaluate_position_settlement(
        entry_price=100.0,
        stop_loss=90.0,
        target_price=125.0,
        quantity=10.0,
        live_price=99.0,
        opened_at=opened_169h_ago,
        asset_class="US",
        now=now,
    )
    assert us_expired.should_settle is True
    assert us_expired.event_type == "CLOSE_TIME_STOP"
    assert us_expired.exit_reason == "TIME_STOP"

    # US held 169h (> 168h) BUT IN PROFIT -> remains OPEN
    us_profitable = evaluate_position_settlement(
        entry_price=100.0,
        stop_loss=90.0,
        target_price=125.0,
        quantity=10.0,
        live_price=104.0,
        opened_at=opened_169h_ago,
        asset_class="US",
        now=now,
    )
    assert us_profitable.should_settle is False


def test_round_trip_crypto_fees_and_execution_adapter_contract() -> None:
    db = _FakeDB()
    adapter = get_execution_adapter(db, execution_mode="PAPER", asset_class="CRYPTO")
    assert isinstance(adapter, PaperExecutionAdapter)
    assert adapter.get_account_equity() == 10000.0

    fill = adapter.place_order(
        symbol="SOLUSDT",
        side="BUY",
        quantity=0.0,
        order_type="MARKET",
        stop_loss=150.0,
        take_profit=180.0,
        asset_class="CRYPTO",
        price=160.0,
        strategy_name="VOLATILITY_SQUEEZE",
        auto_size=True,
    )
    assert fill["status"] == "filled"
    assert fill["quantity"] == 10.0  # 1% of 10,000 = $100 / $10 stop = 10
    assert fill["fill_price"] == pytest.approx(160.128, rel=1e-5)
    assert fill["entry_fee_usd"] > 0.0
    assert fill["slippage_usd"] > 0.0

    # Settle at TP 180.0 -> net PnL deducts both entry_fee_usd and exit_fee_usd
    summary = settle_open_paper_trades(
        db,
        market="CRYPTO",
        candles_by_symbol={
            "SOLUSDT": [
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "low": 159.0,
                    "high": 181.0,
                    "close": 180.5,
                }
            ]
        },
        live_prices_by_symbol={"SOLUSDT": 180.5},
    )
    assert summary.settled_count == 1
    rec = summary.settled_trades[0]
    assert rec.entry_fee_usd == pytest.approx(fill["entry_fee_usd"], rel=1e-5)
    assert rec.exit_fee_usd > 0.0
    assert rec.slippage_usd > fill["slippage_usd"]

    # Live broker stubs must raise NotImplementedError in PAPER mode
    alpaca = AlpacaExecutionAdapter(enabled=False)
    binance = BinanceCCXTExecutionAdapter(enabled=False)
    for stub in (alpaca, binance):
        with pytest.raises(NotImplementedError, match="disabled in PAPER mode"):
            stub.place_order("NVDA", "BUY", 1.0)
        with pytest.raises(NotImplementedError, match="disabled in PAPER mode"):
            stub.cancel_order("ord-1")
        with pytest.raises(NotImplementedError, match="disabled in PAPER mode"):
            stub.get_account_equity()


def test_edge_metrics_endpoint_empty_and_populated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = _FakeDB()
    monkeypatch.setattr(telemetry_module, "get_supabase_admin", lambda: db)
    client = TestClient(app)

    # Empty state -> safe zeroed defaults
    empty_resp = client.get("/api/telemetry/edge-metrics")
    assert empty_resp.status_code == 200
    empty_data = empty_resp.json()
    assert empty_data["status"] == "ok"
    assert empty_data["total_closed_trades"] == 0
    assert empty_data["profit_factor"] == 0.0
    assert empty_data["expectancy_usd"] == 0.0
    assert empty_data["max_drawdown_pct"] == 0.0
    assert len(empty_data["strategies"]) == 3

    # Populate closed trades across both strategies
    db.tables["kairo_paper_ledger"].extend(
        [
            {
                "trade_id": "t-ema-1",
                "symbol": "NVDA",
                "asset_class": "US",
                "event_type": "OPEN",
                "price": 100.0,
                "quantity": 10.0,
                "initial_stop_loss": 95.0,
                "entry_fee_usd": 0.0,
                "strategy_name": "EMA_PULLBACK",
                "created_at": "2026-12-01T00:00:00Z",
            },
            {
                "trade_id": "t-ema-1",
                "symbol": "NVDA",
                "asset_class": "US",
                "event_type": "CLOSE_TP",
                "price": 115.0,
                "quantity": 10.0,
                "realized_pnl": 150.0,
                "realized_r": 3.0,
                "entry_fee_usd": 0.0,
                "exit_fee_usd": 0.0,
                "slippage_usd": 1.0,
                "strategy_name": "EMA_PULLBACK",
                "created_at": "2026-12-02T00:00:00Z",
            },
            {
                "trade_id": "t-sqz-1",
                "symbol": "BTCUSDT",
                "asset_class": "CRYPTO",
                "event_type": "OPEN",
                "price": 100.0,
                "quantity": 10.0,
                "initial_stop_loss": 95.0,
                "entry_fee_usd": 1.0,
                "strategy_name": "VOLATILITY_SQUEEZE",
                "created_at": "2026-12-03T00:00:00Z",
            },
            {
                "trade_id": "t-sqz-1",
                "symbol": "BTCUSDT",
                "asset_class": "CRYPTO",
                "event_type": "CLOSE_SL",
                "price": 95.0,
                "quantity": 10.0,
                "realized_pnl": -52.0,
                "realized_r": -1.04,
                "entry_fee_usd": 1.0,
                "exit_fee_usd": 0.95,
                "slippage_usd": 1.5,
                "strategy_name": "VOLATILITY_SQUEEZE",
                "created_at": "2026-12-04T00:00:00Z",
            },
        ]
    )

    pop_resp = client.get("/api/telemetry/edge-metrics")
    assert pop_resp.status_code == 200
    data = pop_resp.json()
    assert data["total_closed_trades"] == 2
    assert data["win_rate"] == 0.5
    assert data["profit_factor"] == pytest.approx(150.0 / 52.0, rel=1e-4)
    assert data["expectancy_usd"] == pytest.approx(49.0, rel=1e-4)
    assert data["total_fees_usd"] == pytest.approx(1.95, rel=1e-4)
    assert data["max_drawdown_pct"] > 0.0
    by_strat = {s["strategy_name"]: s for s in data["strategies"]}
    assert by_strat["EMA_PULLBACK"]["total_trades"] == 1
    assert by_strat["VOLATILITY_SQUEEZE"]["total_trades"] == 1
