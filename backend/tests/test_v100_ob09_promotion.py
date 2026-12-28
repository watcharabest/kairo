from __future__ import annotations

import ast
from datetime import date
from pathlib import Path
import re

from fastapi.testclient import TestClient

from app.main import app
from app.services.audit_ledger import (
    GENESIS_HASH,
    build_audit_entry,
    verify_audit_chain,
)
from app.services.haa_sleeve import (
    HAA_OFFENSIVE_UNIVERSE,
    HAA_SLEEVE_CODE,
    compute_13612u_latest,
    evaluate_haa_top2_pos_filter,
    is_us_month_end_trading_day,
)
from app.services.institutional_risk import (
    clamp_weights_to_cash,
    size_portfolio_clamp_to_cash,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]")


def _make_series(end_mult: float, length: int = 260) -> list[float]:
    start = 100.0
    end = start * end_mult
    step = (end - start) / float(length - 1)
    return [start + step * i for i in range(length)]


def test_haa_top2_pos_filter_risk_off_goes_100pct_fcd() -> None:
    closes = {
        "TIP": _make_series(0.95),
        "SPY": _make_series(1.25),
        "QQQ": _make_series(1.30),
        "GLD": _make_series(1.15),
        "DBC": _make_series(1.05),
    }
    decision = evaluate_haa_top2_pos_filter(closes, as_of_date=date(2026, 12, 31))
    assert decision.sleeve_code == HAA_SLEEVE_CODE
    assert decision.canary_risk_on is False
    assert decision.target_weights == {}
    assert decision.fcd_cash_weight == 1.0
    assert decision.is_month_end_rebalance is True
    assert "SGOV" not in HAA_OFFENSIVE_UNIVERSE


def test_haa_top2_pos_filter_risk_on_selects_top2_and_clamps_negative_to_fcd() -> None:
    closes_both_pos = {
        "TIP": _make_series(1.08),
        "SPY": _make_series(1.12),
        "QQQ": _make_series(1.28),
        "GLD": _make_series(1.35),
        "DBC": _make_series(0.94),
    }
    d1 = evaluate_haa_top2_pos_filter(closes_both_pos, as_of_date=date(2026, 12, 18))
    assert d1.canary_risk_on is True
    assert d1.target_weights == {"GLD": 0.5, "QQQ": 0.5}
    assert d1.fcd_cash_weight == 0.0
    assert d1.is_month_end_rebalance is False

    # Only 1 offensive ETF positive -> second slot stays strictly in USD FCD 4.50%
    closes_one_pos = {
        "TIP": _make_series(1.05),
        "SPY": _make_series(0.92),
        "QQQ": _make_series(0.88),
        "GLD": _make_series(1.20),
        "DBC": _make_series(0.95),
    }
    d2 = evaluate_haa_top2_pos_filter(closes_one_pos, as_of_date=date(2026, 12, 18))
    assert d2.canary_risk_on is True
    assert d2.target_weights == {"GLD": 0.5}
    assert d2.fcd_cash_weight == 0.5

    # Insufficient history returns None cleanly
    assert compute_13612u_latest([100.0] * 100) is None
    assert is_us_month_end_trading_day(date(2026, 12, 31)) is True
    assert is_us_month_end_trading_day(date(2026, 12, 28)) is False


def test_clamp_to_cash_never_reallocates_capped_excess() -> None:
    res = clamp_weights_to_cash(
        {"AAA": 0.80, "BBB": 0.30, "CCC": -0.10, "DDD": float("nan")},
        max_weight_per_asset=0.50,
        max_gross_exposure=1.0,
    )
    assert res.target_weights == {"AAA": 0.50, "BBB": 0.30}
    assert res.total_invested_weight == 0.80
    assert res.cash_fcd_weight == 0.20
    assert res.total_clipped_to_cash_weight == 0.30

    sized = size_portfolio_clamp_to_cash(
        1000.0,
        {"AAA": 0.75, "BBB": 0.25},
        {"AAA": 100.0, "BBB": 50.0},
        max_weight_per_asset=0.50,
        max_gross_exposure=1.0,
    )
    assert sized.target_weights == {"AAA": 0.50, "BBB": 0.25}
    assert sized.total_invested_usd == 750.0
    assert sized.cash_fcd_usd == 250.0


def test_audit_ledger_hash_chain_verification_and_tamper_detection() -> None:
    e1 = build_audit_entry(
        event_type="HAA_SLEEVE_EVALUATED",
        sleeve_code=HAA_SLEEVE_CODE,
        symbol="TIP",
        payload={"canary_risk_on": True, "targets": {"GLD": 0.5, "QQQ": 0.5}},
        prev_hash=GENESIS_HASH,
        created_at_iso="2026-12-28T14:00:00+00:00",
    )
    e2 = build_audit_entry(
        event_type="US_DESK_ENTRY_CONFIRMED",
        sleeve_code="US_DESK_U1_US_TREND_CONT",
        symbol="CAT",
        payload={"actual_entry_price": 384.0, "shares": 0.479167},
        prev_hash=e1["entry_hash"],
        created_at_iso="2026-12-28T14:30:00+00:00",
    )

    ok_res = verify_audit_chain([e1, e2])
    assert ok_res.valid is True
    assert ok_res.checked_count == 2
    assert ok_res.latest_hash == e2["entry_hash"]

    tampered = dict(e2)
    tampered["payload"] = {"actual_entry_price": 999.0, "shares": 0.479167}
    bad_res = verify_audit_chain([e1, tampered])
    assert bad_res.valid is False
    assert bad_res.broken_index == 1

    broken_link = dict(e2)
    broken_link["prev_hash"] = "f" * 64
    bad_link = verify_audit_chain([e1, broken_link])
    assert bad_link.valid is False
    assert bad_link.broken_index == 1


def test_v100_endpoints_return_200_gracefully_without_db(monkeypatch) -> None:
    monkeypatch.setattr("app.routers.us_desk.get_supabase_admin", lambda: None)
    monkeypatch.setattr("app.routers.ledger.get_supabase_admin", lambda: None)
    client = TestClient(app)

    r_haa = client.get("/api/us-desk/haa-sleeve")
    assert r_haa.status_code == 200
    assert r_haa.json()["sleeve_code"] == HAA_SLEEVE_CODE
    assert r_haa.json()["snapshot"] is None

    r_audit = client.get("/api/ledger/audit-chain")
    assert r_audit.status_code == 200
    body = r_audit.json()
    assert body["verification"]["valid"] is True
    assert body["entries"] == []


def test_haa_sleeve_evaluate_endpoint_with_mocked_fetch(monkeypatch) -> None:
    from app.core.config import get_settings

    monkeypatch.setattr("app.routers.us_desk.get_supabase_admin", lambda: None)
    monkeypatch.setattr(
        "app.routers.us_desk.fetch_haa_etf_closes",
        lambda **_kwargs: (
            {
                "TIP": _make_series(1.06),
                "SPY": _make_series(1.10),
                "QQQ": _make_series(1.25),
                "GLD": _make_series(1.30),
                "DBC": _make_series(0.95),
            },
            "2026-12-28",
        ),
    )
    client = TestClient(app)
    cron_secret = get_settings().cron_secret
    headers = {"X-Cron-Secret": cron_secret} if cron_secret else {}
    resp = client.post("/api/us-desk/haa-sleeve/evaluate", headers=headers)
    assert resp.status_code == 200
    snap = resp.json()["snapshot"]
    assert snap["sleeve_code"] == HAA_SLEEVE_CODE
    assert snap["canary_risk_on"] is True
    assert snap["target_weights"] == {"GLD": 0.5, "QQQ": 0.5}
    assert snap["fcd_cash_weight"] == 0.0


def test_migration_015_hygiene_and_backend_app_skills_rd_isolation() -> None:
    mig = REPO_ROOT / "supabase" / "migrations" / "015_kairo_v100_audit_ledger_and_haa.sql"
    raw = mig.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8")
    assert EMOJI_RE.search(text) is None
    assert "kairo_audit_ledger_prevent_mutation" in text
    assert "BEFORE UPDATE OR DELETE ON public.kairo_audit_ledger" in text
    assert "kairo_haa_sleeve_snapshots" in text
    assert "ENABLE ROW LEVEL SECURITY" in text

    # Verify strict AST isolation across backend/app/engine/ and all OB-09 production files
    # (excluding pre-existing composition-layer skill_loader.py tested by test_skill_registry.py).
    app_dir = REPO_ROOT / "backend" / "app"
    violations: list[str] = []
    for py_file in sorted(app_dir.rglob("*.py")):
        if py_file.name == "skill_loader.py" and py_file.parent.name == "services":
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if "skills_rd" in alias.name.split("."):
                        violations.append(f"{py_file}:{node.lineno}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if "skills_rd" in mod.split("."):
                    violations.append(f"{py_file}:{node.lineno}")
    assert violations == []
