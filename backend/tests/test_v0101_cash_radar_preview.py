from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest

from app.core.config import Settings
from app.services.us_desk_service import (
    confirm_us_desk_entry,
    get_us_desk_status,
    persist_us_desk_scan,
    scan_us_desk_chunked,
)
from tests.test_v080_wave1 import _FakeDB
from tests.test_v090_us_desk_and_decommission import _make_downtrend_bars, _make_uptrend_bars


def test_cash_radar_preview_returns_top5_radar_only_and_zero_actionable() -> None:
    cfg = Settings(  # type: ignore[call-arg]
        _env_file=None,
        enable_cash_radar_preview=True,
        us_desk_cash_radar_top_n=5,
        us_desk_chunk_size=4,
        us_desk_earnings_shield_top_n=6,
        enable_us_desk_earnings_shield=True,
    )
    spy_bear = _make_downtrend_bars(120)
    symbols = [f"L{i}" for i in range(1, 8)]
    chunk_calls: list[list[str]] = []
    earn_calls: list[list[str]] = []

    def _mock_chunk(chunk: list[str]) -> dict[str, list[dict[str, Any]]]:
        chunk_calls.append(list(chunk))
        out: dict[str, list[dict[str, Any]]] = {}
        for i, s in enumerate(chunk):
            range_p = 0.022 + (int(s[1:]) % 4) * 0.005
            out[s] = _make_uptrend_bars(120, start=100.0, step=0.55, range_pct=range_p, vol=1_000_000.0)
        return out

    def _mock_earn(syms: list[str], *, window_trading_days: int = 5) -> tuple[dict[str, dict[str, Any]], str]:
        earn_calls.append(list(syms))
        return {"L1": {"date": "2026-12-29", "hour": "amc", "source": "finnhub_bulk"}}, "finnhub_bulk"

    # Override spy_roc60 slightly by making spy downtrend mild so L* pass rs_60 > 0
    res = scan_us_desk_chunked(
        symbols=symbols,
        spy_candles=spy_bear,
        settings=cfg,
        scan_date="2026-12-24",
        chunk_fetcher=_mock_chunk,
        earnings_fetcher=_mock_earn,
    )
    assert [len(c) for c in chunk_calls] == [4, 3]
    assert len(earn_calls) == 1
    assert res.desk_status == "CASH"
    # Strictly ZERO actionable BUY candidates during CASH
    assert res.candidates == []
    # Capped at Top 5 radar-only previews, stamped BLOCKED_BY_GATE_2
    assert 1 <= len(res.radar_preview) <= 5
    for c in res.radar_preview:
        assert c.radar_only is True
        assert c.execution_status == "BLOCKED_BY_GATE_2"
        assert c.indicators["radar_only"] is True
        assert c.indicators["execution_status"] == "BLOCKED_BY_GATE_2"
    assert all(c.symbol != "L1" for c in res.radar_preview)
    assert any(b.symbol == "L1" for b in res.earnings_shield_blocked)

    # Persist & verify kairo_us_desk_scans records candidates_count=0 while storing preview rows
    db = _FakeDB()
    saved = persist_us_desk_scan(db, run_id="run-cash-radar", scan_result=res)
    assert saved["persisted"] is True
    assert saved["candidates_saved"] == 0
    assert saved["radar_preview_saved"] == len(res.radar_preview)
    assert db.tables["kairo_us_desk_scans"][0]["desk_status"] == "CASH"
    assert db.tables["kairo_us_desk_scans"][0]["candidates_count"] == 0

    # Read back via get_us_desk_status: candidates MUST remain empty, radar_preview holds Top 5
    status = get_us_desk_status(db)
    assert status["candidates"] == []
    assert len(status["radar_preview"]) == len(res.radar_preview)

    # Safety: confirm_us_desk_entry MUST reject any radar_only preview candidate
    preview_row = status["radar_preview"][0]
    with pytest.raises(ValueError, match="BLOCKED_BY_GATE_2"):
        confirm_us_desk_entry(
            db,
            symbol=preview_row["symbol"],
            actual_entry_price=float(preview_row["close_price"]),
            candidate_id=preview_row.get("id"),
            settings=cfg,
        )


def test_cash_radar_preview_disabled_preserves_zero_download_fast_path() -> None:
    cfg = Settings(_env_file=None, enable_cash_radar_preview=False)  # type: ignore[call-arg]
    spy_bear = _make_downtrend_bars(120)

    def _fail_chunk(_chunk: list[str]) -> dict[str, list[dict[str, Any]]]:
        raise AssertionError("Must not download chunks when enable_cash_radar_preview=False")

    res = scan_us_desk_chunked(
        symbols=["AAPL", "NVDA", "MSFT"],
        spy_candles=spy_bear,
        settings=cfg,
        scan_date="2026-12-24",
        chunk_fetcher=_fail_chunk,
    )
    assert res.desk_status == "CASH"
    assert res.candidates == []
    assert res.radar_preview == []
    assert res.earnings_shield_source == "standby_cash"


def test_ast_isolation_still_clean() -> None:
    engine_dir = Path(__file__).resolve().parents[1] / "app" / "engine"
    for py_file in engine_dir.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert all("skills_rd" not in a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                assert "skills_rd" not in (node.module or "")
