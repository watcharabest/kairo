from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

from app.core.config import Settings
from app.engine.post_mortem import analyze_closed_trade_forensics, filter_trade_candles
from app.engine.rules.shadow_lab import (
    evaluate_lab_bear_breakdown,
    evaluate_lab_crypto_mr_4h,
    evaluate_lab_near_miss,
)
from app.routers import jobs as jobs_module
from app.services.gemini_router import GeminiCallTelemetry, StructuredGenerationResult, Tier
from app.services.reflective_coach import (
    ReflectiveMemoryService,
    TradeLessonOutput,
    reset_post_mortem_llm_budget,
)
from app.services.settlement import evaluate_position_settlement
from app.services.shadow_ledger import (
    get_open_shadow_positions,
    open_shadow_position,
    settle_shadow_positions,
)
from tests.test_v080_wave1 import _FakeDB


def test_invariant_no_phantom_shadow_entry_and_live_price_used() -> None:
    """Invariant 1: SHADOW_CORE uses live_price when supplied and rejects already-crossed entries."""
    db = _FakeDB()
    cfg = Settings(_env_file=None, enable_shadow_core_entries=True)  # type: ignore[call-arg]
    short_plan = {
        "symbol": "CNC",
        "market": "US",
        "side": "SHORT",
        "trigger_price": 63.03,
        "entry_low": 63.03,
        "entry_high": 64.71,
        "stop_loss": 68.94,
        "target_price": 51.21,
        "rr_ratio": 2.0,
    }

    # Actionable live_price fills at live_price (with US 0.05% slippage), NOT trigger_price
    opened = open_shadow_position(
        db,
        tier="SHADOW_CORE",
        sleeve_code="EMA_PULLBACK_SHORT",
        plan=short_plan,
        run_id="run-inv-1",
        entry_context={"regime": "BEAR", "gap_status": "ACTIONABLE"},
        settings=cfg,
        live_price=61.50,
    )
    assert opened is not None
    assert opened["price"] == pytest.approx(61.50 * (1.0 - 0.0005), rel=1e-4)

    # Already broken SL (live_price >= stop_loss) must be rejected
    rejected_sl = open_shadow_position(
        db,
        tier="SHADOW_CORE",
        sleeve_code="EMA_PULLBACK_SHORT",
        plan={**short_plan, "symbol": "JBL"},
        run_id="run-inv-1",
        entry_context={"regime": "BEAR"},
        settings=cfg,
        live_price=70.00,
    )
    assert rejected_sl is None

    # Already reached TP (live_price <= target_price) must be rejected
    rejected_tp = open_shadow_position(
        db,
        tier="SHADOW_CORE",
        sleeve_code="EMA_PULLBACK_SHORT",
        plan={**short_plan, "symbol": "AMD"},
        run_id="run-inv-1",
        entry_context={"regime": "BEAR"},
        settings=cfg,
        live_price=50.00,
    )
    assert rejected_tp is None


def test_invariant_be_mfe_parity_us_daily_and_crypto_4h() -> None:
    """Invariant 2: Shared filter_trade_candles prevents pre-entry candle contamination and BE/MFE mismatch.

    Reproduces the exact CNC 2026-12-16 13:51 UTC vs 00:00Z daily bar bug:
    - Dec 16 daily bar (00:00Z < 13:51Z) must NOT arm BE or stop out the trade.
    - When a post-entry bar arms BE (>= 1.0R) and a later bar closes at BE,
      post_mortem.mfe_r MUST be >= 1.0R.
    """
    opened_at = "2026-12-16T13:51:34+00:00"
    dec16_bar = {
        "timestamp": "2026-12-16T00:00:00+00:00",
        "open": 58.10,
        "high": 60.50,
        "low": 56.65,
        "close": 59.46,
    }
    dec17_bar = {
        "timestamp": "2026-12-17T00:00:00+00:00",
        "open": 59.37,
        "high": 62.62,
        "low": 59.37,
        "close": 62.23,
    }
    dec18_bar = {
        "timestamp": "2026-12-18T00:00:00+00:00",
        "open": 62.33,
        "high": 63.47,
        "low": 61.69,
        "close": 62.35,
    }

    # Scan 1 (same evening, only Dec 16 bar exists with 00:00Z < 13:51Z): must NOT arm BE
    active_s1, _ = filter_trade_candles([dec16_bar], opened_at=opened_at)
    assert active_s1 == []
    d1 = evaluate_position_settlement(
        entry_price=62.9985,
        stop_loss=68.94,
        target_price=51.21,
        quantity=10.0,
        candles=[dec16_bar],
        opened_at=opened_at,
        asset_class="US",
        initial_stop_loss=68.94,
        side="SHORT",
        breakeven_r_multiple=1.0,
    )
    assert d1.breakeven_triggered is False
    assert d1.should_settle is False

    # Now verify when a post-entry bar DOES reach >= +1.0R and arms BE, post_mortem MFE >= 1.0R
    post_entry_be_bar = {
        "timestamp": "2026-12-17T00:00:00+00:00",
        "open": 61.00,
        "high": 61.50,
        "low": 56.50,  # (62.9985 - 56.50) / (68.94 - 62.9985) = +1.094R >= 1.0R
        "close": 59.50,
    }
    d2 = evaluate_position_settlement(
        entry_price=62.9985,
        stop_loss=68.94,
        target_price=51.21,
        quantity=10.0,
        candles=[dec16_bar, post_entry_be_bar, dec18_bar],
        opened_at=opened_at,
        asset_class="US",
        initial_stop_loss=68.94,
        side="SHORT",
        breakeven_r_multiple=1.0,
    )
    assert d2.breakeven_triggered is True
    assert d2.should_settle is True
    assert d2.exit_reason == "SL_HIT"

    pm = analyze_closed_trade_forensics(
        symbol="CNC",
        asset_class="US",
        side="SHORT",
        strategy="EMA_PULLBACK_SHORT",
        entry_price=62.9985,
        exit_price=float(d2.exit_price or 62.93),
        initial_stop_loss=68.94,
        target_price=51.21,
        exit_reason="SL_HIT",
        realized_r=float(d2.realized_r or 0.0),
        realized_pnl=float(d2.realized_pnl or 0.0),
        opened_at=opened_at,
        closed_at="2026-12-18T19:19:11+00:00",
        candles=[dec16_bar, post_entry_be_bar, dec18_bar],
        breakeven_armed=True,
    )
    assert pm.mfe_r >= 1.0
    assert pm.mistake_category == "BREAKEVEN_PROTECTED"


def test_invariant_shadow_core_correlation_and_heat_cap() -> None:
    """Invariant 3: SHADOW_CORE enforces CRO correlation cap (max 2) on both Crypto and US."""
    db = _FakeDB()
    cfg = Settings(  # type: ignore[call-arg]
        _env_file=None,
        enable_shadow_core_entries=True,
        enable_cro_guard=True,
        cro_max_correlated_positions=2,
        cro_correlation_threshold=0.75,
        shadow_core_max_open=6,
    )
    # Build perfectly correlated return series for 4 Crypto coins
    base_candles = [
        {"timestamp": f"2026-12-{(i % 28) + 1:02d}T00:00:00+00:00", "close": 100.0 + (i % 5) * 2.0 + i * 0.5}
        for i in range(25)
    ]
    uni = {s: base_candles for s in ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT")}
    ret_map = jobs_module._build_return_series_map(uni)
    assert len(ret_map) == 4

    open_cache: list[dict[str, Any]] = []
    opened_syms: list[str] = []
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT"):
        res = open_shadow_position(
            db,
            tier="SHADOW_CORE",
            sleeve_code="EMA_PULLBACK_SHORT",
            plan={
                "symbol": sym,
                "market": "CRYPTO",
                "side": "SHORT",
                "trigger_price": 100.0,
                "stop_loss": 105.0,
                "target_price": 90.0,
                "rr_ratio": 2.0,
            },
            run_id="run-corr",
            entry_context={"regime": "BEAR"},
            settings=cfg,
            open_positions_cache=open_cache,
            live_price=100.0,
            return_series_map=ret_map,
        )
        if res is not None:
            opened_syms.append(sym)

    assert len(opened_syms) == 2  # Capped at cro_max_correlated_positions=2

    # Verify US equities also trigger real Pearson correlation cap via _build_return_series_map
    us_uni = {s: base_candles for s in ("NVDA", "AMD", "AVGO")}
    us_ret_map = jobs_module._build_return_series_map(us_uni)
    us_db = _FakeDB()
    us_cache: list[dict[str, Any]] = []
    us_opened: list[str] = []
    for sym in ("NVDA", "AMD", "AVGO"):
        res = open_shadow_position(
            us_db,
            tier="SHADOW_CORE",
            sleeve_code="EMA_PULLBACK",
            plan={
                "symbol": sym,
                "market": "US",
                "side": "LONG",
                "trigger_price": 100.0,
                "stop_loss": 95.0,
                "target_price": 112.5,
                "rr_ratio": 2.5,
            },
            run_id="run-us-corr",
            entry_context={"regime": "BULL"},
            settings=cfg,
            open_positions_cache=us_cache,
            live_price=100.0,
            return_series_map=us_ret_map,
        )
        if res is not None:
            us_opened.append(sym)
    assert len(us_opened) == 2


def test_invariant_zero_llm_calls_in_shadow_lab() -> None:
    """Invariant 4: SHADOW_LAB never invokes Stage-2 LLM, even on severe stop-outs."""
    reset_post_mortem_llm_budget()
    db = _FakeDB()
    calls = {"n": 0}

    class _SpyRouter:
        def generate_structured(self, tier: Tier, *_a: Any, **_kw: Any) -> StructuredGenerationResult[TradeLessonOutput]:
            calls["n"] += 1
            return StructuredGenerationResult(
                data=TradeLessonOutput(
                    mistake_category="FAKEOUT",
                    lesson_summary="Core LLM lesson.",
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

    cfg = Settings(_env_file=None, post_mortem_llm_daily_cap=10, post_mortem_llm_per_scan_cap=3)  # type: ignore[call-arg]
    svc = ReflectiveMemoryService(router=_SpyRouter(), db=db, settings=cfg)  # type: ignore[arg-type]
    counter = {"used": 0}

    lab_row = svc.record_post_mortem_lesson(
        {"trade_id": "lab-1", "symbol": "SOLUSDT", "asset_class": "CRYPTO", "exit_reason": "SL_HIT", "realized_r": -1.5, "realized_pnl": -75.0, "price": 92.5, "initial_stop_loss": 95.0},
        open_trade={"price": 100.0, "side": "LONG"},
        ledger_tier="SHADOW_LAB",
        sleeve_code="LAB_BEAR_BREAKDOWN",
        scan_llm_counter=counter,
    )
    assert lab_row["rule_source"] == "DETERMINISTIC"
    assert calls["n"] == 0
    assert counter["used"] == 0

    core_row = svc.record_post_mortem_lesson(
        {"trade_id": "core-1", "symbol": "BTCUSDT", "asset_class": "CRYPTO", "exit_reason": "SL_HIT", "realized_r": -1.0, "realized_pnl": -50.0, "price": 95.0, "initial_stop_loss": 95.0},
        open_trade={"price": 100.0, "side": "LONG"},
        ledger_tier="SHADOW_CORE",
        sleeve_code="EMA_PULLBACK",
        scan_llm_counter=counter,
    )
    assert core_row["rule_source"] == "LLM_TIER1"
    assert calls["n"] == 1
    reset_post_mortem_llm_budget()


def test_invariant_pruned_shadow_lab_sleeves() -> None:
    """Invariant 5: LAB_CRYPTO_MR_4H is BULL-only; LAB_NEAR_MISS is US-only; LAB_BEAR_BREAKDOWN is BEAR-only."""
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
    assert evaluate_lab_crypto_mr_4h("SOLUSDT", "CRYPTO", mr_candles, regime="BULL") is not None
    assert evaluate_lab_crypto_mr_4h("SOLUSDT", "CRYPTO", mr_candles, regime="BEAR") is None
    assert evaluate_lab_crypto_mr_4h("SOLUSDT", "CRYPTO", mr_candles, regime="SIDEWAY") is None

    assert (
        evaluate_lab_near_miss(
            [{"symbol": "SOLUSDT", "market": "CRYPTO", "strategy": "EMA_PULLBACK", "side": "LONG", "distance_pct": 0.5, "regime_aligned": False}],
            {"SOLUSDT": mr_candles},
            market="CRYPTO",
            regime="BEAR",
        )
        == []
    )
    us_nm = evaluate_lab_near_miss(
        [{"symbol": "AAPL", "market": "US", "strategy": "EMA_PULLBACK", "side": "LONG", "distance_pct": 0.5, "regime_aligned": False}],
        {"AAPL": mr_candles},
        market="US",
        regime="BEAR",
    )
    assert len(us_nm) == 1
    assert evaluate_lab_bear_breakdown("SOLUSDT", "CRYPTO", mr_candles, regime="BULL") is None


def test_invariant_bull_open_shadow_cache_refreshed_after_settlement() -> None:
    """Invariant 6: Settling a position removes it from get_open_shadow_positions immediately."""
    db = _FakeDB()
    cfg = Settings(_env_file=None, enable_shadow_core_entries=True)  # type: ignore[call-arg]
    opened = open_shadow_position(
        db,
        tier="SHADOW_CORE",
        sleeve_code="EMA_PULLBACK",
        plan={
            "symbol": "AAPL",
            "market": "US",
            "side": "LONG",
            "trigger_price": 100.0,
            "stop_loss": 95.0,
            "target_price": 112.5,
        },
        run_id="run-bull-1",
        entry_context={"regime": "BULL"},
        settings=cfg,
        live_price=100.0,
    )
    assert opened is not None
    # Force opened_at in the past so next bar settles it
    db.tables["kairo_shadow_ledger"][0]["created_at"] = "2026-12-10T00:00:00+00:00"

    summary = settle_shadow_positions(
        db,
        market="US",
        candles_by_symbol={
            "AAPL": [
                {
                    "timestamp": "2026-12-11T00:00:00+00:00",
                    "open": 100.0,
                    "high": 113.0,
                    "low": 99.5,
                    "close": 112.8,
                }
            ]
        },
        current_regime="BULL",
        now=datetime(2026, 12, 11, 21, 0, tzinfo=timezone.utc),
        settings=cfg,
    )
    assert summary["settled"] == 1
    assert get_open_shadow_positions(db, market="US") == []
