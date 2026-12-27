from __future__ import annotations

import ast
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.core.config import Settings
from app.engine.universe_data import U2_EXPANDED_ATR2_US_UNIVERSE, get_u2_expanded_universe
from app.engine.us_conviction_desk import (
    US_DESK_UNIVERSE_MODE_U1,
    US_DESK_UNIVERSE_MODE_U2,
    evaluate_us_desk_symbol,
)
from app.services.us_desk_service import resolve_us_desk_universe_config, scan_us_desk_chunked
from tests.test_v090_us_desk_and_decommission import _make_downtrend_bars, _make_uptrend_bars


def test_u2_expanded_universe_self_contained_and_ast_isolated() -> None:
    u2 = get_u2_expanded_universe()
    assert len(u2) == 722
    assert len(set(u2)) == 722
    assert "SPY" not in u2
    assert "AAPL" in u2 and "NVDA" in u2
    assert all(sym == sym.strip().upper() and sym for sym in u2)
    assert tuple(u2) == U2_EXPANDED_ATR2_US_UNIVERSE

    engine_dir = Path(__file__).resolve().parents[1] / "app" / "engine"
    violations: list[str] = []
    for py_file in engine_dir.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import) and any("skills_rd" in a.name for a in node.names):
                violations.append(str(py_file))
            elif isinstance(node, ast.ImportFrom) and node.module and "skills_rd" in node.module:
                violations.append(str(py_file))
    assert violations == []


def test_resolve_us_desk_universe_config_default_and_u1_rollback() -> None:
    cfg_u2 = Settings(_env_file=None)  # type: ignore[call-arg]
    mode, syms, min_p, min_adv, min_atr = resolve_us_desk_universe_config(cfg_u2)
    assert mode == US_DESK_UNIVERSE_MODE_U2
    assert len(syms) == 722
    assert min_p == pytest.approx(10.0)
    assert min_adv == pytest.approx(5_000_000.0)
    assert min_atr == pytest.approx(2.0)

    cfg_u1 = Settings(_env_file=None, us_desk_universe_mode="U1_BASELINE")  # type: ignore[call-arg]
    mode1, syms1, min_p1, min_adv1, min_atr1 = resolve_us_desk_universe_config(cfg_u1)
    assert mode1 == US_DESK_UNIVERSE_MODE_U1
    assert len(syms1) == 35
    assert min_p1 == pytest.approx(6.67)
    assert min_adv1 == pytest.approx(0.0)
    assert min_atr1 == pytest.approx(1.5)


def test_u2_liquidity_price_and_volatility_floors() -> None:
    # 1. Price < $10 -> ineligible
    bars_low_price = _make_uptrend_bars(120, start=5.0, step=0.02, range_pct=0.03, vol=2_000_000.0)
    elig, cand = evaluate_us_desk_symbol(
        "CHEAP", bars_low_price, spy_roc60=0.02, macro_regime_score=10.0,
        min_share_price=10.0, min_adv50_usd=5_000_000.0, min_atr_pct=2.0,
    )
    assert elig is False and cand is None

    # 2. ADV50 < $5M -> ineligible (close ~$130 * 10,000 shares = $1.3M/day)
    bars_illiquid = _make_uptrend_bars(120, start=100.0, step=0.55, range_pct=0.028, vol=10_000.0)
    elig, cand = evaluate_us_desk_symbol(
        "THIN", bars_illiquid, spy_roc60=0.02, macro_regime_score=10.0,
        min_share_price=10.0, min_adv50_usd=5_000_000.0, min_atr_pct=2.0,
    )
    assert elig is False and cand is None

    # 3. ATR% < 2.0% -> eligible but filtered out (no candidate)
    bars_low_atr = _make_uptrend_bars(120, start=100.0, step=0.35, range_pct=0.008, vol=1_000_000.0)
    elig, cand = evaluate_us_desk_symbol(
        "SLEEPY", bars_low_atr, spy_roc60=0.02, macro_regime_score=10.0,
        min_share_price=10.0, min_adv50_usd=5_000_000.0, min_atr_pct=2.0,
    )
    assert elig is True and cand is None

    # 4. Passes all U2 floors (Close >= $10, ADV50 >= $5M, ATR% >= 2.0%)
    bars_ok = _make_uptrend_bars(120, start=100.0, step=0.55, range_pct=0.028, vol=1_000_000.0)
    elig, cand = evaluate_us_desk_symbol(
        "LEADER", bars_ok, spy_roc60=0.02, macro_regime_score=10.0,
        min_share_price=10.0, min_adv50_usd=5_000_000.0, min_atr_pct=2.0,
    )
    assert elig is True and cand is not None
    assert cand["indicators"]["adv50_usd"] >= 5_000_000.0
    assert cand["atr_pct"] >= 2.0


def test_scan_us_desk_chunked_cash_fast_path_skips_downloads() -> None:
    cfg = Settings(_env_file=None, enable_cash_radar_preview=False)  # type: ignore[call-arg]
    spy_bear = _make_downtrend_bars(120)
    calls: list[list[str]] = []

    def _fail_chunk(chunk: list[str]) -> dict[str, list[dict[str, Any]]]:
        calls.append(chunk)
        raise AssertionError("CASH fast-path must NEVER download universe chunks!")

    res = scan_us_desk_chunked(
        symbols=get_u2_expanded_universe(),
        spy_candles=spy_bear,
        settings=cfg,
        scan_date="2026-12-24",
        chunk_fetcher=_fail_chunk,
    )
    assert res.desk_status == "CASH"
    assert res.universe_count == 722
    assert res.eligible_count == 0
    assert res.earnings_shield_source == "standby_cash"
    assert calls == []


def test_scan_us_desk_chunked_batches_and_scopes_earnings_shield_to_candidates() -> None:
    cfg = Settings(  # type: ignore[call-arg]
        _env_file=None,
        us_desk_chunk_size=3,
        us_desk_earnings_shield_top_n=2,
        enable_us_desk_earnings_shield=True,
    )
    spy_bull = _make_uptrend_bars(120, start=480.0, step=0.25, range_pct=0.012)
    symbols = ["S1", "S2", "S3", "S4", "S5", "S6", "S7"]
    chunk_calls: list[list[str]] = []
    earn_calls: list[list[str]] = []

    def _mock_chunk(chunk: list[str]) -> dict[str, list[dict[str, Any]]]:
        chunk_calls.append(list(chunk))
        out: dict[str, list[dict[str, Any]]] = {}
        for s in chunk:
            if s in ("S2", "S5", "S7"):
                range_p = 0.022 if s == "S2" else (0.025 if s == "S5" else 0.042)
                out[s] = _make_uptrend_bars(120, start=100.0, step=0.55, range_pct=range_p, vol=1_000_000.0)
            else:
                out[s] = _make_downtrend_bars(120)
        return out

    def _mock_earn(syms: list[str], *, window_trading_days: int = 5) -> tuple[dict[str, dict[str, Any]], str]:
        earn_calls.append(list(syms))
        return {
            "S2": {"date": "2026-11-25", "hour": "amc", "source": "finnhub_bulk"},
        }, "finnhub_bulk"

    res = scan_us_desk_chunked(
        symbols=symbols,
        spy_candles=spy_bull,
        settings=cfg,
        scan_date="2026-11-20",
        chunk_fetcher=_mock_chunk,
        earnings_fetcher=_mock_earn,
    )
    # Chunked into batches of 3: [3, 3, 1]
    assert [len(c) for c in chunk_calls] == [3, 3, 1]
    # Earnings shield received ONLY top_n=2 shortlisted candidates (NEVER all 7 symbols)
    assert len(earn_calls) == 1
    assert len(earn_calls[0]) == 2
    assert set(earn_calls[0]).issubset({"S2", "S5", "S7"})
    assert res.desk_status == "ACTIVE"
    assert res.universe_count == 7
    assert len(res.earnings_shield_blocked) == 1
    assert res.candidates[0].symbol == "S5"
    assert any(b.symbol == "S2" for b in res.earnings_shield_blocked)
    assert date.fromisoformat(res.scan_date) == date(2026, 11, 20)
