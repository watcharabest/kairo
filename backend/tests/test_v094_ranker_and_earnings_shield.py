from __future__ import annotations

import ast
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.engine.us_conviction_desk import (
    DEFAULT_EARNINGS_SHIELD_TRADING_DAYS,
    US_DESK_RANKER_CODE,
    compute_pct_ranks_asc,
    evaluate_us_desk_universe,
    is_blocked_by_earnings_shield,
)
from app.services.earnings_shield import fetch_us_desk_earnings_map
from app.services.finnhub_client import clear_finnhub_caches, get_bulk_upcoming_earnings
from app.services.us_desk_service import persist_us_desk_scan
from tests.test_v080_wave1 import _FakeDB
from tests.test_v090_us_desk_and_decommission import _make_uptrend_bars


def test_compute_pct_ranks_asc_and_ties() -> None:
    assert compute_pct_ranks_asc([]) == []
    assert compute_pct_ranks_asc([5.0]) == [1.0]
    assert compute_pct_ranks_asc([1.0, 2.0, 3.0]) == [1.0, 0.5, 0.0]
    # Average rank on ties: indices 1 & 2 share positions (1+2)/2=1.5 -> 1 - 1.5/3 = 0.5
    ranks = compute_pct_ranks_asc([1.0, 2.0, 2.0, 4.0])
    assert ranks == pytest.approx([1.0, 0.5, 0.5, 0.0])


def test_earnings_shield_nyse_trading_days_and_bmo_rules() -> None:
    # Friday 2026-11-20 -> Thanksgiving is Thu 2026-11-26 (non-trading day)
    # Trading days after Fri Nov 20: Mon 23 (1), Tue 24 (2), Wed 25 (3), Fri 27 (4), Mon 30 (5), Tue Dec 1 (6)
    scan_d = date(2026, 11, 20)

    # Past date -> allowed
    blk, td, _ = is_blocked_by_earnings_shield(scan_d, {"date": "2026-11-19"}, window_trading_days=5)
    assert blk is False and td is None

    # Same-day BMO -> allowed (already announced before close)
    blk, td, _ = is_blocked_by_earnings_shield(scan_d, {"date": "2026-11-20", "hour": "bmo"}, window_trading_days=5)
    assert blk is False and td == 0

    # Same-day AMC or unknown -> blocked
    blk, td, _ = is_blocked_by_earnings_shield(scan_d, {"date": "2026-11-20", "hour": "amc"}, window_trading_days=5)
    assert blk is True and td == 0
    blk, td, _ = is_blocked_by_earnings_shield(scan_d, {"date": "2026-11-20"}, window_trading_days=5)
    assert blk is True and td == 0

    # 5 trading days away (skips Thanksgiving Nov 26) -> blocked
    blk, td, ed = is_blocked_by_earnings_shield(scan_d, {"date": "2026-11-30"}, window_trading_days=5)
    assert blk is True and td == 5 and ed == "2026-11-30"

    # 6 trading days away -> allowed
    blk, td, ed = is_blocked_by_earnings_shield(scan_d, {"date": "2026-12-01"}, window_trading_days=5)
    assert blk is False and td == 6 and ed == "2026-12-01"


def test_r5_ranker_tie_break_and_shield_promotes_rank2() -> None:
    spy_bull = _make_uptrend_bars(120, start=480.0, step=0.25, range_pct=0.012)
    # Create two calm candidates and one noisy candidate; shield blocks the calmer Rank #1
    uni = {
        "CALM_SHIELDED": _make_uptrend_bars(120, start=100.0, step=0.55, range_pct=0.019),
        "CALM_NEXT": _make_uptrend_bars(120, start=100.0, step=0.55, range_pct=0.022),
        "NOISY": _make_uptrend_bars(120, start=100.0, step=0.55, range_pct=0.042),
    }

    # Without shield, CALM_SHIELDED is Rank #1
    unshielded = evaluate_us_desk_universe(
        uni,
        spy_bull,
        scan_date="2026-11-20",
        earnings_map={},
        earnings_shield_enabled=False,
    )
    assert unshielded.desk_status == "ACTIVE"
    assert unshielded.ranker_code == US_DESK_RANKER_CODE
    assert unshielded.candidates[0].symbol == "CALM_SHIELDED"
    assert unshielded.earnings_shield_blocked == []

    # With shield K=5 blocking CALM_SHIELDED (3 td away), CALM_NEXT promotes to Rank #1
    shielded = evaluate_us_desk_universe(
        uni,
        spy_bull,
        scan_date="2026-11-20",
        earnings_map={
            "CALM_SHIELDED": {"date": "2026-11-25", "hour": "amc", "source": "finnhub_bulk"},
            "CALM_NEXT": {"date": "2026-12-15", "hour": "bmo", "source": "finnhub_bulk"},
        },
        earnings_shield_enabled=True,
        earnings_shield_window_td=DEFAULT_EARNINGS_SHIELD_TRADING_DAYS,
        earnings_shield_source="finnhub_bulk",
    )
    assert shielded.candidates[0].symbol == "CALM_NEXT"
    assert [c.symbol for c in shielded.candidates] == ["CALM_NEXT", "NOISY"]
    assert len(shielded.earnings_shield_blocked) == 1
    blk = shielded.earnings_shield_blocked[0]
    assert blk.symbol == "CALM_SHIELDED"
    assert blk.earnings_date == "2026-11-25"
    assert blk.trading_days_to_earnings == 3

    # Persistence writes all 6 v0.9.4 columns
    db = _FakeDB()
    res = persist_us_desk_scan(db, run_id="run-v094", scan_result=shielded)
    assert res["persisted"] is True
    assert res["ranker_code"] == US_DESK_RANKER_CODE
    assert res["earnings_shield_blocked_count"] == 1
    saved_row = db.tables["kairo_us_desk_scans"][0]
    assert saved_row["earnings_shield_enabled"] is True
    assert saved_row["earnings_shield_window_td"] == 5
    assert saved_row["earnings_shield_source"] == "finnhub_bulk"
    assert saved_row["earnings_shield_blocked_count"] == 1
    assert saved_row["earnings_shield_blocked"][0]["symbol"] == "CALM_SHIELDED"


def test_r5_secondary_tie_break_prefers_calmer_stock() -> None:
    spy_bull = _make_uptrend_bars(120, start=480.0, step=0.25, range_pct=0.012)
    # Swap bars: A_NOISY has higher ATR% but lower dist_ema20_atr; B_CALM has lower ATR% and higher dist_ema20_atr
    # With 2 candidates, both tie at composite 0.5*1.0 + 0.5*0.0 = 0.50 -> secondary tie-break (-dist_ema20_atr, symbol)
    uni = {
        "AAA_HIGH_EXT": _make_uptrend_bars(120, start=100.0, step=0.55, range_pct=0.020),
        "ZZZ_HIGH_ATR": _make_uptrend_bars(120, start=100.0, step=0.55, range_pct=0.040),
    }
    res = evaluate_us_desk_universe(uni, spy_bull, scan_date="2026-11-20")
    assert len(res.candidates) == 2
    assert res.candidates[0].indicators["r5_composite"] == pytest.approx(res.candidates[1].indicators["r5_composite"])
    # Secondary tie-break (-dist_ema20_atr) selects candidate with higher dist_ema20_atr (the calmer lower-ATR% stock)
    assert (
        res.candidates[0].indicators["dist_ema20_atr"]
        >= res.candidates[1].indicators["dist_ema20_atr"]
    )
    assert res.candidates[0].symbol == "AAA_HIGH_EXT"


def test_finnhub_bulk_and_yfinance_fallback_earnings_map() -> None:
    clear_finnhub_caches()
    calls: list[str] = []

    def _mock_finnhub(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        assert "symbol=" not in str(request.url)
        return httpx.Response(
            200,
            json={
                "earningsCalendar": [
                    {"symbol": "NVDA", "date": "2026-11-25", "hour": "amc", "epsEstimate": 1.12},
                    {"symbol": "NVDA", "date": "2026-11-28", "hour": "amc", "epsEstimate": 1.20},
                ]
            },
        )

    transport = httpx.MockTransport(_mock_finnhub)
    bulk, ok = get_bulk_upcoming_earnings(
        lookahead_days=14,
        api_key="test-key",
        as_of_date=date(2026, 11, 20),
        transport=transport,
    )
    assert ok is True
    assert len(calls) == 1
    assert bulk["NVDA"]["date"] == "2026-11-25"  # earliest date kept

    # Second call hits 6h cache (no extra HTTP call)
    bulk2, ok2 = get_bulk_upcoming_earnings(
        lookahead_days=14,
        api_key="test-key",
        as_of_date=date(2026, 11, 20),
        transport=transport,
    )
    assert ok2 is True and len(calls) == 1
    assert bulk2["NVDA"]["date"] == "2026-11-25"

    # Merge Finnhub bulk with yfinance fallback for missing symbol
    def _mock_yf(sym: str, *, as_of_date: date) -> dict[str, Any] | None:
        if sym == "AAPL":
            return {"symbol": "AAPL", "date": "2026-11-24", "hour": None, "source": "yfinance_calendar"}
        return None

    merged, src = fetch_us_desk_earnings_map(
        ["NVDA", "AAPL", "MSFT"],
        as_of_date=date(2026, 11, 20),
        window_trading_days=5,
        api_key="test-key",
        transport=transport,
        yf_fetcher=_mock_yf,
    )
    assert src == "finnhub_plus_yfinance"
    assert merged["NVDA"]["source"] == "finnhub_bulk"
    assert merged["AAPL"]["source"] == "yfinance_calendar"
    assert "MSFT" not in merged

    # Both fail -> fail-safe empty dict, 'unavailable'
    def _fail_bulk(**_kwargs: Any) -> tuple[dict[str, dict[str, Any]], bool]:
        return {}, False

    def _fail_yf(_sym: str, *, as_of_date: date) -> dict[str, Any] | None:
        return None

    empty_map, empty_src = fetch_us_desk_earnings_map(
        ["NVDA"],
        as_of_date=date(2026, 11, 20),
        bulk_fetcher=_fail_bulk,
        yf_fetcher=_fail_yf,
    )
    assert empty_map == {}
    assert empty_src == "unavailable"


def test_engine_ast_isolation_from_skills_rd() -> None:
    engine_dir = Path(__file__).resolve().parents[1] / "app" / "engine"
    violations: list[tuple[str, int]] = []
    for py_file in engine_dir.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import) and any("skills_rd" in a.name for a in node.names):
                violations.append((str(py_file), node.lineno))
            elif isinstance(node, ast.ImportFrom) and node.module and "skills_rd" in node.module:
                violations.append((str(py_file), node.lineno))
    assert violations == []
