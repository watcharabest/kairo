from __future__ import annotations

import ast
import base64
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "backend" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from enrichment.data_fallback import (
    fetch_equity_ohlcv_with_fallback,
    fetch_macro_context_with_fallback,
)
from enrichment.edgar_scanner import scan_edgar_catalysts
from enrichment.time_machine_mc import DIME_RT_FEE, run_time_machine_monte_carlo
import run_gha_enrichment

EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]")


def _make_bars(n: int = 120, start: float = 100.0, drift: float = 0.002) -> list[dict[str, Any]]:
    bars: list[dict[str, Any]] = []
    price = start
    for i in range(n):
        nxt = price * (1.0 + drift + (0.004 if i % 2 == 0 else -0.003))
        bars.append(
            {
                "date": f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}",
                "open": round(price, 4),
                "high": round(max(price, nxt) * 1.01, 4),
                "low": round(min(price, nxt) * 0.99, 4),
                "close": round(nxt, 4),
                "volume": 1_000_000.0,
            }
        )
        price = nxt
    return bars


def test_ohlcv_fallback_chain_order() -> None:
    calls: list[str] = []
    sample = _make_bars(80)

    def _fail_yf(_sym: str, _n: int) -> list[dict[str, Any]]:
        calls.append("yfinance")
        raise RuntimeError("rate limited")

    def _short_stooq(_sym: str, _n: int) -> list[dict[str, Any]]:
        calls.append("stooq")
        return sample[:10]

    def _ok_cboe(_sym: str, _n: int) -> list[dict[str, Any]]:
        calls.append("openbb_cboe")
        return sample

    res = fetch_equity_ohlcv_with_fallback(
        "NVDA",
        providers=[("yfinance", _fail_yf), ("stooq", _short_stooq), ("openbb_cboe", _ok_cboe)],
    )
    assert calls == ["yfinance", "stooq", "openbb_cboe"]
    assert res.provider == "openbb_cboe"
    assert len(res.bars) == 80
    assert len(res.errors) == 2


def test_macro_fallback_uses_cboe_and_fred() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "charts/historical/_VIX.json" in url:
            return httpx.Response(200, json={"data": [{"date": "2026-12-26", "open": 18, "high": 19, "low": 17, "close": 18.0, "volume": 0}]})
        if "charts/historical/_VIX3M.json" in url:
            return httpx.Response(200, json={"data": [{"date": "2026-12-26", "open": 20, "high": 21, "low": 19, "close": 20.0, "volume": 0}]})
        if "id=DGS10" in url:
            return httpx.Response(200, text="observation_date,DGS10\n2026-12-25,.\n2026-12-26,4.25\n")
        if "id=DFF" in url:
            return httpx.Response(200, text="observation_date,DFF\n2026-12-26,4.33\n")
        if "id=VIXCLS" in url:
            return httpx.Response(200, text="observation_date,VIXCLS\n2026-12-26,18.2\n")
        return httpx.Response(404)

    def _boom_yf(_sym: str, _n: int) -> list[dict[str, Any]]:
        raise RuntimeError("yf down")

    with httpx.Client(transport=httpx.MockTransport(_handler)) as client:
        ctx = fetch_macro_context_with_fallback(http_client=client, yf_fetcher=_boom_yf)

    assert ctx["vix_close"] == 18.0
    assert ctx["vix3m_close"] == 20.0
    assert ctx["vix_term_ratio"] == 0.9
    assert ctx["dgs10_pct"] == 4.25
    assert ctx["dff_pct"] == 4.33
    assert ctx["providers_used"]["vix"] == "openbb_cboe"
    assert ctx["providers_used"]["dgs10_pct"] == "openbb_fred"


def test_edgar_scanner_causal_cluster_buy_and_fail_open() -> None:
    dt_recent = datetime(2026, 12, 20, 14, 30, tzinfo=timezone.utc)
    f8k = SimpleNamespace(
        form="8-K",
        filing_date="2026-12-20",
        acceptance_datetime=dt_recent,
        accession_no="0001-26-000001",
        items=["2.02"],
        description="Results of Operations",
    )
    f4_1 = SimpleNamespace(
        form="4",
        filing_date="2026-12-20",
        acceptance_datetime=dt_recent,
        accession_no="0001-26-000002",
        obj=lambda: SimpleNamespace(
            reporting_owner_name="Alice CEO",
            transactions=[
                {"transaction_code": "P", "shares": 1000, "price": 60.0, "is_10b5_1": False},
                {"transaction_code": "P", "shares": 2000, "price": 60.0, "is_10b5_1": True},
            ],
        ),
    )
    f4_2 = SimpleNamespace(
        form="4",
        filing_date="2026-12-20",
        acceptance_datetime=dt_recent,
        accession_no="0001-26-000003",
        obj=lambda: SimpleNamespace(
            reporting_owner_name="Bob CFO",
            transactions=[
                {"transaction_code": "P", "shares": 1000, "price": 55.0, "is_10b5_1": False},
            ],
        ),
    )

    class _FakeCompany:
        def get_filings(self, form: str = "") -> list[Any]:
            return [f8k] if form == "8-K" else [f4_1, f4_2]

    res = scan_edgar_catalysts(
        "NVDA",
        lookback_days=30,
        as_of_date="2026-12-28",
        company_factory=lambda _s, _i: _FakeCompany(),
    )
    assert res["status"] == "ok"
    assert res["recent_8k_count"] == 1
    assert res["recent_form4_count"] == 3
    assert res["discretionary_buy_insiders_count"] == 2
    assert res["discretionary_buy_total_usd"] == 115_000.0
    assert res["cluster_buy_signal"] is True

    # Fail-open on exception
    err_res = scan_edgar_catalysts(
        "NVDA",
        company_factory=lambda _s, _i: (_ for _ in ()).throw(RuntimeError("sec timeout")),
    )
    assert err_res["status"] == "error"
    assert err_res["cluster_buy_signal"] is False


def test_time_machine_mc_determinism_fee_drag_and_insufficient_bars() -> None:
    bars = _make_bars(150)
    r1 = run_time_machine_monte_carlo(bars, n_replays=10_000, seed=7)
    r2 = run_time_machine_monte_carlo(bars, n_replays=10_000, seed=7)
    assert r1 == r2
    assert r1["status"] == "ok"
    assert r1["n_replays"] == 10_000
    assert r1["fee_rt_pct"] == pytest.approx(DIME_RT_FEE * 100.0, abs=1e-4)
    assert pytest.approx(r1["tp_hit_prob"] + r1["sl_hit_prob"] + r1["time_stop_prob"], abs=1e-3) == 1.0
    assert r1["fcd_hurdle_pct"] > 0.0

    r_zero_fee = run_time_machine_monte_carlo(bars, n_replays=10_000, seed=7, fee_rt=0.0)
    assert r1["expected_net_return_pct"] < r_zero_fee["expected_net_return_pct"]

    short_res = run_time_machine_monte_carlo(bars[:20])
    assert short_res["status"] == "insufficient_history"


def test_run_gha_enrichment_dry_run_and_anon_guard(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    payload = base64.urlsafe_b64encode(json.dumps({"role": "anon"}).encode("utf-8")).decode("ascii").rstrip("=")
    with pytest.raises(RuntimeError, match="anon"):
        run_gha_enrichment.assert_not_anon_supabase_key(f"hdr.{payload}.sig")

    sample = _make_bars(90)
    monkeypatch.setattr(
        run_gha_enrichment,
        "fetch_macro_context_with_fallback",
        lambda: {"vix_close": 16.0, "providers_used": {"vix": "mock"}},
    )
    monkeypatch.setattr(
        run_gha_enrichment,
        "fetch_equity_ohlcv_with_fallback",
        lambda sym, lookback_days=750: SimpleNamespace(symbol=sym, provider="mock_yf", bars=sample, errors=[]),
    )
    monkeypatch.setattr(
        run_gha_enrichment,
        "scan_edgar_catalysts",
        lambda sym, lookback_days=30, as_of_date=None: {"symbol": sym, "status": "ok", "cluster_buy_signal": False, "error": None},
    )
    out_file = tmp_path / "enrichment.json"
    rc = run_gha_enrichment.main(["--symbols", "NVDA,MSFT", "--replays", "500", "--dry-run", "--output-json", str(out_file)])
    assert rc == 0
    data = json.loads(out_file.read_text(encoding="utf-8"))
    assert data["dry_run"] is True
    assert data["symbols_processed"] == 2
    assert data["upserted"] == 0
    assert data["rows"][0]["ohlcv_provider"] == "mock_yf"


def test_migration_014_workflow_and_ast_isolation() -> None:
    mig = REPO_ROOT / "supabase" / "migrations" / "014_kairo_enrichment_snapshots.sql"
    wf = REPO_ROOT / ".github" / "workflows" / "kairo-enrichment.yml"
    mig_text = mig.read_text(encoding="utf-8")
    wf_text = wf.read_text(encoding="utf-8")

    assert not mig.read_bytes().startswith(b"\xef\xbb\xbf")
    assert not wf.read_bytes().startswith(b"\xef\xbb\xbf")
    assert not EMOJI_RE.search(mig_text)
    assert not EMOJI_RE.search(wf_text)

    assert "CREATE TABLE IF NOT EXISTS public.kairo_enrichment_snapshots" in mig_text
    assert "ENABLE ROW LEVEL SECURITY" in mig_text
    assert "cron: \"15 15 * * 1-5\"" in wf_text
    assert "requirements-enrichment.txt" in wf_text
    assert "KAIRO_API_URL" not in wf_text

    engine_dir = REPO_ROOT / "backend" / "app" / "engine"
    for py_file in engine_dir.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert all("skills_rd" not in a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                assert "skills_rd" not in (node.module or "")
