from __future__ import annotations

import argparse
import base64
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import tempfile
from typing import Any
from urllib.parse import quote

from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import service_account
import httpx
from supabase import create_client

SHEETS_API_BASE = "https://sheets.googleapis.com/v4/spreadsheets"
DOCS_API_BASE = "https://docs.googleapis.com/v1/documents"
GOOGLE_SCOPES = (
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/documents",
)

CLOSE_EVENT_TYPES = frozenset(
    {"CLOSE_TP", "CLOSE_SL", "CLOSE_MANUAL", "CLOSE_TIME_STOP"}
)

FAILURE_TAXONOMY_CATEGORIES: tuple[str, ...] = (
    "GOOD_EXECUTION",
    "BREAKEVEN_PROTECTED",
    "STOP_TOO_TIGHT",
    "GAVE_BACK_PROFIT",
    "FAKEOUT",
    "REGIME_HEADWIND",
    "FUNDING_DRAG",
    "TIME_DECAY",
    "BAD_RR_REALIZATION",
)

OVERVIEW_DAILY_HEADERS: list[str] = [
    "date_utc",
    "release_version",
    "operator_open",
    "operator_closed",
    "operator_pf",
    "operator_win_rate",
    "operator_net_r",
    "shadow_core_open",
    "shadow_core_closed",
    "shadow_core_pf",
    "shadow_core_win_rate",
    "shadow_core_net_r",
    "shadow_lab_open",
    "shadow_lab_closed",
    "shadow_lab_pf",
    "shadow_lab_win_rate",
    "shadow_lab_net_r",
    "memory_lessons_total",
    "tier1_llm_calls_today",
    "tier2_llm_calls_today",
    "last_synced_utc",
]

SLEEVE_PERFORMANCE_HEADERS: list[str] = [
    "tier",
    "sleeve_code",
    "open_count",
    "closed_count",
    "wins",
    "losses",
    "win_rate",
    "profit_factor",
    "avg_r",
    "net_r",
    "avg_mfe_r",
    "avg_mae_r",
    "health_status",
]

FAILURE_TAXONOMY_HEADERS: list[str] = [
    "mistake_category",
    "count",
    "share_pct",
    "total_r",
    "avg_r",
    "operator_count",
    "shadow_core_count",
    "shadow_lab_count",
    "last_seen_utc",
]

RECENT_LESSONS_HEADERS: list[str] = [
    "created_at",
    "ledger_tier",
    "sleeve_code",
    "symbol",
    "asset_class",
    "outcome",
    "mistake_category",
    "pnl_r",
    "mfe_r",
    "mae_r",
    "lesson_summary",
]

IDE_USAGE_STATS_HEADERS: list[str] = [
    "synced_at_utc",
    "today_tokens",
    "week_tokens",
    "month_tokens",
    "all_time_tokens",
    "total_requests",
    "gemini_5h_pct",
    "gemini_weekly_pct",
    "claude_5h_pct",
    "claude_weekly_pct",
    "model_breakdown_summary",
    "latest_chat_tokens",
    "latest_chat_reqs",
    "conversations_scanned",
]

_MIN_USAGE_EPOCH_S = 1577836800  # 2020-01-01T00:00:00Z
_MAX_USAGE_EPOCH_S = 4_000_000_000


def _load_dotenv_if_present() -> None:
    """Load key=value pairs from repo-root .env or backend/.env without overwriting os.environ."""
    script_dir = Path(__file__).resolve().parent
    candidates = [script_dir.parents[1] / ".env", script_dir.parent / ".env"]
    for env_path in candidates:
        if not env_path.is_file():
            continue
        try:
            for raw_line in env_path.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = val
        except OSError:
            continue


def _finite_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return num if math.isfinite(num) else default


def _compute_pf(gross_profit: float, gross_loss: float) -> float:
    if gross_loss > 0.0:
        return round(gross_profit / gross_loss, 4)
    if gross_profit > 0.0:
        return 99.99
    return 0.0


def _classify_health(closed_count: int, avg_r: float) -> str:
    if closed_count < 10:
        return "CALIBRATING"
    if avg_r >= 0.15:
        return "HEALTHY"
    if avg_r >= -0.10:
        return "WATCH"
    return "DEGRADED"


def _normalize_sleeve(tier: str, raw: Any) -> str:
    text = str(raw or "").upper().strip()
    if text.startswith("LAB_"):
        return text
    if "SHORT" in text:
        return "EMA_PULLBACK_SHORT"
    if "SQUEEZE" in text:
        return "VOLATILITY_SQUEEZE"
    if tier == "SHADOW_LAB" and text:
        return text
    return "EMA_PULLBACK"


def _compute_trade_r(ev: dict[str, Any], open_ev: dict[str, Any]) -> float:
    raw_r = ev.get("realized_r")
    if raw_r is not None:
        return _finite_float(raw_r, 0.0)
    pnl = _finite_float(ev.get("realized_pnl"), 0.0)
    entry_p = _finite_float(open_ev.get("price"), 0.0)
    init_sl = _finite_float(
        ev.get("initial_stop_loss")
        or open_ev.get("initial_stop_loss")
        or open_ev.get("stop_loss"),
        0.0,
    )
    qty = _finite_float(ev.get("quantity") or open_ev.get("quantity"), 0.0)
    side = str(ev.get("side") or open_ev.get("side") or "LONG").upper().strip()
    risk_usd = (
        (init_sl - entry_p) * qty
        if side in ("SHORT", "SELL")
        else (entry_p - init_sl) * qty
    )
    return round(pnl / risk_usd, 4) if risk_usd > 0.0 else 0.0


def _summarize_tier_events(
    events: list[dict[str, Any]],
    *,
    tier: str,
) -> tuple[dict[str, Any], dict[tuple[str, str], dict[str, Any]]]:
    ordered = sorted(
        events,
        key=lambda r: str(r.get("created_at") or ""),
    )
    open_by_id: dict[str, dict[str, Any]] = {}
    sleeves: dict[tuple[str, str], dict[str, Any]] = {}

    def _bucket(sleeve_code: str) -> dict[str, Any]:
        key = (tier, sleeve_code)
        if key not in sleeves:
            sleeves[key] = {
                "open_ids": set(),
                "closed": 0,
                "wins": 0,
                "losses": 0,
                "gross_profit": 0.0,
                "gross_loss": 0.0,
                "sum_r": 0.0,
                "sum_mfe": 0.0,
                "sum_mae": 0.0,
            }
        return sleeves[key]

    closed_count = 0
    wins = 0
    gross_profit = 0.0
    gross_loss = 0.0
    net_r = 0.0

    for ev in ordered:
        trade_id = str(ev.get("trade_id") or "").strip()
        ev_type = str(ev.get("event_type") or "").upper().strip()
        if ev_type == "OPEN":
            sleeve = _normalize_sleeve(
                tier, ev.get("sleeve_code") or ev.get("strategy_name")
            )
            if trade_id:
                open_by_id[trade_id] = ev
                _bucket(sleeve)["open_ids"].add(trade_id)
            continue
        if ev_type not in CLOSE_EVENT_TYPES:
            continue

        open_ev = open_by_id.pop(trade_id, {}) if trade_id else {}
        sleeve = _normalize_sleeve(
            tier,
            ev.get("sleeve_code")
            or ev.get("strategy_name")
            or open_ev.get("sleeve_code")
            or open_ev.get("strategy_name"),
        )
        bkt = _bucket(sleeve)
        if trade_id:
            bkt["open_ids"].discard(trade_id)

        pnl = _finite_float(ev.get("realized_pnl"), 0.0)
        r_val = _compute_trade_r(ev, open_ev)
        mfe_r = _finite_float(ev.get("mfe_r"), 0.0)
        mae_r = _finite_float(ev.get("mae_r"), 0.0)

        closed_count += 1
        bkt["closed"] += 1
        net_r += r_val
        bkt["sum_r"] += r_val
        bkt["sum_mfe"] += mfe_r
        bkt["sum_mae"] += mae_r

        be_armed = bool(ev.get("breakeven_armed") or open_ev.get("breakeven_armed"))
        is_breakeven = ev_type == "CLOSE_SL" and (
            (be_armed and -0.10 <= r_val <= 0.20)
            or (mfe_r >= 1.0 and -0.05 <= r_val <= 0.15)
        )
        if not is_breakeven:
            if pnl > 0.0:
                wins += 1
                gross_profit += pnl
                bkt["wins"] += 1
                bkt["gross_profit"] += pnl
            elif pnl < 0.0:
                gross_loss += abs(pnl)
                bkt["losses"] += 1
                bkt["gross_loss"] += abs(pnl)

    decisive_total = wins + sum(int(b["losses"]) for b in sleeves.values())
    tier_summary = {
        "open": len(open_by_id),
        "closed": closed_count,
        "pf": _compute_pf(gross_profit, gross_loss),
        "win_rate": round(wins / decisive_total, 4) if decisive_total > 0 else 0.0,
        "net_r": round(net_r, 4),
    }
    return tier_summary, sleeves


def resolve_release_version() -> str:
    """Resolve canonical release version from env, backend/app/core/version.py, main.py, or frontend version.ts."""
    env_ver = (os.getenv("KAIRO_RELEASE_VERSION") or "").strip()
    if env_ver:
        return env_ver
    repo_root = Path(__file__).resolve().parents[2]
    version_py = repo_root / "backend" / "app" / "core" / "version.py"
    if version_py.is_file():
        m0 = re.search(
            r'APP_VERSION\s*=\s*["\']v?([0-9]+\.[0-9]+\.[0-9]+[^"\']*)["\']',
            version_py.read_text(encoding="utf-8"),
        )
        if m0:
            return f"v{m0.group(1).strip()}"
    main_py = repo_root / "backend" / "app" / "main.py"
    if main_py.is_file():
        m = re.search(r'version\s*=\s*["\']([0-9]+\.[0-9]+\.[0-9]+[^"\']*)["\']', main_py.read_text(encoding="utf-8"))
        if m:
            ver = m.group(1).strip()
            return ver if ver.startswith("v") else f"v{ver}"
    ver_ts = repo_root / "frontend" / "src" / "lib" / "version.ts"
    if ver_ts.is_file():
        m2 = re.search(r'APP_VERSION\s*=\s*["\'](v?[0-9]+\.[0-9]+\.[0-9]+[^"\']*)["\']', ver_ts.read_text(encoding="utf-8"))
        if m2:
            ver = m2.group(1).strip()
            return ver if ver.startswith("v") else f"v{ver}"
    return "v0.0.0-unknown"


def _assert_not_anon_supabase_key(key: str) -> None:
    """Fail fast if SUPABASE_SERVICE_ROLE_KEY is accidentally an 'anon' JWT blocked by RLS."""
    parts = key.strip().split(".")
    if len(parts) != 3:
        return
    try:
        payload_b64 = parts[1]
        pad = (-len(payload_b64)) % 4
        if pad:
            payload_b64 += "=" * pad
        decoded = base64.urlsafe_b64decode(payload_b64.encode("ascii")).decode("utf-8")
        claims = json.loads(decoded)
    except Exception:
        return
    if isinstance(claims, dict) and str(claims.get("role") or "").lower().strip() == "anon":
        raise RuntimeError(
            "FAIL-FAST: SUPABASE_SERVICE_ROLE_KEY has JWT role='anon' (RLS will silently return empty arrays). "
            "Configure the service_role key."
        )


def validate_telemetry_snapshot(
    snapshot: dict[str, list[dict[str, Any]]],
    *,
    allow_empty: bool = False,
) -> None:
    """Refuse to overwrite live telemetry sheets if all 4 Supabase tables returned 0 rows."""
    if allow_empty:
        return
    total = (
        len(snapshot.get("paper_events") or [])
        + len(snapshot.get("shadow_events") or [])
        + len(snapshot.get("memory_rows") or [])
        + len(snapshot.get("bot_runs") or [])
    )
    if total == 0:
        raise RuntimeError(
            "FAIL-FAST: Supabase snapshot returned 0 rows across all 4 tables "
            "(paper_events, shadow_events, memory_rows, bot_runs); "
            "refusing to overwrite Google Sheets with zeros. Pass --allow-empty to override."
        )


_OVERVIEW_COUNT_INDICES: tuple[int, ...] = (2, 3, 7, 8, 12, 13, 17)


def validate_against_existing_sheet(
    existing_values: list[list[Any]],
    payloads: dict[str, Any],
    *,
    allow_zero_overwrite: bool = False,
) -> None:
    """Abort before any PUT/CLEAR if incoming telemetry is all zeros while prior Sheet rows have non-zero history."""
    if allow_zero_overwrite:
        return
    incoming_row = (payloads.get("Overview_Daily") or {}).get("row") or []
    incoming_sum = sum(
        _finite_float(incoming_row[i], 0.0)
        for i in _OVERVIEW_COUNT_INDICES
        if i < len(incoming_row)
    )
    if incoming_sum > 0.0:
        return
    for prior_row in existing_values[1:]:
        prior_sum = sum(
            _finite_float(prior_row[i], 0.0)
            for i in _OVERVIEW_COUNT_INDICES
            if i < len(prior_row)
        )
        if prior_sum > 0.0:
            raise RuntimeError(
                "FAIL-FAST: Incoming telemetry is all zeros while Overview_Daily contains prior non-zero history; "
                "aborting before clearing or overwriting Sheet tabs."
            )


def build_telemetry_payloads(
    *,
    paper_events: list[dict[str, Any]],
    shadow_events: list[dict[str, Any]],
    memory_rows: list[dict[str, Any]],
    bot_runs: list[dict[str, Any]],
    release_version: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Deterministically build all 4 Google Sheets tab payloads from Supabase rows."""
    resolved_version = (release_version or "").strip() or resolve_release_version()
    ref_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    date_utc = ref_now.strftime("%Y-%m-%d")
    synced_iso = ref_now.isoformat()

    core_events = [
        e for e in shadow_events if str(e.get("tier") or "").upper() == "SHADOW_CORE"
    ]
    lab_events = [
        e for e in shadow_events if str(e.get("tier") or "").upper() == "SHADOW_LAB"
    ]

    op_sum, op_sleeves = _summarize_tier_events(paper_events, tier="OPERATOR")
    core_sum, core_sleeves = _summarize_tier_events(core_events, tier="SHADOW_CORE")
    lab_sum, lab_sleeves = _summarize_tier_events(lab_events, tier="SHADOW_LAB")

    # LLM usage today (deterministic count from bot_runs + agent_memory)
    tier2_today = 0
    for run in bot_runs:
        started = str(run.get("started_at") or "")
        if not started.startswith(date_utc):
            continue
        summary = run.get("summary")
        if isinstance(summary, dict):
            ic = summary.get("investment_committee")
            if isinstance(ic, dict):
                tier2_today += int(ic.get("evaluated") or 0)

    tier1_memory_today = sum(
        1
        for m in memory_rows
        if str(m.get("created_at") or "").startswith(date_utc)
        and str(m.get("rule_source") or "").upper().strip() == "LLM_TIER1"
    )
    tier1_today = (2 * tier2_today) + tier1_memory_today

    overview_row: list[Any] = [
        date_utc,
        resolved_version,
        op_sum["open"],
        op_sum["closed"],
        op_sum["pf"],
        op_sum["win_rate"],
        op_sum["net_r"],
        core_sum["open"],
        core_sum["closed"],
        core_sum["pf"],
        core_sum["win_rate"],
        core_sum["net_r"],
        lab_sum["open"],
        lab_sum["closed"],
        lab_sum["pf"],
        lab_sum["win_rate"],
        lab_sum["net_r"],
        len(memory_rows),
        tier1_today,
        tier2_today,
        synced_iso,
    ]

    # Sleeve_Performance (A2:M)
    all_sleeves = {**op_sleeves, **core_sleeves, **lab_sleeves}
    tier_order = {"OPERATOR": 0, "SHADOW_CORE": 1, "SHADOW_LAB": 2}
    sleeve_rows: list[list[Any]] = []
    for (tier, sleeve_code), bkt in sorted(
        all_sleeves.items(),
        key=lambda kv: (tier_order.get(kv[0][0], 9), kv[0][1]),
    ):
        closed_n = int(bkt["closed"])
        wins_n = int(bkt["wins"])
        losses_n = int(bkt["losses"])
        avg_r = round(bkt["sum_r"] / closed_n, 4) if closed_n > 0 else 0.0
        avg_mfe = round(bkt["sum_mfe"] / closed_n, 4) if closed_n > 0 else 0.0
        avg_mae = round(bkt["sum_mae"] / closed_n, 4) if closed_n > 0 else 0.0
        sleeve_rows.append(
            [
                tier,
                sleeve_code,
                len(bkt["open_ids"]),
                closed_n,
                wins_n,
                losses_n,
                round(wins_n / (wins_n + losses_n), 4) if (wins_n + losses_n) > 0 else 0.0,
                _compute_pf(bkt["gross_profit"], bkt["gross_loss"]),
                avg_r,
                round(bkt["sum_r"], 4),
                avg_mfe,
                avg_mae,
                _classify_health(closed_n, avg_r),
            ]
        )

    # Failure_Taxonomy (A2:I) — always 9 canonical categories
    ordered_mem = sorted(
        memory_rows,
        key=lambda r: str(r.get("created_at") or ""),
        reverse=True,
    )
    total_mem = len(ordered_mem)
    tax_map: dict[str, dict[str, Any]] = {
        cat: {
            "count": 0,
            "total_r": 0.0,
            "op": 0,
            "core": 0,
            "lab": 0,
            "last_seen": "",
        }
        for cat in FAILURE_TAXONOMY_CATEGORIES
    }
    for row in ordered_mem:
        cat = str(row.get("mistake_category") or "").upper().strip()
        if cat not in tax_map:
            continue
        entry = tax_map[cat]
        entry["count"] += 1
        entry["total_r"] += _finite_float(row.get("pnl_r"), 0.0)
        tier = str(row.get("ledger_tier") or "OPERATOR").upper().strip()
        if tier == "SHADOW_CORE":
            entry["core"] += 1
        elif tier == "SHADOW_LAB":
            entry["lab"] += 1
        else:
            entry["op"] += 1
        ts = str(row.get("created_at") or "")
        if ts and (not entry["last_seen"] or ts > entry["last_seen"]):
            entry["last_seen"] = ts

    taxonomy_rows: list[list[Any]] = []
    for cat in FAILURE_TAXONOMY_CATEGORIES:
        entry = tax_map[cat]
        cnt = int(entry["count"])
        taxonomy_rows.append(
            [
                cat,
                cnt,
                round((cnt / total_mem) * 100.0, 2) if total_mem > 0 else 0.0,
                round(entry["total_r"], 4),
                round(entry["total_r"] / cnt, 4) if cnt > 0 else 0.0,
                entry["op"],
                entry["core"],
                entry["lab"],
                entry["last_seen"],
            ]
        )

    # Recent_Lessons (A2:K) — latest 50 rows
    recent_rows: list[list[Any]] = []
    for row in ordered_mem[:50]:
        recent_rows.append(
            [
                str(row.get("created_at") or ""),
                str(row.get("ledger_tier") or "OPERATOR").upper().strip(),
                str(row.get("sleeve_code") or row.get("strategy") or "EMA_PULLBACK"),
                str(row.get("symbol") or "").upper().strip(),
                str(row.get("asset_class") or "US").upper().strip(),
                str(row.get("outcome") or ""),
                str(row.get("mistake_category") or "NONE"),
                _finite_float(row.get("pnl_r"), 0.0),
                _finite_float(row.get("mfe_r"), 0.0),
                _finite_float(row.get("mae_r"), 0.0),
                str(row.get("lesson_summary") or "").strip(),
            ]
        )

    return {
        "date_utc": date_utc,
        "Overview_Daily": {
            "headers": OVERVIEW_DAILY_HEADERS,
            "row": overview_row,
        },
        "Sleeve_Performance": {
            "headers": SLEEVE_PERFORMANCE_HEADERS,
            "rows": sleeve_rows,
        },
        "Failure_Taxonomy": {
            "headers": FAILURE_TAXONOMY_HEADERS,
            "rows": taxonomy_rows,
        },
        "Recent_Lessons": {
            "headers": RECENT_LESSONS_HEADERS,
            "rows": recent_rows,
        },
    }


def load_service_account_info() -> dict[str, Any] | None:
    """Load Google Service Account JSON from KEN_BRIDGE_SA_JSON_B64 or KEN_BRIDGE_SA_JSON_PATH."""
    b64_raw = (os.getenv("KEN_BRIDGE_SA_JSON_B64") or "").strip()
    if b64_raw:
        cleaned = b64_raw
        if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ("'", '"'):
            cleaned = cleaned[1:-1].strip()
        if cleaned.startswith("{"):
            return dict(json.loads(cleaned))
        compact = "".join(cleaned.split())
        pad = (-len(compact)) % 4
        if pad:
            compact += "=" * pad
        decoded = base64.b64decode(compact).decode("utf-8")
        return dict(json.loads(decoded))

    path_raw = (os.getenv("KEN_BRIDGE_SA_JSON_PATH") or "").strip()
    if path_raw:
        sa_path = Path(path_raw)
        if not sa_path.is_file():
            raise FileNotFoundError(f"Service account file not found: {sa_path}")
        return dict(json.loads(sa_path.read_text(encoding="utf-8")))

    return None


def get_google_access_token(sa_info: dict[str, Any]) -> str:
    """Mint a short-lived OAuth2 Bearer token for Sheets & Docs APIs."""
    creds = service_account.Credentials.from_service_account_info(
        sa_info,
        scopes=list(GOOGLE_SCOPES),
    )
    creds.refresh(GoogleAuthRequest())
    if not creds.token:
        raise RuntimeError("Failed to obtain Google OAuth2 access token.")
    return str(creds.token)


def fetch_supabase_snapshot() -> dict[str, list[dict[str, Any]]]:
    """Read live Quant Lab tables directly from Supabase (zero Railway wakeups)."""
    url = (os.getenv("SUPABASE_URL") or "").strip()
    key = (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    if not url or not key:
        raise RuntimeError(
            "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required for telemetry sync."
        )
    _assert_not_anon_supabase_key(key)
    db = create_client(url, key)
    paper = (
        db.table("kairo_paper_ledger")
        .select("*")
        .order("created_at", desc=False)
        .limit(2000)
        .execute()
    )
    shadow = (
        db.table("kairo_shadow_ledger")
        .select("*")
        .order("created_at", desc=False)
        .limit(2000)
        .execute()
    )
    memory = (
        db.table("kairo_agent_memory")
        .select("*")
        .order("created_at", desc=True)
        .limit(500)
        .execute()
    )
    runs = (
        db.table("kairo_bot_runs")
        .select("*")
        .order("started_at", desc=True)
        .limit(30)
        .execute()
    )
    return {
        "paper_events": [dict(r) for r in (paper.data or [])],
        "shadow_events": [dict(r) for r in (shadow.data or [])],
        "memory_rows": [dict(r) for r in (memory.data or [])],
        "bot_runs": [dict(r) for r in (runs.data or [])],
    }


def _sheets_put(
    client: httpx.Client,
    sheet_id: str,
    range_a1: str,
    values: list[list[Any]],
) -> None:
    enc_range = quote(range_a1, safe="!:")
    resp = client.put(
        f"{SHEETS_API_BASE}/{sheet_id}/values/{enc_range}",
        params={"valueInputOption": "USER_ENTERED"},
        json={"range": range_a1, "majorDimension": "ROWS", "values": values},
    )
    resp.raise_for_status()


def _sheets_clear(client: httpx.Client, sheet_id: str, range_a1: str) -> None:
    enc_range = quote(range_a1, safe="!:")
    resp = client.post(f"{SHEETS_API_BASE}/{sheet_id}/values/{enc_range}:clear", json={})
    resp.raise_for_status()


def sync_sheets_telemetry(
    *,
    sheet_id: str,
    access_token: str,
    payloads: dict[str, Any],
    allow_zero_overwrite: bool = False,
    transport: httpx.BaseTransport | None = None,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Push all 4 Quant Lab tabs to Google Sheets via Sheets API v4."""
    headers = {"Authorization": f"Bearer {access_token}"}
    with httpx.Client(headers=headers, timeout=timeout, transport=transport) as client:
        # 1. Overview_Daily: read existing rows and run fail-fast guard BEFORE any write/clear
        ov = payloads["Overview_Daily"]
        date_utc = str(payloads["date_utc"])
        enc_ov = quote("Overview_Daily!A1:U", safe="!:")
        get_resp = client.get(f"{SHEETS_API_BASE}/{sheet_id}/values/{enc_ov}")
        get_resp.raise_for_status()
        existing_values = get_resp.json().get("values") or []
        validate_against_existing_sheet(
            existing_values,
            payloads,
            allow_zero_overwrite=allow_zero_overwrite,
        )

        if not existing_values:
            _sheets_put(client, sheet_id, "Overview_Daily!A1:U1", [ov["headers"]])

        match_row_idx: int | None = None
        for idx, row in enumerate(existing_values[1:], start=2):
            if row and str(row[0]).strip() == date_utc:
                match_row_idx = idx
                break

        if match_row_idx is not None:
            _sheets_put(
                client,
                sheet_id,
                f"Overview_Daily!A{match_row_idx}:U{match_row_idx}",
                [ov["row"]],
            )
            overview_action = f"updated_row_{match_row_idx}"
        else:
            enc_append = quote("Overview_Daily!A1:U1", safe="!:")
            app_resp = client.post(
                f"{SHEETS_API_BASE}/{sheet_id}/values/{enc_append}:append",
                params={
                    "valueInputOption": "USER_ENTERED",
                    "insertDataOption": "INSERT_ROWS",
                },
                json={"values": [ov["row"]]},
            )
            app_resp.raise_for_status()
            overview_action = "appended_row"

        # 2-4. Replace table tabs cleanly
        tab_specs = (
            ("Sleeve_Performance", "M"),
            ("Failure_Taxonomy", "I"),
            ("Recent_Lessons", "K"),
        )
        tab_counts: dict[str, int] = {}
        for tab_name, end_col in tab_specs:
            tab_data = payloads[tab_name]
            _sheets_put(
                client,
                sheet_id,
                f"{tab_name}!A1:{end_col}1",
                [tab_data["headers"]],
            )
            _sheets_clear(client, sheet_id, f"{tab_name}!A2:{end_col}")
            rows = tab_data["rows"]
            if rows:
                _sheets_put(
                    client,
                    sheet_id,
                    f"{tab_name}!A2:{end_col}{1 + len(rows)}",
                    rows,
                )
            tab_counts[tab_name] = len(rows)

    return {
        "status": "ok",
        "overview_action": overview_action,
        "tab_row_counts": tab_counts,
    }


def _extract_paragraph_text(para: dict[str, Any]) -> str:
    parts: list[str] = []
    for elem in para.get("elements") or []:
        tr = elem.get("textRun")
        if isinstance(tr, dict) and isinstance(tr.get("content"), str):
            parts.append(tr["content"])
    return "".join(parts).strip()


def _is_heading_paragraph(para: dict[str, Any]) -> bool:
    style = para.get("paragraphStyle")
    if not isinstance(style, dict):
        return False
    named = str(style.get("namedStyleType") or "").upper().strip()
    return named.startswith("HEADING_")


def _normalize_heading_label(text: str) -> str:
    cleaned = re.sub(r"^\s*(?:section\s*\d+\s*[:.\-]\s*|\d+\s*[.)\-:]\s*|#+\s*)", "", text.strip(), flags=re.IGNORECASE)
    return " ".join(cleaned.lower().split())


def _find_sync_log_target(doc_json: dict[str, Any]) -> dict[str, Any]:
    """Deterministically locate the Section 6 / Sync Log table or heading anchor.

    - Strictly prefers an exact 'Sync Log' heading (e.g. HEADING_2 'Sync Log') or a
      Section 6 heading containing 'Sync Log'. Never matches arbitrary body prose and
      never touches tables in earlier sections (such as Section 3).
    - Aborts with ValueError if no valid Sync Log heading anchor exists.
    """
    content = (doc_json.get("body") or {}).get("content") or []
    exact_anchor_idx: int | None = None
    section6_anchor_idx: int | None = None

    for idx, block in enumerate(content):
        para = block.get("paragraph")
        if not isinstance(para, dict):
            continue
        raw_text = _extract_paragraph_text(para)
        if not raw_text:
            continue
        is_heading = _is_heading_paragraph(para)
        norm_label = _normalize_heading_label(raw_text)
        lower_full = " ".join(raw_text.lower().split())

        if norm_label == "sync log" and (is_heading or len(raw_text) <= 24):
            exact_anchor_idx = idx
        elif is_heading and lower_full.startswith("section 6") and "sync log" in lower_full:
            section6_anchor_idx = idx

    anchor_idx = exact_anchor_idx if exact_anchor_idx is not None else section6_anchor_idx
    if anchor_idx is None:
        raise ValueError(
            "Sync Log heading anchor not found under Section 6; aborting cleanly without modifying Doc."
        )

    anchor_block = content[anchor_idx]
    anchor_end_index = int(anchor_block.get("endIndex") or 1)

    for next_idx in range(anchor_idx + 1, len(content)):
        blk = content[next_idx]
        if "table" in blk and isinstance(blk.get("table"), dict):
            tbl = blk["table"]
            rows = tbl.get("tableRows") or []
            if rows:
                first_cells = rows[0].get("tableCells") or []
                return {
                    "kind": "table",
                    "table_start_index": int(blk.get("startIndex") or 1),
                    "row_count": len(rows),
                    "col_count": len(first_cells),
                    "table_block": blk,
                }
        para = blk.get("paragraph")
        if isinstance(para, dict) and _is_heading_paragraph(para):
            next_text = _extract_paragraph_text(para)
            if _normalize_heading_label(next_text) != "sync log":
                break

    return {
        "kind": "paragraph",
        "insert_index": anchor_end_index,
    }


def format_doc_log_entry(
    *,
    milestone: str,
    summary: str,
    now: datetime | None = None,
) -> str:
    ref_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    ts = ref_now.strftime("%Y-%m-%d %H:%M UTC")
    return f"- [{ts}] {milestone.strip()}: {summary.strip()}\n"


def append_doc_sync_log(
    *,
    doc_id: str,
    access_token: str,
    milestone: str,
    summary: str,
    author: str = "Antigravity (Local)",
    now: datetime | None = None,
    transport: httpx.BaseTransport | None = None,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Append a dated milestone entry strictly under Section 6 / Sync Log in the Master Baseline Doc."""
    ref_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    date_str = ref_now.strftime("%Y-%m-%d")
    entry_text = format_doc_log_entry(milestone=milestone, summary=summary, now=ref_now)
    headers = {"Authorization": f"Bearer {access_token}"}

    with httpx.Client(headers=headers, timeout=timeout, transport=transport) as client:
        get_resp = client.get(f"{DOCS_API_BASE}/{doc_id}")
        get_resp.raise_for_status()
        target = _find_sync_log_target(get_resp.json())

        if target["kind"] == "table":
            table_start = int(target["table_start_index"])
            last_row_idx = int(target["row_count"]) - 1
            ins_row_resp = client.post(
                f"{DOCS_API_BASE}/{doc_id}:batchUpdate",
                json={
                    "requests": [
                        {
                            "insertTableRow": {
                                "tableCellLocation": {
                                    "tableStartLocation": {"index": table_start},
                                    "rowIndex": last_row_idx,
                                    "columnIndex": 0,
                                },
                                "insertBelow": True,
                            }
                        }
                    ]
                },
            )
            ins_row_resp.raise_for_status()

            get_resp2 = client.get(f"{DOCS_API_BASE}/{doc_id}")
            get_resp2.raise_for_status()
            target2 = _find_sync_log_target(get_resp2.json())
            if target2["kind"] != "table":
                raise RuntimeError("Sync Log table disappeared after insertTableRow.")
            new_rows = target2["table_block"]["table"].get("tableRows") or []
            new_cells = new_rows[-1].get("tableCells") or []
            col_count = len(new_cells)

            if col_count >= 4:
                values = [date_str, author.strip(), milestone.strip(), summary.strip()]
            elif col_count == 3:
                values = [date_str, milestone.strip(), summary.strip()]
            elif col_count == 2:
                values = [f"{date_str} | {milestone.strip()}", summary.strip()]
            else:
                values = [entry_text.strip()]

            cell_inserts: list[tuple[int, str]] = []
            for cell, val in zip(new_cells, values):
                cell_content = cell.get("content") or []
                if not cell_content:
                    continue
                cell_start = int(cell_content[0].get("startIndex") or 0)
                if cell_start > 0 and val:
                    cell_inserts.append((cell_start, val))

            # Insert in descending index order so earlier indices never shift
            cell_inserts.sort(key=lambda item: item[0], reverse=True)
            if cell_inserts:
                fill_resp = client.post(
                    f"{DOCS_API_BASE}/{doc_id}:batchUpdate",
                    json={
                        "requests": [
                            {
                                "insertText": {
                                    "location": {"index": idx},
                                    "text": txt,
                                }
                            }
                            for idx, txt in cell_inserts
                        ]
                    },
                )
                fill_resp.raise_for_status()

            return {
                "status": "ok",
                "mode": "table_row",
                "doc_id": doc_id,
                "table_start_index": table_start,
                "row_index": len(new_rows) - 1,
                "entry": entry_text.strip(),
            }

        insert_index = int(target["insert_index"])
        upd_resp = client.post(
            f"{DOCS_API_BASE}/{doc_id}:batchUpdate",
            json={
                "requests": [
                    {
                        "insertText": {
                            "location": {"index": insert_index},
                            "text": entry_text,
                        }
                    }
                ]
            },
        )
        upd_resp.raise_for_status()

    return {
        "status": "ok",
        "mode": "paragraph",
        "doc_id": doc_id,
        "insert_index": insert_index,
        "entry": entry_text.strip(),
    }


def _collect_paragraph_version_replacements(
    para: dict[str, Any],
    release_version: str,
    version_re: re.Pattern[str],
) -> list[tuple[int, int, str]]:
    replacements: list[tuple[int, int, str]] = []
    for elem in para.get("elements") or []:
        tr = elem.get("textRun")
        if not isinstance(tr, dict):
            continue
        content = tr.get("content")
        start_idx = elem.get("startIndex")
        if not isinstance(content, str) or not isinstance(start_idx, int):
            continue
        for match in version_re.finditer(content):
            if match.group(0) == release_version:
                continue
            replacements.append((start_idx + match.start(), start_idx + match.end(), release_version))
    return replacements


def _find_section_1_version_replacements(
    doc_json: dict[str, Any],
    release_version: str,
) -> list[tuple[int, int, str]]:
    """Find vX.Y.Z tokens strictly within the document intro / Section 1 (before Section 2).

    Never touches Section 2-6 or historical Sync Log rows.
    """
    content = (doc_json.get("body") or {}).get("content") or []
    version_re = re.compile(r"\bv\d+\.\d+\.\d+\b")
    replacements: list[tuple[int, int, str]] = []

    for blk in content:
        para = blk.get("paragraph")
        if isinstance(para, dict):
            raw_text = _extract_paragraph_text(para)
            if _is_heading_paragraph(para):
                lower = " ".join(raw_text.lower().split())
                # Stop once we reach Section 2 or any later numbered section.
                if re.match(r"^(?:section\s*)?[2-9]\b", lower):
                    break
            replacements.extend(_collect_paragraph_version_replacements(para, release_version, version_re))
            continue

        tbl = blk.get("table")
        if isinstance(tbl, dict):
            for row in tbl.get("tableRows") or []:
                for cell in row.get("tableCells") or []:
                    for c_blk in cell.get("content") or []:
                        c_para = c_blk.get("paragraph")
                        if isinstance(c_para, dict):
                            replacements.extend(
                                _collect_paragraph_version_replacements(c_para, release_version, version_re)
                            )
    return replacements


def update_doc_baseline_version(
    *,
    doc_id: str,
    access_token: str,
    release_version: str,
    transport: httpx.BaseTransport | None = None,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Update vX.Y.Z version tags strictly inside Section 1 / header of the Master Baseline Doc."""
    normalized = release_version.strip()
    if not normalized.startswith("v"):
        normalized = f"v{normalized}"
    headers = {"Authorization": f"Bearer {access_token}"}

    with httpx.Client(headers=headers, timeout=timeout, transport=transport) as client:
        get_resp = client.get(f"{DOCS_API_BASE}/{doc_id}")
        get_resp.raise_for_status()
        replacements = _find_section_1_version_replacements(get_resp.json(), normalized)
        if not replacements:
            return {
                "status": "ok",
                "doc_id": doc_id,
                "release_version": normalized,
                "updated_count": 0,
            }

        # Apply edits in descending index order so earlier offsets never shift.
        replacements.sort(key=lambda item: item[0], reverse=True)
        requests: list[dict[str, Any]] = []
        for start_i, end_i, new_text in replacements:
            requests.append(
                {
                    "deleteContentRange": {
                        "range": {"startIndex": start_i, "endIndex": end_i},
                    }
                }
            )
            requests.append(
                {
                    "insertText": {
                        "location": {"index": start_i},
                        "text": new_text,
                    }
                }
            )

        upd_resp = client.post(
            f"{DOCS_API_BASE}/{doc_id}:batchUpdate",
            json={"requests": requests},
        )
        upd_resp.raise_for_status()

    return {
        "status": "ok",
        "doc_id": doc_id,
        "release_version": normalized,
        "updated_count": len(replacements),
    }


def _find_section_7_bounds(doc_json: dict[str, Any]) -> tuple[int, int]:
    """Locate the [start_idx, end_idx) block slice for Section 7 (Outbox) in doc body content."""
    content = (doc_json.get("body") or {}).get("content") or []
    start_idx: int | None = None
    for idx, blk in enumerate(content):
        para = blk.get("paragraph")
        if not isinstance(para, dict):
            continue
        raw_text = _extract_paragraph_text(para)
        if not raw_text:
            continue
        lower = " ".join(raw_text.lower().split())
        if _is_heading_paragraph(para) and (
            lower.startswith("section 7") or "outbox" in lower
        ):
            if lower.startswith("section 7") or (
                "ken -> antigravity outbox" in lower
                or "active execution queue" in lower
            ):
                start_idx = idx
                break
    if start_idx is None:
        raise ValueError(
            "Section 7 (Ken -> Antigravity Outbox) heading not found in Master Baseline Doc."
        )

    end_idx = len(content)
    for idx in range(start_idx + 1, len(content)):
        blk = content[idx]
        para = blk.get("paragraph")
        if isinstance(para, dict) and _is_heading_paragraph(para):
            style = str((para.get("paragraphStyle") or {}).get("namedStyleType") or "").upper()
            raw_text = _extract_paragraph_text(para)
            lower = " ".join(raw_text.lower().split())
            if style == "HEADING_1" or re.match(r"^section\s+[89]\b", lower):
                end_idx = idx
                break
    return start_idx, end_idx


def extract_outbox_section(doc_json: dict[str, Any]) -> str:
    """Extract Section 7 (Ken -> Antigravity Outbox) from a Google Doc JSON payload as plain text."""
    content = (doc_json.get("body") or {}).get("content") or []
    start_idx, end_idx = _find_section_7_bounds(doc_json)
    lines: list[str] = []
    for blk in content[start_idx:end_idx]:
        para = blk.get("paragraph")
        if isinstance(para, dict):
            txt = _extract_paragraph_text(para)
            if not txt:
                continue
            style = str((para.get("paragraphStyle") or {}).get("namedStyleType") or "").upper()
            if style == "HEADING_1":
                lines.append(f"# {txt}")
            elif style == "HEADING_2":
                lines.append("")
                lines.append(f"## {txt}")
            elif style.startswith("HEADING_"):
                lines.append(f"### {txt}")
            else:
                lines.append(txt)
            continue

        tbl = blk.get("table")
        if isinstance(tbl, dict):
            for row in tbl.get("tableRows") or []:
                cells: list[str] = []
                for cell in row.get("tableCells") or []:
                    cell_txt = " ".join(
                        _extract_paragraph_text(cb["paragraph"])
                        for cb in (cell.get("content") or [])
                        if isinstance(cb.get("paragraph"), dict)
                    ).strip()
                    cells.append(cell_txt)
                lines.append(" | ".join(cells))
    return "\n".join(lines).strip()


def pull_doc_outbox(
    *,
    doc_id: str,
    access_token: str,
    transport: httpx.BaseTransport | None = None,
    timeout: float = 20.0,
) -> str:
    """Fetch Section 7 (Ken -> Antigravity Outbox) from the Master Baseline Google Doc."""
    headers = {"Authorization": f"Bearer {access_token}"}
    with httpx.Client(headers=headers, timeout=timeout, transport=transport) as client:
        get_resp = client.get(f"{DOCS_API_BASE}/{doc_id}")
        get_resp.raise_for_status()
        return extract_outbox_section(get_resp.json())


def update_outbox_task_status(
    *,
    doc_id: str,
    access_token: str,
    task_id: str,
    new_status: str,
    note: str = "",
    transport: httpx.BaseTransport | None = None,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Update a Task OB-XX Status token strictly inside Section 7 of the Master Baseline Doc."""
    clean_task = task_id.strip().upper()
    clean_status = new_status.strip()
    if not clean_task or not clean_status:
        raise ValueError("task_id and new_status are required.")

    replacement_status = (
        f"{clean_status} ({note.strip()})" if note.strip() else clean_status
    )
    headers = {"Authorization": f"Bearer {access_token}"}
    with httpx.Client(headers=headers, timeout=timeout, transport=transport) as client:
        get_resp = client.get(f"{DOCS_API_BASE}/{doc_id}")
        get_resp.raise_for_status()
        doc_json = get_resp.json()

        content = (doc_json.get("body") or {}).get("content") or []
        start_idx, end_idx = _find_section_7_bounds(doc_json)

        task_re = re.compile(rf"\b{re.escape(clean_task)}\b", flags=re.IGNORECASE)
        status_re = re.compile(r"Status:\s*([^|\n]+)", flags=re.IGNORECASE)

        target_span: tuple[int, int, str] | None = None
        for blk in content[start_idx:end_idx]:
            para = blk.get("paragraph")
            if not isinstance(para, dict):
                continue
            full_text = _extract_paragraph_text(para)
            if not full_text or not task_re.search(full_text):
                continue
            if "status:" not in full_text.lower():
                continue

            # Map character positions in the concatenated paragraph text back to Doc indices
            segments: list[tuple[int, int, str]] = []
            joined_parts: list[str] = []
            offset = 0
            for elem in para.get("elements") or []:
                tr = elem.get("textRun")
                if not isinstance(tr, dict):
                    continue
                txt = tr.get("content")
                elem_start = elem.get("startIndex")
                if not isinstance(txt, str) or not isinstance(elem_start, int):
                    continue
                segments.append((offset, elem_start, txt))
                joined_parts.append(txt)
                offset += len(txt)

            joined = "".join(joined_parts)
            m = status_re.search(joined)
            if not m:
                continue
            val_start_char = m.start(1)
            val_end_char = m.end(1)
            raw_old = joined[val_start_char:val_end_char]
            trimmed_old = raw_old.strip()
            leading_ws = len(raw_old) - len(raw_old.lstrip())
            trailing_ws = len(raw_old) - len(raw_old.rstrip())
            exact_start_char = val_start_char + leading_ws
            exact_end_char = val_end_char - trailing_ws

            def _char_to_doc_index(pos: int) -> int | None:
                for seg_off, doc_s, seg_txt in segments:
                    if seg_off <= pos <= seg_off + len(seg_txt):
                        return doc_s + (pos - seg_off)
                return None

            doc_start = _char_to_doc_index(exact_start_char)
            doc_end = _char_to_doc_index(exact_end_char)
            if doc_start is not None and doc_end is not None and doc_end > doc_start:
                target_span = (doc_start, doc_end, trimmed_old)
                break

        if target_span is None:
            raise ValueError(
                f"Task '{clean_task}' with Status field not found inside Section 7."
            )

        doc_start, doc_end, old_status = target_span
        if old_status == replacement_status:
            return {
                "status": "ok",
                "doc_id": doc_id,
                "task_id": clean_task,
                "previous_status": old_status,
                "new_status": replacement_status,
                "changed": False,
            }

        upd_resp = client.post(
            f"{DOCS_API_BASE}/{doc_id}:batchUpdate",
            json={
                "requests": [
                    {
                        "deleteContentRange": {
                            "range": {"startIndex": doc_start, "endIndex": doc_end}
                        }
                    },
                    {
                        "insertText": {
                            "location": {"index": doc_start},
                            "text": replacement_status,
                        }
                    },
                ]
            },
        )
        upd_resp.raise_for_status()

    return {
        "status": "ok",
        "doc_id": doc_id,
        "task_id": clean_task,
        "previous_status": old_status,
        "new_status": replacement_status,
        "changed": True,
    }


def _default_agy_capsule_quota_path() -> Path:
    raw = (os.getenv("AGY_CAPSULE_QUOTA_PATH") or "").strip()
    if raw:
        return Path(raw)
    return Path.home() / ".gemini" / "config" / "agy-capsule" / "quota-history.json"


def _default_agy_conversations_dir() -> Path:
    raw = (os.getenv("AGY_CAPSULE_CONVERSATIONS_DIR") or "").strip()
    if raw:
        return Path(raw)
    return Path.home() / ".gemini" / "antigravity" / "conversations"


def _read_varint(buf: bytes, offset: int) -> tuple[int, int]:
    val = 0
    shift = 0
    i = offset
    length = len(buf)
    while i < length and i - offset < 10:
        b = buf[i]
        i += 1
        if i - offset == 10 and b > 1:
            raise ValueError("Invalid 64-bit protobuf varint")
        val |= (b & 0x7F) << shift
        if (b & 0x80) == 0:
            return val, i
        shift += 7
    raise ValueError("Truncated protobuf varint")


def _parse_pb_map(buf: bytes) -> dict[int, list[int | bytes]]:
    fields: dict[int, list[int | bytes]] = {}
    i = 0
    length = len(buf)
    while i < length:
        try:
            tag, i = _read_varint(buf, i)
            fn = tag >> 3
            wt = tag & 7
            if fn == 0:
                break
            if wt == 0:
                val, i = _read_varint(buf, i)
                fields.setdefault(fn, []).append(val)
            elif wt == 2:
                ln, i = _read_varint(buf, i)
                if ln < 0 or i + ln > length:
                    break
                fields.setdefault(fn, []).append(buf[i : i + ln])
                i += ln
            elif wt == 5:
                if i + 4 > length:
                    break
                fields.setdefault(fn, []).append(buf[i : i + 4])
                i += 4
            elif wt == 1:
                if i + 8 > length:
                    break
                fields.setdefault(fn, []).append(buf[i : i + 8])
                i += 8
            else:
                break
        except ValueError:
            break
    return fields


def _pb_bytes(val: Any) -> bytes:
    return val if isinstance(val, (bytes, bytearray)) else b""


def _pb_int(fields: dict[int, list[int | bytes]], field_num: int) -> int:
    vals = fields.get(field_num)
    if not vals:
        return 0
    first = vals[0]
    return int(first) if isinstance(first, int) else 0


def _pb_text(fields: dict[int, list[int | bytes]], field_num: int) -> str:
    vals = fields.get(field_num)
    if not vals:
        return ""
    first = vals[0]
    if isinstance(first, (bytes, bytearray)):
        return bytes(first).decode("utf-8", errors="ignore")
    return ""


def _parse_usage_row_pb(
    data: bytes,
    step_metadata_by_idx: dict[int, bytes],
) -> dict[str, Any] | None:
    """Decode one CortexStepGeneratorMetadata row into aggregated token counters only."""
    top = _parse_pb_map(data)
    chat_raw = top.get(1)
    if not chat_raw:
        return None
    chat = _parse_pb_map(_pb_bytes(chat_raw[0]))
    usage_raw = chat.get(4)
    usage = _parse_pb_map(_pb_bytes(usage_raw[0])) if usage_raw else {}

    uncached = max(0, _pb_int(usage, 2))
    output = max(0, _pb_int(usage, 3))
    cache_write = max(0, _pb_int(usage, 4))
    cache_read = max(0, _pb_int(usage, 5))
    total = uncached + cache_read + cache_write + output
    if total <= 0:
        return None

    def _stamp_sec(raw_stamp: Any) -> int:
        if not isinstance(raw_stamp, (bytes, bytearray)):
            return 0
        return _pb_int(_parse_pb_map(bytes(raw_stamp)), 1)

    started_at: int | None = None
    csm_raw = chat.get(9)
    if csm_raw:
        csm = _parse_pb_map(_pb_bytes(csm_raw[0]))
        ts_raw = csm.get(4)
        if ts_raw:
            cand = _stamp_sec(ts_raw[0])
            if _MIN_USAGE_EPOCH_S <= cand < _MAX_USAGE_EPOCH_S:
                started_at = cand

    if started_at is None:
        for entry in top.get(2) or []:
            if isinstance(entry, int):
                meta = step_metadata_by_idx.get(entry)
                if meta:
                    ts_vals = _parse_pb_map(meta).get(1)
                    if ts_vals:
                        cand = _stamp_sec(ts_vals[0])
                        if _MIN_USAGE_EPOCH_S <= cand < _MAX_USAGE_EPOCH_S:
                            started_at = cand
                            break
            elif isinstance(entry, (bytes, bytearray)):
                off = 0
                raw_b = bytes(entry)
                while off < len(raw_b):
                    try:
                        s_idx, off = _read_varint(raw_b, off)
                    except ValueError:
                        break
                    meta = step_metadata_by_idx.get(s_idx)
                    if meta:
                        ts_vals = _parse_pb_map(meta).get(1)
                        if ts_vals:
                            cand = _stamp_sec(ts_vals[0])
                            if _MIN_USAGE_EPOCH_S <= cand < _MAX_USAGE_EPOCH_S:
                                started_at = cand
                                break
                if started_at is not None:
                    break

    api_provider = _pb_int(usage, 6)
    response_id = _pb_text(usage, 11)
    message_id = _pb_text(usage, 7)
    dedup_id = f"r{api_provider}:{response_id}" if response_id else (f"m{api_provider}:{message_id}" if message_id else "")

    model_name = (_pb_text(chat, 21) or _pb_text(chat, 19)).strip()[:80]
    return {
        "id": dedup_id,
        "at": started_at,
        "model": model_name or "unknown",
        "uncached": uncached,
        "cache_read": cache_read,
        "cache_write": cache_write,
        "output": output,
        "total": total,
    }


def _read_conversation_usage_readonly(db_path: Path) -> list[dict[str, Any]]:
    """Read aggregated token counters from one Antigravity conversation DB without locking it."""
    wal_path = Path(f"{db_path}-wal")
    shm_path = Path(f"{db_path}-shm")
    has_active_wal = wal_path.is_file() and wal_path.stat().st_size > 0

    def _query(conn: sqlite3.Connection) -> list[dict[str, Any]]:
        cur = conn.cursor()
        has_gen = cur.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='gen_metadata'"
        ).fetchone()
        if not has_gen:
            return []
        has_steps = cur.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='steps'"
        ).fetchone()
        step_meta: dict[int, bytes] = {}
        if has_steps:
            # Strictly read idx and metadata timestamp only; NEVER read step_payload/prompts.
            for s_idx, meta in cur.execute("SELECT idx, metadata FROM steps"):
                if isinstance(s_idx, int) and isinstance(meta, (bytes, bytearray)):
                    step_meta[s_idx] = bytes(meta)
        rows: list[dict[str, Any]] = []
        for (data,) in cur.execute("SELECT data FROM gen_metadata ORDER BY idx ASC"):
            if not isinstance(data, (bytes, bytearray)):
                continue
            parsed = _parse_usage_row_pb(bytes(data), step_meta)
            if parsed is not None:
                rows.append(parsed)
        return rows

    if not has_active_wal:
        uri = f"file:{db_path.as_posix()}?mode=ro&immutable=1"
        conn = sqlite3.connect(uri, uri=True, timeout=0.5)
        try:
            return _query(conn)
        finally:
            conn.close()

    with tempfile.TemporaryDirectory(prefix="kairo_agy_ro_") as tmp_dir:
        tmp_db = Path(tmp_dir) / db_path.name
        shutil.copy2(db_path, tmp_db)
        if wal_path.is_file():
            shutil.copy2(wal_path, Path(f"{tmp_db}-wal"))
        if shm_path.is_file():
            shutil.copy2(shm_path, Path(f"{tmp_db}-shm"))
        uri = f"file:{tmp_db.as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=0.5)
        try:
            return _query(conn)
        finally:
            conn.close()


def _parse_agy_quota_history(quota_path: Path) -> dict[str, float | None]:
    """Parse latest 5h/weekly remaining quota percentages from agy-capsule quota-history.json."""
    result: dict[str, float | None] = {
        "gemini_5h_pct": None,
        "gemini_weekly_pct": None,
        "claude_5h_pct": None,
        "claude_weekly_pct": None,
    }
    if not quota_path.is_file():
        return result
    try:
        raw = json.loads(quota_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return result

    accounts = raw.get("accounts")
    if not isinstance(accounts, dict) or not accounts:
        return result

    best_acct: dict[str, Any] | None = None
    best_at = -1
    for acct in accounts.values():
        if not isinstance(acct, dict):
            continue
        pools = acct.get("pools")
        if not isinstance(pools, dict):
            continue
        latest_at = -1
        for pool in pools.values():
            if not isinstance(pool, dict):
                continue
            for win_key in ("5h", "weekly"):
                win = pool.get(win_key)
                if isinstance(win, dict) and isinstance(win.get("last"), dict):
                    at_val = int(win["last"].get("at") or 0)
                    if at_val > latest_at:
                        latest_at = at_val
        if latest_at > best_at:
            best_at = latest_at
            best_acct = acct

    if not isinstance(best_acct, dict):
        return result
    pools = best_acct.get("pools")
    if not isinstance(pools, dict):
        return result

    def _pool_pct(pool_obj: dict[str, Any], win_key: str) -> float | None:
        win = pool_obj.get(win_key)
        if not isinstance(win, dict) or not isinstance(win.get("last"), dict):
            return None
        pct_raw = win["last"].get("pct")
        if pct_raw is None:
            return None
        try:
            return round(float(pct_raw) / 10.0, 1)
        except (TypeError, ValueError):
            return None

    for pool_name, pool_obj in pools.items():
        if not isinstance(pool_obj, dict):
            continue
        low = str(pool_name).lower()
        if "gemini" in low:
            result["gemini_5h_pct"] = _pool_pct(pool_obj, "5h")
            result["gemini_weekly_pct"] = _pool_pct(pool_obj, "weekly")
        elif "claude" in low or "gpt" in low:
            result["claude_5h_pct"] = _pool_pct(pool_obj, "5h")
            result["claude_weekly_pct"] = _pool_pct(pool_obj, "weekly")
    return result


def collect_ide_usage_stats(
    *,
    quota_path: Path | None = None,
    conversations_dir: Path | None = None,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """Collect aggregated local agy-capsule IDE usage stats (zero raw prompts/transcripts).

    Returns None when neither quota-history.json nor conversations/*.db exists on disk (CI-safe).
    """
    q_path = quota_path if quota_path is not None else _default_agy_capsule_quota_path()
    c_dir = conversations_dir if conversations_dir is not None else _default_agy_conversations_dir()

    db_files: list[Path] = []
    if c_dir.is_dir():
        try:
            db_files = sorted(p for p in c_dir.iterdir() if p.is_file() and p.suffix == ".db")
        except OSError:
            db_files = []

    if not q_path.is_file() and not db_files:
        return None

    ref_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    synced_iso = ref_now.isoformat()
    local_today = ref_now.astimezone().date()
    week_cutoff = local_today - timedelta(days=6)
    month_cutoff = local_today - timedelta(days=29)

    quota = _parse_agy_quota_history(q_path)

    identified: dict[str, dict[str, Any]] = {}
    unidentified: list[dict[str, Any]] = []
    conversations_scanned = 0
    latest_db_mtime = -1.0
    latest_chat_tokens = 0
    latest_chat_reqs = 0

    for db_file in db_files:
        try:
            wal_file = Path(f"{db_file}-wal")
            mtime = db_file.stat().st_mtime
            if wal_file.is_file() and wal_file.stat().st_size > 0:
                mtime = max(mtime, wal_file.stat().st_mtime)
            rows = _read_conversation_usage_readonly(db_file)
            conversations_scanned += 1
        except (OSError, sqlite3.Error):
            continue

        file_seen: set[str] = set()
        file_tokens = 0
        file_reqs = 0
        for row in rows:
            rid = str(row.get("id") or "")
            if rid:
                if rid not in file_seen:
                    file_seen.add(rid)
                    file_tokens += int(row["total"])
                    file_reqs += 1
                known = identified.get(rid)
                if known is None:
                    identified[rid] = row
                else:
                    # Prefer fuller token record, then dated over undated, then earlier timestamp
                    cand_key = (
                        int(row["total"]),
                        1 if row["at"] is not None else 0,
                        -(int(row["at"]) if row["at"] is not None else 0),
                        1 if row["model"] and row["model"] != "unknown" else 0,
                    )
                    known_key = (
                        int(known["total"]),
                        1 if known["at"] is not None else 0,
                        -(int(known["at"]) if known["at"] is not None else 0),
                        1 if known["model"] and known["model"] != "unknown" else 0,
                    )
                    if cand_key > known_key:
                        identified[rid] = row
            else:
                file_tokens += int(row["total"])
                file_reqs += 1
                unidentified.append(row)

        if mtime >= latest_db_mtime:
            latest_db_mtime = mtime
            latest_chat_tokens = file_tokens
            latest_chat_reqs = file_reqs

    all_rows = list(identified.values()) + unidentified
    today_tokens = 0
    week_tokens = 0
    month_tokens = 0
    all_time_tokens = 0
    model_totals: dict[str, int] = {}

    for row in all_rows:
        tok = int(row["total"])
        all_time_tokens += tok
        m_name = str(row.get("model") or "unknown")
        model_totals[m_name] = model_totals.get(m_name, 0) + tok
        ts = row.get("at")
        if ts is not None:
            r_date = datetime.fromtimestamp(int(ts), tz=timezone.utc).astimezone().date()
            if r_date == local_today:
                today_tokens += tok
            if week_cutoff <= r_date <= local_today:
                week_tokens += tok
            if month_cutoff <= r_date <= local_today:
                month_tokens += tok

    ranked_models = sorted(model_totals.items(), key=lambda kv: (-kv[1], kv[0]))[:6]
    breakdown_parts: list[str] = []
    for m_name, m_tok in ranked_models:
        share_pct = (m_tok / all_time_tokens * 100.0) if all_time_tokens > 0 else 0.0
        breakdown_parts.append(f"{m_name} ({share_pct:.1f}%, {m_tok / 1_000_000.0:.2f}M)")
    model_breakdown_summary = " | ".join(breakdown_parts)

    usage_row: list[Any] = [
        synced_iso,
        today_tokens,
        week_tokens,
        month_tokens,
        all_time_tokens,
        len(all_rows),
        quota["gemini_5h_pct"] if quota["gemini_5h_pct"] is not None else "",
        quota["gemini_weekly_pct"] if quota["gemini_weekly_pct"] is not None else "",
        quota["claude_5h_pct"] if quota["claude_5h_pct"] is not None else "",
        quota["claude_weekly_pct"] if quota["claude_weekly_pct"] is not None else "",
        model_breakdown_summary,
        latest_chat_tokens,
        latest_chat_reqs,
        conversations_scanned,
    ]
    return {
        "headers": IDE_USAGE_STATS_HEADERS,
        "row": usage_row,
        "metrics": {
            "synced_at_utc": synced_iso,
            "today_tokens": today_tokens,
            "week_tokens": week_tokens,
            "month_tokens": month_tokens,
            "all_time_tokens": all_time_tokens,
            "total_requests": len(all_rows),
            "gemini_5h_pct": quota["gemini_5h_pct"],
            "gemini_weekly_pct": quota["gemini_weekly_pct"],
            "claude_5h_pct": quota["claude_5h_pct"],
            "claude_weekly_pct": quota["claude_weekly_pct"],
            "model_breakdown_summary": model_breakdown_summary,
            "latest_chat_tokens": latest_chat_tokens,
            "latest_chat_reqs": latest_chat_reqs,
            "conversations_scanned": conversations_scanned,
        },
    }


def sync_sheets_ide_usage(
    *,
    sheet_id: str,
    access_token: str,
    usage_row: list[Any],
    transport: httpx.BaseTransport | None = None,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Ensure IDE_Usage_Stats tab exists with headers and append one usage snapshot row."""
    headers = {"Authorization": f"Bearer {access_token}"}
    tab_name = "IDE_Usage_Stats"
    with httpx.Client(headers=headers, timeout=timeout, transport=transport) as client:
        meta_resp = client.get(
            f"{SHEETS_API_BASE}/{sheet_id}",
            params={"fields": "sheets.properties.title"},
        )
        meta_resp.raise_for_status()
        titles = {
            str(((s.get("properties") or {}).get("title") or ""))
            for s in (meta_resp.json().get("sheets") or [])
        }
        created_tab = False
        if tab_name not in titles:
            add_resp = client.post(
                f"{SHEETS_API_BASE}/{sheet_id}:batchUpdate",
                json={"requests": [{"addSheet": {"properties": {"title": tab_name}}}]},
            )
            add_resp.raise_for_status()
            created_tab = True

        enc_hdr = quote(f"{tab_name}!A1:N1", safe="!:")
        hdr_resp = client.get(f"{SHEETS_API_BASE}/{sheet_id}/values/{enc_hdr}")
        hdr_resp.raise_for_status()
        if not (hdr_resp.json().get("values") or []):
            _sheets_put(client, sheet_id, f"{tab_name}!A1:N1", [IDE_USAGE_STATS_HEADERS])

        app_resp = client.post(
            f"{SHEETS_API_BASE}/{sheet_id}/values/{enc_hdr}:append",
            params={
                "valueInputOption": "USER_ENTERED",
                "insertDataOption": "INSERT_ROWS",
            },
            json={"values": [usage_row]},
        )
        app_resp.raise_for_status()

    return {
        "status": "ok",
        "tab": tab_name,
        "created_tab": created_tab,
        "action": "appended_row",
    }


def _try_best_effort_ide_usage_sync(
    *,
    access_token: str,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Best-effort IDE usage sync triggered after local --set-outbox-status updates."""
    sheet_id = (os.getenv("KEN_BRIDGE_SHEET_ID") or "").strip()
    if not sheet_id:
        return {"status": "skipped", "reason": "KEN_BRIDGE_SHEET_ID not configured"}
    try:
        stats = collect_ide_usage_stats()
        if stats is None:
            return {"status": "skipped", "reason": "local agy-capsule storage not found"}
        res = sync_sheets_ide_usage(
            sheet_id=sheet_id,
            access_token=access_token,
            usage_row=stats["row"],
            transport=transport,
        )
        return {
            **res,
            "today_tokens": stats["metrics"]["today_tokens"],
            "all_time_tokens": stats["metrics"]["all_time_tokens"],
        }
    except Exception as exc:
        print(f"WARNING: Best-effort IDE usage sync failed: {exc}", file=sys.stderr)
        return {"status": "error", "error": str(exc)}


def main(argv: list[str] | None = None) -> int:
    _load_dotenv_if_present()
    parser = argparse.ArgumentParser(
        description="Kairo Option B Shared Bridge (Supabase -> Google Sheets / Google Docs)."
    )
    parser.add_argument(
        "--mode",
        choices=("telemetry", "doc-log", "ide-usage"),
        default=None,
        help="Bridge target mode: 'telemetry' (Google Sheets), 'doc-log' (Google Docs), or 'ide-usage' (IDE_Usage_Stats).",
    )
    parser.add_argument(
        "--pull-outbox",
        action="store_true",
        help="Read Section 7 (Ken -> Antigravity Outbox) from the Master Baseline Doc and print to stdout.",
    )
    parser.add_argument(
        "--set-outbox-status",
        action="store_true",
        help="Update a Task OB-XX Status field inside Section 7 of the Master Baseline Doc.",
    )
    parser.add_argument(
        "--task",
        default="",
        help="Outbox task ID (e.g. OB-01) for --set-outbox-status.",
    )
    parser.add_argument(
        "--status",
        default="",
        help="New outbox task status (e.g. IN_PROGRESS, DONE, BLOCKED) for --set-outbox-status.",
    )
    parser.add_argument(
        "--note",
        default="",
        help="Optional parenthetical note appended to --status (e.g. commit/tag/verification summary).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview payloads as JSON without calling Google Sheets/Docs APIs.",
    )
    parser.add_argument(
        "--skip-if-unconfigured",
        action="store_true",
        help="Exit 0 gracefully when Google bridge env vars are not configured.",
    )
    parser.add_argument("--milestone", default="", help="Milestone title for --mode doc-log.")
    parser.add_argument("--summary", default="", help="Milestone summary for --mode doc-log.")
    parser.add_argument(
        "--author",
        default="Antigravity (Local)",
        help="Author column value when appending to a 4-column Sync Log table.",
    )
    parser.add_argument(
        "--allow-empty",
        action="store_true",
        help="Allow syncing an all-empty Supabase snapshot (bootstrap/testing only).",
    )
    parser.add_argument(
        "--release-version",
        default=resolve_release_version(),
        help="Release version tag recorded in Overview_Daily.",
    )
    parser.add_argument(
        "--update-baseline-version",
        action="store_true",
        help="When used with --mode doc-log, update vX.Y.Z tags strictly inside Section 1 / header.",
    )
    args = parser.parse_args(argv)

    if args.pull_outbox:
        doc_id = (os.getenv("KEN_BRIDGE_DOC_ID") or "").strip()
        sa_info = load_service_account_info()
        if not doc_id or sa_info is None:
            if args.skip_if_unconfigured:
                print("Ken Bridge pull-outbox skipped: KEN_BRIDGE_DOC_ID or Service Account not configured.")
                return 0
            print("ERROR: KEN_BRIDGE_DOC_ID and Service Account credentials are required.", file=sys.stderr)
            return 1
        token = get_google_access_token(sa_info)
        outbox_text = pull_doc_outbox(doc_id=doc_id, access_token=token)
        print(outbox_text)
        return 0

    if args.set_outbox_status:
        if not args.task.strip() or not args.status.strip():
            print("ERROR: --task and --status are required for --set-outbox-status.", file=sys.stderr)
            return 2
        if args.dry_run:
            print(
                json.dumps(
                    {
                        "action": "set-outbox-status",
                        "dry_run": True,
                        "task_id": args.task.strip().upper(),
                        "new_status": args.status.strip(),
                        "note": args.note.strip(),
                    },
                    indent=2,
                )
            )
            return 0
        doc_id = (os.getenv("KEN_BRIDGE_DOC_ID") or "").strip()
        sa_info = load_service_account_info()
        if not doc_id or sa_info is None:
            if args.skip_if_unconfigured:
                print("Ken Bridge set-outbox-status skipped: KEN_BRIDGE_DOC_ID or Service Account not configured.")
                return 0
            print("ERROR: KEN_BRIDGE_DOC_ID and Service Account credentials are required.", file=sys.stderr)
            return 1
        token = get_google_access_token(sa_info)
        res = update_outbox_task_status(
            doc_id=doc_id,
            access_token=token,
            task_id=args.task,
            new_status=args.status,
            note=args.note,
        )
        res["ide_usage_sync"] = _try_best_effort_ide_usage_sync(access_token=token)
        print(json.dumps(res, indent=2))
        return 0

    if not args.mode:
        parser.error("one of --mode, --pull-outbox, or --set-outbox-status is required")

    if args.mode == "ide-usage":
        stats = collect_ide_usage_stats()
        if stats is None:
            print("Ken Bridge ide-usage skipped: local agy-capsule storage not found.")
            return 0
        if args.dry_run:
            print(json.dumps({"mode": "ide-usage", "dry_run": True, **stats}, indent=2))
            return 0
        sheet_id = (os.getenv("KEN_BRIDGE_SHEET_ID") or "").strip()
        sa_info = load_service_account_info()
        if not sheet_id or sa_info is None:
            if args.skip_if_unconfigured:
                print("Ken Bridge ide-usage skipped: KEN_BRIDGE_SHEET_ID or Service Account not configured.")
                return 0
            print("ERROR: KEN_BRIDGE_SHEET_ID and Service Account credentials are required.", file=sys.stderr)
            return 1
        token = get_google_access_token(sa_info)
        res = sync_sheets_ide_usage(
            sheet_id=sheet_id,
            access_token=token,
            usage_row=stats["row"],
        )
        res["metrics"] = stats["metrics"]
        print(json.dumps(res, indent=2))
        return 0

    if args.mode == "doc-log":
        if not args.milestone.strip() or not args.summary.strip():
            print("ERROR: --milestone and --summary are required for --mode doc-log.", file=sys.stderr)
            return 2
        entry = format_doc_log_entry(milestone=args.milestone, summary=args.summary)
        if args.dry_run:
            print(
                json.dumps(
                    {
                        "mode": "doc-log",
                        "dry_run": True,
                        "entry": entry.strip(),
                        "update_baseline_version": args.update_baseline_version,
                        "release_version": args.release_version,
                    },
                    indent=2,
                )
            )
            return 0
        doc_id = (os.getenv("KEN_BRIDGE_DOC_ID") or "").strip()
        sa_info = load_service_account_info()
        if not doc_id or sa_info is None:
            if args.skip_if_unconfigured:
                print("Ken Bridge doc-log skipped: KEN_BRIDGE_DOC_ID or Service Account not configured.")
                return 0
            print("ERROR: KEN_BRIDGE_DOC_ID and Service Account credentials are required.", file=sys.stderr)
            return 1
        token = get_google_access_token(sa_info)
        baseline_res: dict[str, Any] | None = None
        if args.update_baseline_version:
            baseline_res = update_doc_baseline_version(
                doc_id=doc_id,
                access_token=token,
                release_version=args.release_version,
            )
        res = append_doc_sync_log(
            doc_id=doc_id,
            access_token=token,
            milestone=args.milestone,
            summary=args.summary,
            author=args.author,
        )
        if baseline_res is not None:
            res["baseline_version_update"] = baseline_res
        print(json.dumps(res, indent=2))
        return 0

    # --mode telemetry
    sheet_id = (os.getenv("KEN_BRIDGE_SHEET_ID") or "").strip()
    sa_info = None if args.dry_run else load_service_account_info()
    if not args.dry_run and (not sheet_id or sa_info is None):
        if args.skip_if_unconfigured:
            print("Ken Bridge telemetry skipped: KEN_BRIDGE_SHEET_ID or Service Account not configured.")
            return 0
        print("ERROR: KEN_BRIDGE_SHEET_ID and Service Account credentials are required.", file=sys.stderr)
        return 1

    snapshot = fetch_supabase_snapshot()
    validate_telemetry_snapshot(snapshot, allow_empty=args.allow_empty or args.dry_run)
    payloads = build_telemetry_payloads(
        paper_events=snapshot["paper_events"],
        shadow_events=snapshot["shadow_events"],
        memory_rows=snapshot["memory_rows"],
        bot_runs=snapshot["bot_runs"],
        release_version=args.release_version,
    )
    if args.dry_run:
        print(json.dumps({"mode": "telemetry", "dry_run": True, "payloads": payloads}, indent=2))
        return 0

    assert sa_info is not None
    token = get_google_access_token(sa_info)
    res = sync_sheets_telemetry(
        sheet_id=sheet_id,
        access_token=token,
        payloads=payloads,
        allow_zero_overwrite=args.allow_empty,
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
