from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
import pandas as pd
import pytest

from app.core.config import Settings, get_settings
from app.engine.execution_adapter import PaperExecutionAdapter
from app.engine.post_mortem import (
    MISTAKE_CATEGORIES,
    analyze_closed_trade_forensics,
)
from app.engine.proximity_radar import rank_proximity_candidates
from app.engine.risk_ledger import compute_strategy_edge_metrics
from app.engine.rules.shadow_lab import (
    evaluate_lab_bear_breakdown,
    evaluate_lab_crypto_mr_4h,
    evaluate_lab_near_miss,
)
from app.engine.telemetry import extract_telemetry_event_from_log
from app.engine.universe_screener import (
    screen_crypto_universe,
    screen_us_universe,
)
from app.main import app
from app.routers import jobs as jobs_module
from app.services.gemini_router import (
    GeminiCallTelemetry,
    GeminiQuotaExhaustedError,
    StructuredGenerationResult,
    Tier,
)
from app.services.reflective_coach import (
    ReflectiveMemoryService,
    TradeLessonOutput,
    reset_post_mortem_llm_budget,
)
from app.services.settlement import settle_open_paper_trades
from app.services.shadow_ledger import (
    get_open_shadow_positions,
    get_open_shadow_symbols,
    open_shadow_position,
    settle_shadow_positions,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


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
            "kairo_shadow_ledger": [],
            "kairo_agent_memory": [],
            "kairo_trade_picks": [],
            "kairo_bot_runs": [],
            "kairo_bot_logs": [],
            "kairo_proximity_radar": [],
        }

    def table(self, name: str) -> _FakeTable:
        return _FakeTable(name, self.tables)


def test_migration_011_idempotent_ddl_and_zero_emojis() -> None:
    mig_path = REPO_ROOT / "supabase" / "migrations" / "011_kairo_v080_shadow_lab_and_cleanup.sql"
    assert mig_path.exists()
    sql = mig_path.read_text(encoding="utf-8")
    for token in (
        "kairo_proximity_radar_strategy_check",
        "EMA_PULLBACK_SHORT",
        "kairo_paper_ledger_side_check",
        "committee_rejected",
        "cro_rejected",
        "CREATE TABLE IF NOT EXISTS public.kairo_shadow_ledger",
        "SHADOW_CORE",
        "SHADOW_LAB",
        "kairo_agent_memory_ledger_tier_check",
        "kairo_agent_memory_rule_source_check",
    ):
        assert token in sql
    assert all(ord(ch) < 0x1F300 for ch in sql)


def test_short_side_paper_ledger_persistence_and_settlement() -> None:
    db = _FakeDB()
    adapter = PaperExecutionAdapter(db)
    fill = adapter.place_order(
        symbol="SOLUSDT",
        side="SELL",
        quantity=10.0,
        stop_loss=110.0,
        take_profit=85.0,
        asset_class="CRYPTO",
        price=100.0,
        strategy_name="EMA_PULLBACK_SHORT",
    )
    assert fill["status"] == "filled"
    assert db.tables["kairo_paper_ledger"][0]["side"] == "SHORT"

    summary = settle_open_paper_trades(
        db,
        market="CRYPTO",
        candles_by_symbol={
            "SOLUSDT": [
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "open": 98.0,
                    "high": 101.0,
                    "low": 84.0,
                    "close": 85.0,
                }
            ]
        },
        live_prices_by_symbol={"SOLUSDT": 85.0},
    )
    assert summary.settled_count == 1
    assert summary.tp_hits == 1
    assert summary.settled_trades[0].realized_pnl > 0.0
    close_row = [r for r in db.tables["kairo_paper_ledger"] if r["event_type"] == "CLOSE_TP"][0]
    assert close_row["side"] == "SHORT"


def test_edge_analytics_preserves_ema_pullback_short_bucket() -> None:
    events = [
        {
            "trade_id": "s-1",
            "symbol": "BTCUSDT",
            "asset_class": "CRYPTO",
            "event_type": "OPEN",
            "side": "SHORT",
            "price": 100.0,
            "quantity": 10.0,
            "initial_stop_loss": 105.0,
            "strategy_name": "EMA_PULLBACK_SHORT",
            "created_at": "2026-12-01T00:00:00Z",
        },
        {
            "trade_id": "s-1",
            "symbol": "BTCUSDT",
            "asset_class": "CRYPTO",
            "event_type": "CLOSE_TP",
            "side": "SHORT",
            "price": 90.0,
            "quantity": 10.0,
            "realized_pnl": 100.0,
            "strategy_name": "EMA_PULLBACK_SHORT",
            "created_at": "2026-12-02T00:00:00Z",
        },
    ]
    edge = compute_strategy_edge_metrics(events)
    by_strat = {s.strategy_name: s for s in edge.strategies}
    assert "EMA_PULLBACK_SHORT" in by_strat
    assert by_strat["EMA_PULLBACK_SHORT"].total_trades == 1
    assert by_strat["EMA_PULLBACK_SHORT"].avg_r_multiple == pytest.approx(2.0, rel=1e-4)
    assert by_strat["EMA_PULLBACK"].total_trades == 0


def test_regime_aware_bear_screener_split_us_and_crypto() -> None:
    idx = pd.date_range("2026-01-01", periods=25, freq="D", tz="UTC")
    cols: dict[tuple[str, str], list[float]] = {}
    tickers = [f"DOWN{i}" for i in range(10)] + [f"UP{i}" for i in range(10)]
    for sym in tickers:
        is_down = sym.startswith("DOWN")
        closes = [100.0 * (0.992 ** i if is_down else 1.008 ** i) for i in range(25)]
        cols[(sym, "Open")] = [c * 1.002 for c in closes]
        cols[(sym, "High")] = [c * 1.01 for c in closes]
        cols[(sym, "Low")] = [c * 0.99 for c in closes]
        cols[(sym, "Close")] = closes
        cols[(sym, "Volume")] = [2_000_000.0] * 25
    df = pd.DataFrame(cols, index=idx)
    df.columns = pd.MultiIndex.from_tuples(df.columns)

    bear_assets, _ = screen_us_universe(
        tickers, top_n=10, downloader=lambda **_kw: df, regime="BEAR"
    )
    down_count = sum(1 for a in bear_assets if a.symbol.startswith("DOWN"))
    assert down_count == 7  # 70% bear cohort, 30% leaders

    crypto_payload = []
    for i in range(10):
        crypto_payload.append(
            {
                "symbol": f"BEAR{i}USDT",
                "lastPrice": "10.0",
                "openPrice": "10.3",
                "highPrice": "10.4",
                "lowPrice": "9.8",
                "quoteVolume": str(100_000_000.0 + i * 1_000_000.0),
                "priceChangePercent": "-3.0",
            }
        )
        crypto_payload.append(
            {
                "symbol": f"BULL{i}USDT",
                "lastPrice": "10.0",
                "openPrice": "9.2",
                "highPrice": "10.2",
                "lowPrice": "9.1",
                "quoteVolume": str(100_000_000.0 + i * 1_000_000.0),
                "priceChangePercent": "8.0",
            }
        )
    c_assets, _ = screen_crypto_universe(
        top_n=10,
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, json=crypto_payload)),
        regime="BEAR",
    )
    assert sum(1 for a in c_assets if a.symbol.startswith("BEAR")) == 7


def test_proximity_radar_balances_crypto_and_us_by_distance_atr() -> None:
    candidates = [
        {"symbol": f"US{i}", "market": "US", "distance_pct": 0.2 + i * 0.1, "distance_atr": 0.2 + i * 0.1, "proximity_score": 95.0, "regime_aligned": True}
        for i in range(5)
    ] + [
        {"symbol": f"CR{i}USDT", "market": "CRYPTO", "distance_pct": 1.5 + i * 0.2, "distance_atr": 0.5 + i * 0.1, "proximity_score": 82.0, "regime_aligned": True}
        for i in range(4)
    ]
    balanced = rank_proximity_candidates(candidates, limit=5, balance_markets=True)
    assert len(balanced) == 5
    crypto_n = sum(1 for r in balanced if r["market"] == "CRYPTO")
    us_n = sum(1 for r in balanced if r["market"] == "US")
    assert crypto_n == 3
    assert us_n == 2


def test_shadow_lab_rules_mr_breakdown_and_near_miss() -> None:
    # 1. LAB_CRYPTO_MR_4H: oversold crash below BB lower
    mr_candles: list[dict[str, Any]] = []
    price = 100.0
    for i in range(60):
        price = price * (1.0005 if i < 55 else 0.94)
        mr_candles.append(
            {
                "timestamp": f"2026-01-{(i % 28) + 1:02d}T00:00:00+00:00",
                "open": price * 1.005,
                "high": price * 1.01,
                "low": price * 0.99,
                "close": price,
                "volume": 1_000_000.0,
            }
        )
    mr_plan = evaluate_lab_crypto_mr_4h("SOLUSDT", "CRYPTO", mr_candles, regime="BULL")
    assert mr_plan is not None
    assert mr_plan["sleeve_code"] == "LAB_CRYPTO_MR_4H"
    assert mr_plan["side"] == "LONG"
    assert mr_plan["max_hold_hours"] == 24.0
    assert evaluate_lab_crypto_mr_4h("SOLUSDT", "CRYPTO", mr_candles, regime="BEAR") is None

    # 2. LAB_BEAR_BREAKDOWN: tight compression then high-volume breakdown below Donchian20
    bd_candles: list[dict[str, Any]] = []
    p = 200.0
    for i in range(65):
        if i < 40:
            p = p * 0.995
            vol = 1_000_000.0
            spread = 0.012
        elif i < 64:
            p = p * (1.0005 if i % 2 == 0 else 0.9995)
            vol = 1_000_000.0
            spread = 0.002
        else:
            p = p * 0.94
            vol = 2_000_000.0
            spread = 0.015
        bd_candles.append(
            {
                "timestamp": f"2026-01-{(i % 28) + 1:02d}T00:00:00+00:00",
                "open": p * (1.0 + spread * 0.5),
                "high": p * (1.0 + spread),
                "low": p * (1.0 - spread),
                "close": p,
                "volume": vol,
            }
        )
    bd_plan = evaluate_lab_bear_breakdown("AVAXUSDT", "CRYPTO", bd_candles, regime="BEAR")
    assert bd_plan is not None
    assert bd_plan["sleeve_code"] == "LAB_BEAR_BREAKDOWN"
    assert bd_plan["side"] == "SHORT"
    assert evaluate_lab_bear_breakdown("AVAXUSDT", "CRYPTO", bd_candles, regime="BULL") is None

    # 3. LAB_NEAR_MISS: US-only (Crypto pruned in v0.8.2)
    assert (
        evaluate_lab_near_miss(
            [
                {
                    "symbol": "SOLUSDT",
                    "market": "CRYPTO",
                    "strategy": "EMA_PULLBACK",
                    "side": "LONG",
                    "distance_pct": 0.8,
                    "regime_aligned": False,
                }
            ],
            {"SOLUSDT": mr_candles},
            market="CRYPTO",
            regime="BEAR",
            limit=2,
        )
        == []
    )
    nm_list = evaluate_lab_near_miss(
        [
            {
                "symbol": "AAPL",
                "market": "US",
                "strategy": "EMA_PULLBACK",
                "side": "LONG",
                "distance_pct": 0.8,
                "regime_aligned": False,
            }
        ],
        {"AAPL": mr_candles},
        market="US",
        regime="BEAR",
        limit=2,
    )
    assert len(nm_list) == 1
    assert nm_list[0]["sleeve_code"] == "LAB_NEAR_MISS"
    assert nm_list[0]["failed_soft_gate"] == "REGIME_HOLD"


def test_shadow_ledger_caps_isolation_and_zombie_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = _FakeDB()
    cfg = Settings(_env_file=None, shadow_lab_max_open=8, shadow_lab_risk_pct=0.005)  # type: ignore[call-arg]

    # Open 9 distinct LAB positions -> must cap at 8, and never touch kairo_paper_ledger
    for i in range(9):
        plan = {
            "symbol": f"COIN{i}USDT",
            "market": "CRYPTO",
            "side": "LONG",
            "trigger_price": 100.0,
            "stop_loss": 95.0,
            "target_price": 107.5,
            "rr_ratio": 1.5,
            "max_hold_hours": 24.0,
        }
        open_shadow_position(
            db,
            tier="SHADOW_LAB",
            sleeve_code="LAB_CRYPTO_MR_4H",
            plan=plan,
            run_id="run-1",
            entry_context={"regime": "BEAR"},
            settings=cfg,
            enforce_portfolio_guard=False,
        )
    assert len(get_open_shadow_positions(db, tier="SHADOW_LAB")) == 8
    assert len(db.tables["kairo_paper_ledger"]) == 0

    # Duplicate symbol in same tier blocked
    dup = open_shadow_position(
        db,
        tier="SHADOW_LAB",
        sleeve_code="LAB_NEAR_MISS",
        plan={
            "symbol": "COIN0USDT",
            "market": "CRYPTO",
            "side": "LONG",
            "trigger_price": 100.0,
            "stop_loss": 95.0,
            "target_price": 107.5,
        },
        run_id="run-1",
        entry_context={},
        settings=cfg,
    )
    assert dup is None

    # Zombie guard returns open shadow symbols
    zombies = get_open_shadow_symbols(db, market="CRYPTO")
    assert "COIN0USDT" in zombies

    # Verify run_market_scan fetches zombie symbol candles even when absent from watchlist
    fetched_syms: list[str] = []
    bear_candles = jobs_module._generate_downtrend_candles(100.0, total_bars=120)
    monkeypatch.setattr(jobs_module, "get_supabase_admin", lambda: db)
    monkeypatch.setattr(jobs_module, "fetch_benchmark_candles", lambda _m: bear_candles)
    monkeypatch.setattr(
        jobs_module,
        "fetch_crypto_candles",
        lambda sym: fetched_syms.append(sym) or bear_candles,
    )
    monkeypatch.setattr(jobs_module, "fetch_binance_funding_rates", lambda: {})

    client = TestClient(app)
    cron_secret = get_settings().cron_secret
    headers = {"X-Cron-Secret": cron_secret} if cron_secret else {}
    resp = client.post(
        "/jobs/scan",
        json={"market": "CRYPTO", "demo_mode": False, "symbols": ["BTCUSDT"]},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "COIN0USDT" in fetched_syms
    assert body["shadow"]["zombie_symbols_added"] >= 1
    assert body["scanned"] == len(set(fetched_syms))
    assert "funnel" in body
    assert body["funnel"]["regime"] == "BEAR"

    # Gatekeeper must emit exactly 1 REJECT (no double-reject) and all 8 agents present
    parsed = [
        ev
        for row in db.tables["kairo_bot_logs"]
        if (ev := extract_telemetry_event_from_log(row)) is not None
    ]
    gk_rejects = [ev for ev in parsed if ev.agent_id == "gatekeeper" and ev.state == "REJECT"]
    assert len(gk_rejects) == 1
    assert len({ev.agent_id for ev in parsed}) == 8


def test_post_mortem_all_8_categories_and_bounded_llm_caps() -> None:
    t0 = "2026-12-10T00:00:00+00:00"
    t1 = "2026-12-10T04:00:00+00:00"
    t2 = "2026-12-11T00:00:00+00:00"

    # 1. GOOD_EXECUTION
    r_good = analyze_closed_trade_forensics(
        symbol="NVDA", asset_class="US", side="LONG", strategy="EMA_PULLBACK",
        entry_price=100.0, exit_price=112.5, initial_stop_loss=95.0, target_price=112.5,
        exit_reason="TP_HIT", realized_r=2.5, realized_pnl=250.0, opened_at=t0, closed_at=t2,
    )
    assert r_good.mistake_category == "GOOD_EXECUTION"

    # 2. BAD_RR_REALIZATION
    r_bad_rr = analyze_closed_trade_forensics(
        symbol="NVDA", asset_class="US", side="LONG", strategy="EMA_PULLBACK",
        entry_price=100.0, exit_price=102.0, initial_stop_loss=95.0, target_price=112.5,
        exit_reason="TP_HIT", realized_r=0.4, realized_pnl=40.0, opened_at=t0, closed_at=t2,
        entry_context={"planned_rr": 2.5},
    )
    assert r_bad_rr.mistake_category == "BAD_RR_REALIZATION"

    # 3. REGIME_HEADWIND
    r_reg = analyze_closed_trade_forensics(
        symbol="BTCUSDT", asset_class="CRYPTO", side="LONG", strategy="LAB_NEAR_MISS",
        entry_price=100.0, exit_price=95.0, initial_stop_loss=95.0, target_price=107.5,
        exit_reason="SL_HIT", realized_r=-1.0, realized_pnl=-50.0, opened_at=t0, closed_at=t1,
        entry_context={"regime": "BEAR", "regime_aligned": False}, current_regime="BEAR",
    )
    assert r_reg.mistake_category == "REGIME_HEADWIND"

    # 4. FUNDING_DRAG
    r_fund = analyze_closed_trade_forensics(
        symbol="ETHUSDT", asset_class="CRYPTO", side="LONG", strategy="LAB_CRYPTO_MR_4H",
        entry_price=100.0, exit_price=99.0, initial_stop_loss=95.0, target_price=107.5,
        exit_reason="TIME_STOP", realized_r=-0.2, realized_pnl=-10.0, opened_at=t0, closed_at=t2,
        entry_context={"funding_rate": 0.0004, "regime": "BULL", "regime_aligned": True},
    )
    assert r_fund.mistake_category == "FUNDING_DRAG"

    # 5. GAVE_BACK_PROFIT
    r_gbp = analyze_closed_trade_forensics(
        symbol="SOLUSDT", asset_class="CRYPTO", side="LONG", strategy="EMA_PULLBACK",
        entry_price=100.0, exit_price=95.0, initial_stop_loss=95.0, target_price=112.5,
        exit_reason="SL_HIT", realized_r=-1.0, realized_pnl=-100.0, opened_at=t0, closed_at=t2,
        candles=[{"timestamp": t1, "high": 105.0, "low": 94.5, "close": 95.0}],
    )
    assert r_gbp.mistake_category == "GAVE_BACK_PROFIT"
    assert r_gbp.mfe_r >= 1.0

    # 6. STOP_TOO_TIGHT
    r_tight = analyze_closed_trade_forensics(
        symbol="SOLUSDT", asset_class="CRYPTO", side="LONG", strategy="LAB_CRYPTO_MR_4H",
        entry_price=100.0, exit_price=95.0, initial_stop_loss=95.0, target_price=107.5,
        exit_reason="SL_HIT", realized_r=-1.0, realized_pnl=-50.0, opened_at=t0, closed_at=t1,
        entry_context={"atr14": 6.0},
    )
    assert r_tight.mistake_category == "STOP_TOO_TIGHT"

    # 7. FAKEOUT
    r_fake = analyze_closed_trade_forensics(
        symbol="SOLUSDT", asset_class="CRYPTO", side="LONG", strategy="EMA_PULLBACK",
        entry_price=100.0, exit_price=95.0, initial_stop_loss=95.0, target_price=112.5,
        exit_reason="SL_HIT", realized_r=-1.0, realized_pnl=-100.0, opened_at=t0, closed_at=t1,
        candles=[{"timestamp": t1, "high": 100.5, "low": 94.5, "close": 95.0}],
        entry_context={"atr14": 3.0},
    )
    assert r_fake.mistake_category == "FAKEOUT"

    # 8. TIME_DECAY
    r_time = analyze_closed_trade_forensics(
        symbol="AAPL", asset_class="US", side="LONG", strategy="EMA_PULLBACK",
        entry_price=100.0, exit_price=99.5, initial_stop_loss=95.0, target_price=112.5,
        exit_reason="TIME_STOP", realized_r=-0.1, realized_pnl=-10.0, opened_at=t0, closed_at=t2,
    )
    assert r_time.mistake_category == "TIME_DECAY"

    # 9. BREAKEVEN_PROTECTED (both explicit breakeven_armed and MFE >= 1.0R near-zero SL_HIT)
    r_be_armed = analyze_closed_trade_forensics(
        symbol="SOLUSDT", asset_class="CRYPTO", side="SHORT", strategy="EMA_PULLBACK_SHORT",
        entry_price=100.0, exit_price=99.98, initial_stop_loss=105.0, target_price=87.5,
        exit_reason="SL_HIT", realized_r=0.0044, realized_pnl=0.20, opened_at=t0, closed_at=t2,
        candles=[{"timestamp": t1, "high": 100.0, "low": 94.5, "close": 95.0}],
        breakeven_armed=True,
    )
    assert r_be_armed.mistake_category == "BREAKEVEN_PROTECTED"
    assert r_be_armed.forensics["breakeven_armed"] is True

    r_be_inferred = analyze_closed_trade_forensics(
        symbol="ETHUSDT", asset_class="CRYPTO", side="SHORT", strategy="EMA_PULLBACK_SHORT",
        entry_price=100.0, exit_price=99.98, initial_stop_loss=105.0, target_price=87.5,
        exit_reason="SL_HIT", realized_r=0.0042, realized_pnl=0.20, opened_at=t0, closed_at=t2,
        candles=[{"timestamp": t1, "high": 100.5, "low": 93.0, "close": 94.0}],
        breakeven_armed=False,
    )
    assert r_be_inferred.mistake_category == "BREAKEVEN_PROTECTED"
    assert len(MISTAKE_CATEGORIES) == 9

    # Stage 1 persists even on LLM quota failure + Stage 2 respects per-scan cap & tier isolation
    reset_post_mortem_llm_budget()
    db = _FakeDB()
    calls = {"n": 0}

    class _CountingRouter:
        def generate_structured(self, tier: Tier, *_a: Any, **_kw: Any) -> StructuredGenerationResult[TradeLessonOutput]:
            assert tier == Tier.WORKER
            calls["n"] += 1
            return StructuredGenerationResult(
                data=TradeLessonOutput(
                    mistake_category="FAKEOUT",
                    lesson_summary="Tightened LLM lesson.",
                    tags=["fakeout"],
                ),
                telemetry=GeminiCallTelemetry(
                    model_used="gemini-3.5-flash-lite",
                    tier=tier.value,
                    attempts=1,
                    latency_ms=5.0,
                    fallback_triggered=False,
                    error_chain=[],
                ),
            )

    cfg = Settings(_env_file=None, post_mortem_llm_daily_cap=10, post_mortem_llm_per_scan_cap=2)  # type: ignore[call-arg]
    svc = ReflectiveMemoryService(router=_CountingRouter(), db=db, settings=cfg)  # type: ignore[arg-type]
    scan_counter = {"used": 0}
    for i in range(4):
        svc.record_post_mortem_lesson(
            {"trade_id": f"t-{i}", "symbol": "BTCUSDT", "asset_class": "CRYPTO", "exit_reason": "SL_HIT", "realized_r": -1.0, "realized_pnl": -50.0, "price": 95.0, "initial_stop_loss": 95.0},
            open_trade={"price": 100.0, "side": "LONG"},
            ledger_tier="SHADOW_LAB" if i == 3 else "SHADOW_CORE",
            sleeve_code="LAB_CRYPTO_MR_4H" if i == 3 else "EMA_PULLBACK",
            scan_llm_counter=scan_counter,
        )
    assert calls["n"] == 2  # Capped at per_scan_cap=2
    assert len(db.tables["kairo_agent_memory"]) == 4  # All 4 persisted deterministically
    llm_rows = [r for r in db.tables["kairo_agent_memory"] if r.get("rule_source") == "LLM_TIER1"]
    assert len(llm_rows) == 2

    # SHADOW_LAB must NEVER call Tier-1 LLM (strictly DETERMINISTIC, 0 LLM calls)
    lab_counter = {"used": 0}
    lab_row = svc.record_post_mortem_lesson(
        {"trade_id": "t-lab-severe", "symbol": "ETHUSDT", "asset_class": "CRYPTO", "exit_reason": "SL_HIT", "realized_r": -1.05, "realized_pnl": -52.5, "price": 95.0, "initial_stop_loss": 95.0},
        open_trade={"price": 100.0, "side": "LONG"},
        ledger_tier="SHADOW_LAB",
        sleeve_code="LAB_CRYPTO_MR_4H",
        scan_llm_counter=lab_counter,
    )
    assert lab_row["rule_source"] == "DETERMINISTIC"
    assert lab_counter["used"] == 0

    # GeminiModelRouter clamps <10s timeout to >=10s (Google Gemini API minimum deadline)
    from app.services.gemini_router import GeminiModelRouter, MIN_GEMINI_TIMEOUT_SEC
    short_cfg = Settings(_env_file=None, gemini_api_key="test-key", gemini_request_timeout_sec=8.0)  # type: ignore[call-arg]
    clamped_router = GeminiModelRouter(settings=short_cfg)
    assert clamped_router._timeout_sec >= MIN_GEMINI_TIMEOUT_SEC
    assert Settings(_env_file=None).post_mortem_llm_timeout_sec >= MIN_GEMINI_TIMEOUT_SEC  # type: ignore[call-arg]

    # SHADOW_LAB lessons must NEVER leak into Agent #07 Committee fetch
    committee_lessons = svc.fetch_relevant_lessons("BTCUSDT", limit=10)
    assert len(committee_lessons) == 3
    reset_post_mortem_llm_budget()


def test_ast_isolation_and_zero_wakeup_guardrail() -> None:
    engine_dir = REPO_ROOT / "backend" / "app" / "engine"
    for py_file in engine_dir.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("skills_rd"), f"AST violation in {py_file}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("skills_rd"), f"AST violation in {py_file}"

    preflight_path = REPO_ROOT / "frontend" / "src" / "app" / "api" / "sniper-preflight" / "route.ts"
    preflight_src = preflight_path.read_text(encoding="utf-8")
    assert "kairo_shadow_ledger" not in preflight_src
