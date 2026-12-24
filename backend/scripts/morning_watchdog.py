#!/usr/bin/env python3
"""Kairo Read-Only Morning Ops Watchdog (US-Only v0.9.x).

Runs directly against Supabase PostgREST using Python stdlib only:
- Strictly read-only HTTP GET against Supabase PostgREST.
- Zero Railway backend calls, zero LLM calls, zero external packages, zero emojis.
- Evaluates 4 operational health checks:
  1. Scans (`kairo_bot_runs` in last 24h; skips weekends & observed NYSE holidays 2026-2028).
  2. US Conviction Desk (`kairo_us_desk_scans` + `kairo_us_desk_positions` 1-slot & exit-alert integrity).
  3. Shadow Ledger (US-only `kairo_shadow_ledger` tier caps & 168h profitable-aware zombie check).
  4. LLM Quotas & Risk State (`kairo_risk_state`, `kairo_agent_memory`, `kairo_bot_runs`, `kairo_bot_logs`).
- Writes concise Markdown summary to `GITHUB_STEP_SUMMARY` when set.
- Sends a concise LINE OA alert ONLY when status is ACTION REQUIRED (fail-open if credentials unset).
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
import json
import os
import sys
from typing import Any, Callable, Mapping
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

BKK_TZ = ZoneInfo("Asia/Bangkok")
ET_TZ = ZoneInfo("America/New_York")

LINE_PUSH_URL = "https://api.line.me/v2/bot/message/push"
DEFAULT_TIMEOUT_SEC = 15.0
PAGE_SIZE = 1000

CLOSE_EVENT_TYPES = frozenset(
    {"CLOSE_TP", "CLOSE_SL", "CLOSE_TIME_STOP", "CLOSE_MANUAL"}
)

SHADOW_CORE_TARGET_MAX = 6
SHADOW_LAB_MAX = 8
US_SHADOW_MAX_HOLD_HOURS = 168.0
ZOMBIE_MIN_ELAPSED_SESSIONS = 2

TIER1_MEMORY_DAILY_MAX = 10
TIER2_IC_DAILY_MAX = 55

# Observed NYSE full-day holidays (2026-2028)
NYSE_HOLIDAYS: frozenset[date] = frozenset(
    {
        # 2026
        date(2026, 1, 1),
        date(2026, 1, 19),
        date(2026, 2, 16),
        date(2026, 4, 3),
        date(2026, 5, 25),
        date(2026, 6, 19),
        date(2026, 7, 3),
        date(2026, 9, 7),
        date(2026, 11, 26),
        date(2026, 12, 25),
        # 2027
        date(2027, 1, 1),
        date(2027, 1, 18),
        date(2027, 2, 15),
        date(2027, 3, 26),
        date(2027, 5, 31),
        date(2027, 6, 18),
        date(2027, 7, 5),
        date(2027, 9, 6),
        date(2027, 11, 25),
        date(2027, 12, 24),
        # 2028
        date(2028, 1, 17),
        date(2028, 2, 21),
        date(2028, 4, 14),
        date(2028, 5, 29),
        date(2028, 6, 19),
        date(2028, 7, 4),
        date(2028, 9, 4),
        date(2028, 11, 23),
        date(2028, 12, 25),
    }
)


class SupabaseFetchError(RuntimeError):
    """Raised when a read-only Supabase PostgREST GET request fails."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


@dataclass
class CheckResult:
    name: str
    status: str  # "OK", "SKIPPED", "ACTION REQUIRED"
    summary: str
    pointers: list[str] = field(default_factory=list)


@dataclass
class WatchdogReport:
    verdict: str  # "ALL GREEN" or "ACTION REQUIRED"
    now_utc: datetime
    checks: list[CheckResult]
    root_cause_pointers: list[str]

    @property
    def bkk_timestamp(self) -> str:
        return self.now_utc.astimezone(BKK_TZ).strftime("%Y-%m-%d %H:%M:%S BKK")

    @property
    def utc_timestamp(self) -> str:
        return self.now_utc.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    def format_text(self) -> str:
        lines = [
            f"{self.verdict} ({self.bkk_timestamp} / {self.utc_timestamp})",
            "",
        ]
        for idx, chk in enumerate(self.checks, start=1):
            lines.append(f"- {idx}. {chk.name} [{chk.status}]: {chk.summary}")
        if self.verdict == "ACTION REQUIRED" and self.root_cause_pointers:
            lines.append("")
            lines.append("Root-Cause Pointers:")
            for ptr in self.root_cause_pointers:
                lines.append(f"- {ptr}")
        return "\n".join(lines)

    def format_markdown(self) -> str:
        lines = [
            f"## Kairo Morning Ops Watchdog: {self.verdict}",
            "",
            f"- Timestamp: `{self.bkk_timestamp}` / `{self.utc_timestamp}`",
            "",
            "| # | Check | Status | Summary |",
            "|---|---|---|---|",
        ]
        for idx, chk in enumerate(self.checks, start=1):
            safe_summary = chk.summary.replace("|", "/")
            lines.append(f"| {idx} | {chk.name} | `{chk.status}` | {safe_summary} |")
        if self.verdict == "ACTION REQUIRED" and self.root_cause_pointers:
            lines.append("")
            lines.append("### Root-Cause Pointers")
            for ptr in self.root_cause_pointers:
                lines.append(f"- {ptr}")
        lines.append("")
        return "\n".join(lines)

    def format_line_alert(self) -> str:
        lines = [
            f"[KAIRO WATCHDOG] ACTION REQUIRED",
            f"Time: {self.bkk_timestamp}",
        ]
        for idx, chk in enumerate(self.checks, start=1):
            if chk.status == "ACTION REQUIRED":
                lines.append(f"{idx}. {chk.name}: {chk.summary}")
        if self.root_cause_pointers:
            lines.append("Pointers:")
            for ptr in self.root_cause_pointers[:5]:
                lines.append(f"- {ptr}")
        return "\n".join(lines)[:4800]


def is_nyse_trading_day(day: date) -> bool:
    """Return True if `day` is a Mon-Fri non-holiday NYSE session."""
    return day.weekday() < 5 and day not in NYSE_HOLIDAYS


def count_nyse_trading_days_after(start_date: date, end_date: date) -> int:
    """Count NYSE trading days strictly after `start_date` up to `end_date` (inclusive)."""
    if end_date <= start_date:
        return 0
    count = 0
    cursor = start_date + timedelta(days=1)
    while cursor <= end_date:
        if is_nyse_trading_day(cursor):
            count += 1
        cursor += timedelta(days=1)
    return count


def expected_us_scan_session(now_utc: datetime) -> tuple[date, bool, str | None]:
    """Determine target US session date and whether a US Daily scan was expected.

    At 08:00 BKK (01:00 UTC), the target US session is `now_bkk.date() - 1 day`.
    Skips weekends (Sun/Mon morning BKK) and observed NYSE holidays (2026-2028).
    """
    now_bkk = now_utc.astimezone(BKK_TZ)
    target_us_date = now_bkk.date() - timedelta(days=1)
    if target_us_date.weekday() >= 5:
        return target_us_date, False, f"weekend ({target_us_date.strftime('%A')})"
    if target_us_date in NYSE_HOLIDAYS:
        return target_us_date, False, f"NYSE holiday ({target_us_date.isoformat()})"
    return target_us_date, True, None


def parse_iso_utc(raw: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp string into a UTC-aware datetime."""
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_iso_date(raw: Any) -> date | None:
    """Parse YYYY-MM-DD (or ISO timestamp prefix) into a `date`."""
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _safe_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num != num:  # NaN check
        return None
    return num


def _is_configured_secret(value: str | None) -> bool:
    cleaned = (value or "").strip()
    return bool(cleaned) and not cleaned.startswith("your-")


def resolve_supabase_credentials(
    env: Mapping[str, str] | None = None,
) -> tuple[str | None, str | None, str | None]:
    """Return `(base_url, api_key, missing_var_description)` without exposing secrets."""
    source = os.environ if env is None else env
    raw_url = (
        source.get("SUPABASE_URL") or source.get("NEXT_PUBLIC_SUPABASE_URL") or ""
    ).strip()
    base_url = raw_url.rstrip("/") if _is_configured_secret(raw_url) else ""

    raw_key = (
        source.get("SUPABASE_SERVICE_ROLE_KEY")
        or source.get("SUPABASE_ANON_KEY")
        or source.get("NEXT_PUBLIC_SUPABASE_ANON_KEY")
        or ""
    ).strip()
    api_key = raw_key if _is_configured_secret(raw_key) else ""

    missing: list[str] = []
    if not base_url:
        missing.append("SUPABASE_URL")
    if not api_key:
        missing.append("SUPABASE_SERVICE_ROLE_KEY/SUPABASE_ANON_KEY")
    if missing:
        return None, None, ", ".join(missing)
    return base_url, api_key, None


class SupabaseReadOnlyClient:
    """Strictly read-only (HTTP GET only) stdlib PostgREST client."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout: float = DEFAULT_TIMEOUT_SEC,
        urlopen_fn: Callable[..., Any] | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout = timeout
        self._urlopen = urlopen_fn or urllib.request.urlopen

    def get(
        self, table: str, params: dict[str, str] | None = None
    ) -> list[dict[str, Any]]:
        query = urllib.parse.urlencode(params or {}, safe="(),.*:")
        url = f"{self._base_url}/rest/v1/{table}"
        if query:
            url = f"{url}?{query}"
        headers = {
            "apikey": self._api_key,
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
        }
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with self._urlopen(req, timeout=self._timeout) as resp:
                status = getattr(resp, "status", 200)
                body = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace").strip()[:300]
            except Exception:
                detail = ""
            msg = f"HTTP {exc.code} on {table}" + (f": {detail}" if detail else "")
            raise SupabaseFetchError(exc.code, msg) from exc
        except urllib.error.URLError as exc:
            raise SupabaseFetchError(
                0, f"Network error on {table}: {exc.reason}"
            ) from exc
        except Exception as exc:
            raise SupabaseFetchError(
                0, f"Unexpected error on {table}: {type(exc).__name__}: {exc}"
            ) from exc

        if status < 200 or status >= 300:
            raise SupabaseFetchError(status, f"HTTP {status} on {table}")

        try:
            parsed = json.loads(body)
        except json.JSONDecodeError as exc:
            raise SupabaseFetchError(
                status, f"Invalid JSON response on {table}: {exc}"
            ) from exc

        if not isinstance(parsed, list):
            raise SupabaseFetchError(
                status, f"Expected JSON array on {table}, got {type(parsed).__name__}"
            )
        return parsed

    def get_paginated(
        self,
        table: str,
        params: dict[str, str] | None = None,
        *,
        page_size: int = PAGE_SIZE,
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            page_params = dict(params or {})
            page_params["limit"] = str(page_size)
            page_params["offset"] = str(offset)
            batch = self.get(table, page_params)
            rows.extend(batch)
            if len(batch) < page_size:
                break
            offset += page_size
        return rows


def reconstruct_open_shadow_trades(
    ledger_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Reconstruct currently OPEN US shadow trades from chronological ledger events."""
    open_by_id: dict[str, dict[str, Any]] = {}
    closed_ids: set[str] = set()

    for row in ledger_rows:
        trade_id = str(row.get("trade_id") or "").strip()
        if not trade_id:
            continue
        event_type = str(row.get("event_type") or "").upper().strip()
        if event_type == "OPEN":
            if trade_id not in closed_ids:
                open_by_id[trade_id] = row
        elif event_type in CLOSE_EVENT_TYPES:
            closed_ids.add(trade_id)
            open_by_id.pop(trade_id, None)

    return list(open_by_id.values())


def extract_latest_prices(
    *,
    trade_picks: list[dict[str, Any]],
    bot_logs: list[dict[str, Any]],
) -> dict[str, tuple[float, datetime | None]]:
    """Extract latest known per-symbol prices from read-only Supabase rows."""
    best: dict[str, tuple[float, datetime | None]] = {}

    def _consider(symbol: str, price: float | None, ts: datetime | None) -> None:
        if not symbol or price is None or price <= 0:
            return
        sym = symbol.upper().strip()
        prev = best.get(sym)
        if prev is None:
            best[sym] = (price, ts)
            return
        prev_ts = prev[1]
        if ts is not None and (prev_ts is None or ts > prev_ts):
            best[sym] = (price, ts)

    for pick in trade_picks:
        sym = str(pick.get("symbol") or "").upper().strip()
        if not sym:
            continue
        watched_price = _safe_float(pick.get("last_watched_price"))
        watched_ts = parse_iso_utc(pick.get("last_watched_at")) or parse_iso_utc(
            pick.get("created_at")
        )
        if watched_price is not None:
            _consider(sym, watched_price, watched_ts)
        check_price = _safe_float(pick.get("live_price_at_check"))
        check_ts = parse_iso_utc(pick.get("created_at"))
        if check_price is not None:
            _consider(sym, check_price, check_ts)

    for log in bot_logs:
        meta = log.get("meta")
        if not isinstance(meta, dict):
            continue
        sym = str(meta.get("symbol") or "").upper().strip()
        if not sym:
            continue
        ts = parse_iso_utc(log.get("created_at"))
        for key in (
            "current_price",
            "live_price",
            "last_price",
            "close_price",
            "close",
            "price",
        ):
            val = _safe_float(meta.get(key))
            if val is not None:
                _consider(sym, val, ts)
                break

    return best


def evaluate_scans_check(
    bot_runs: list[dict[str, Any]],
    now_utc: datetime,
) -> CheckResult:
    """Check 1: US Daily scan presence, completion, fetch_errors == 0, and funnel."""
    target_us_date, scan_expected, skip_reason = expected_us_scan_session(now_utc)
    cutoff_24h = now_utc - timedelta(hours=24)

    us_runs: list[dict[str, Any]] = []
    for run in bot_runs:
        if str(run.get("market") or "").upper().strip() != "US":
            continue
        started = parse_iso_utc(run.get("started_at"))
        if started is not None and started < cutoff_24h:
            continue
        us_runs.append(run)

    us_runs.sort(
        key=lambda r: parse_iso_utc(r.get("started_at"))
        or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )

    if not scan_expected:
        return CheckResult(
            name="Scans (US Daily)",
            status="SKIPPED",
            summary=(
                f"No US scan expected for target session {target_us_date.isoformat()} "
                f"({skip_reason}); US runs in last 24h: {len(us_runs)}."
            ),
        )

    if not us_runs:
        pointer = (
            f"Check 1 (Scans): 0 US runs in kairo_bot_runs over last 24h "
            f"(expected for US session {target_us_date.isoformat()})."
        )
        return CheckResult(
            name="Scans (US Daily)",
            status="ACTION REQUIRED",
            summary=(
                f"0 US runs in last 24h (expected for target session "
                f"{target_us_date.isoformat()})."
            ),
            pointers=[pointer],
        )

    latest = us_runs[0]
    run_id = str(latest.get("id") or "unknown")
    status = str(latest.get("status") or "unknown")
    started_at = str(latest.get("started_at") or "unknown")
    summary = latest.get("summary") if isinstance(latest.get("summary"), dict) else {}
    fetch_errors = summary.get("fetch_errors")
    has_funnel = "funnel" in summary and summary.get("funnel") is not None

    issues: list[str] = []
    if status != "completed":
        issues.append(f"status={status!r} (expected 'completed')")
    if fetch_errors != 0:
        issues.append(f"fetch_errors={fetch_errors!r} (expected 0)")
    if not has_funnel:
        issues.append("summary.funnel missing or null")

    if issues:
        detail = "; ".join(issues)
        return CheckResult(
            name="Scans (US Daily)",
            status="ACTION REQUIRED",
            summary=(
                f"Latest US run {run_id} ({started_at}) failed health assertions: "
                f"{detail}."
            ),
            pointers=[f"Check 1 (Scans): run_id={run_id} started_at={started_at} -> {detail}"],
        )

    return CheckResult(
        name="Scans (US Daily)",
        status="OK",
        summary=(
            f"Latest US run {run_id} ({started_at}) status=completed, "
            f"fetch_errors=0, funnel=present (24h US runs: {len(us_runs)})."
        ),
    )


def evaluate_us_desk_check(
    desk_scans: list[dict[str, Any]],
    desk_positions: list[dict[str, Any]],
    now_utc: datetime,
) -> CheckResult:
    """Check 2: US Conviction Desk latest scan, SPY gate gaps, 1-slot & exit-alert integrity."""
    now_et_date = now_utc.astimezone(ET_TZ).date()
    pointers: list[str] = []

    if desk_scans:
        scan = desk_scans[0]
        scan_date = str(scan.get("scan_date") or "N/A")
        desk_status = str(scan.get("desk_status") or "UNKNOWN")
        cash_reason = str(scan.get("cash_gate_reason") or "none")
        spy_close = _safe_float(scan.get("spy_close"))
        spy_ema20 = _safe_float(scan.get("spy_ema20"))
        spy_ema30 = _safe_float(scan.get("spy_ema30"))
        spy_ema90 = _safe_float(scan.get("spy_ema90"))

        if spy_close is not None and spy_ema20 is not None and spy_ema20 > 0:
            diff20 = spy_close - spy_ema20
            pct20 = (diff20 / spy_ema20) * 100.0
            gap_ema20 = f"{diff20:+.2f} ({pct20:+.2f}%)"
        else:
            gap_ema20 = "N/A"

        if spy_ema30 is not None and spy_ema90 is not None and spy_ema90 > 0:
            diff30_90 = spy_ema30 - spy_ema90
            pct30_90 = (diff30_90 / spy_ema90) * 100.0
            gap_ema30_90 = f"{diff30_90:+.2f} ({pct30_90:+.2f}%)"
        else:
            gap_ema30_90 = "N/A"

        scan_text = (
            f"scan_date={scan_date}, status={desk_status} ({cash_reason}), "
            f"SPY Close vs EMA20={gap_ema20}, EMA30 vs EMA90={gap_ema30_90}"
        )
    else:
        scan_text = "no rows in kairo_us_desk_scans"

    active_count = len(desk_positions)
    if active_count > 1:
        syms = [str(p.get("symbol") or "?") for p in desk_positions]
        pointers.append(
            f"Check 2 (US Desk): strict 1-slot invariant violated "
            f"({active_count} active positions: {', '.join(syms)})."
        )

    pos_parts: list[str] = []
    for pos in desk_positions:
        pos_id = str(pos.get("id") or "unknown")
        symbol = str(pos.get("symbol") or "UNKNOWN")
        status = str(pos.get("status") or "UNKNOWN")
        entry_date = parse_iso_date(pos.get("entry_date"))
        time_stop_td = int(pos.get("time_stop_trading_days") or 25)
        if entry_date is not None:
            held_td = count_nyse_trading_days_after(entry_date, now_et_date)
            held_str = f"{held_td}/{time_stop_td}td"
        else:
            held_str = f"N/A/{time_stop_td}td"
        pos_parts.append(f"{symbol} {status} ({held_str})")

        exit_signal_at = pos.get("exit_signal_at")
        exit_alert_sent_at = pos.get("exit_alert_sent_at")
        exit_alert_status = str(pos.get("exit_alert_status") or "").strip().lower()
        exit_alert_error = str(pos.get("exit_alert_error") or "").strip()

        if status == "EXIT_SIGNALED" or exit_signal_at is not None:
            alert_problems: list[str] = []
            if not exit_alert_sent_at:
                alert_problems.append("exit_alert_sent_at is null")
            if exit_alert_status not in ("sent", "dry_run"):
                alert_problems.append(
                    f"exit_alert_status={exit_alert_status or 'null'}"
                )
            if exit_alert_error:
                alert_problems.append(f"exit_alert_error={exit_alert_error}")
            if alert_problems:
                pointers.append(
                    f"Check 2 (US Desk): stuck/unsent exit alert for {symbol} "
                    f"(id={pos_id}, status={status}, exit_signal_at={exit_signal_at}): "
                    f"{', '.join(alert_problems)}."
                )

    pos_text = (
        f"active=0/1 (flat)"
        if active_count == 0
        else f"active={active_count}/1 ({'; '.join(pos_parts)})"
    )

    if pointers:
        return CheckResult(
            name="US Conviction Desk",
            status="ACTION REQUIRED",
            summary=f"{scan_text}; {pos_text}.",
            pointers=pointers,
        )

    return CheckResult(
        name="US Conviction Desk",
        status="OK",
        summary=f"{scan_text}; {pos_text}.",
    )


def evaluate_shadow_ledger_check(
    ledger_rows: list[dict[str, Any]],
    latest_prices: dict[str, tuple[float, datetime | None]],
    now_utc: datetime,
) -> CheckResult:
    """Check 3: US Shadow Ledger open tier caps & profitable-aware 168h zombie check."""
    open_trades = reconstruct_open_shadow_trades(ledger_rows)
    core_open = [
        t for t in open_trades if str(t.get("tier") or "").upper() == "SHADOW_CORE"
    ]
    lab_open = [
        t for t in open_trades if str(t.get("tier") or "").upper() == "SHADOW_LAB"
    ]

    core_count = len(core_open)
    lab_count = len(lab_open)

    pointers: list[str] = []
    if lab_count > SHADOW_LAB_MAX:
        pointers.append(
            f"Check 3 (Shadow Ledger): SHADOW_LAB open count {lab_count} exceeds max {SHADOW_LAB_MAX}."
        )

    now_et_date = now_utc.astimezone(ET_TZ).date()
    confirmed_zombies: list[str] = []
    watch_items: list[str] = []
    profitable_over_168h: list[str] = []

    for trade in open_trades:
        opened_at = parse_iso_utc(trade.get("created_at"))
        if opened_at is None:
            continue
        age_hours = (now_utc - opened_at).total_seconds() / 3600.0
        if age_hours <= US_SHADOW_MAX_HOLD_HOURS:
            continue

        time_stop_et_date = (
            opened_at + timedelta(hours=US_SHADOW_MAX_HOLD_HOURS)
        ).astimezone(ET_TZ).date()
        elapsed_sessions = count_nyse_trading_days_after(time_stop_et_date, now_et_date)
        if elapsed_sessions < ZOMBIE_MIN_ELAPSED_SESSIONS:
            continue

        symbol = str(trade.get("symbol") or "UNKNOWN").upper().strip()
        trade_id = str(trade.get("trade_id") or "unknown")
        side = str(trade.get("side") or "LONG").upper().strip()
        entry_price = _safe_float(trade.get("price"))
        be_armed = bool(trade.get("breakeven_armed", False))

        price_entry = latest_prices.get(symbol)
        latest_price: float | None = None
        if price_entry is not None:
            candidate_price, price_ts = price_entry
            if price_ts is None or price_ts >= opened_at:
                latest_price = candidate_price

        if latest_price is not None and entry_price is not None:
            in_profit = (
                latest_price > entry_price
                if side == "LONG"
                else latest_price < entry_price
            )
            if in_profit:
                profitable_over_168h.append(
                    f"{symbol} (in profit: entry={entry_price:.2f}, latest={latest_price:.2f}, age={age_hours:.1f}h)"
                )
            else:
                desc = (
                    f"{symbol} (trade_id={trade_id}, side={side}, entry={entry_price:.2f}, "
                    f"latest={latest_price:.2f}, age={age_hours:.1f}h, "
                    f"sessions_past_168h={elapsed_sessions})"
                )
                confirmed_zombies.append(desc)
                pointers.append(
                    f"Check 3 (Shadow Ledger): Zombie trade not in profit past TIME_STOP -> {desc}"
                )
        else:
            entry_str = f"{entry_price:.2f}" if entry_price is not None else "N/A"
            watch_items.append(
                f"{symbol} (entry={entry_str}, age={age_hours:.1f}h, "
                f"sessions_past_168h={elapsed_sessions}, breakeven_armed={be_armed})"
            )

    core_note = (
        f"{core_count} (legacy >{SHADOW_CORE_TARGET_MAX}, target <={SHADOW_CORE_TARGET_MAX})"
        if core_count > SHADOW_CORE_TARGET_MAX
        else f"{core_count} (target <={SHADOW_CORE_TARGET_MAX})"
    )
    parts = [
        f"SHADOW_CORE={core_note}",
        f"SHADOW_LAB={lab_count}/{SHADOW_LAB_MAX}",
        f"zombies={len(confirmed_zombies)}",
    ]
    if profitable_over_168h:
        parts.append(f"profitable_over_168h={len(profitable_over_168h)}")
    if watch_items:
        parts.append(f"price_unavailable_watch={len(watch_items)} [{'; '.join(watch_items)}]")

    if pointers:
        return CheckResult(
            name="Shadow Ledger (US)",
            status="ACTION REQUIRED",
            summary=", ".join(parts) + ".",
            pointers=pointers,
        )

    return CheckResult(
        name="Shadow Ledger (US)",
        status="OK",
        summary=", ".join(parts) + ".",
    )


def _has_nonempty_model(value: Any) -> bool:
    text = str(value or "").strip().lower()
    return bool(text) and text not in ("none", "null", "n/a", "deterministic")


def evaluate_quotas_and_risk_check(
    *,
    risk_state_rows: list[dict[str, Any]],
    agent_memory_rows: list[dict[str, Any]],
    bot_runs: list[dict[str, Any]],
    bot_logs: list[dict[str, Any]],
    now_utc: datetime,
) -> CheckResult:
    """Check 4: Kill switch state + daily Tier-1, Tier-2, SHADOW_LAB & US_DESK LLM guardrails."""
    pointers: list[str] = []

    # 4a. Risk state row id=1
    if not risk_state_rows:
        kill_switch_str = "MISSING (row id=1 not found)"
        pointers.append("Check 4 (Risk State): kairo_risk_state row id=1 is missing.")
    else:
        rs = risk_state_rows[0]
        ks_active = bool(rs.get("kill_switch_active"))
        if ks_active:
            ks_reason = str(rs.get("kill_switch_reason") or "unspecified")
            ks_trig = str(rs.get("triggered_at") or "unknown")
            kill_switch_str = f"ACTIVE ({ks_reason})"
            pointers.append(
                f"Check 4 (Risk State): kill_switch_active=true "
                f"(reason={ks_reason}, triggered_at={ks_trig})."
            )
        else:
            kill_switch_str = "inactive"

    today_utc_start = now_utc.astimezone(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    cutoff_24h = now_utc - timedelta(hours=24)

    # 4b. Agent memory checks (current UTC day & last 24h)
    tier1_today = 0
    tier1_24h = 0
    lab_llm_violations: list[str] = []
    desk_llm_mem_violations: list[str] = []

    for row in agent_memory_rows:
        created_at = parse_iso_utc(row.get("created_at"))
        if created_at is None or created_at < cutoff_24h:
            continue
        is_today = created_at >= today_utc_start
        rule_source = str(row.get("rule_source") or "").upper().strip()
        model_used = row.get("model_used")
        has_llm = rule_source == "LLM_TIER1" or _has_nonempty_model(model_used)
        tier = str(row.get("ledger_tier") or "").upper().strip()
        sleeve = str(row.get("sleeve_code") or "").upper().strip()

        if rule_source == "LLM_TIER1":
            tier1_24h += 1
            if is_today:
                tier1_today += 1

        if tier == "SHADOW_LAB" and has_llm:
            lab_llm_violations.append(
                f"memory_id={row.get('id')} symbol={row.get('symbol')} "
                f"rule_source={rule_source} model_used={model_used}"
            )
        if sleeve.startswith("US_DESK") and has_llm:
            desk_llm_mem_violations.append(
                f"memory_id={row.get('id')} sleeve={sleeve} "
                f"rule_source={rule_source} model_used={model_used}"
            )

    if tier1_today > TIER1_MEMORY_DAILY_MAX:
        pointers.append(
            f"Check 4 (LLM Quota): Tier-1 memory LLM calls today={tier1_today} "
            f"(exceeds {TIER1_MEMORY_DAILY_MAX}/day)."
        )
    if lab_llm_violations:
        pointers.append(
            f"Check 4 (Zero-LLM SHADOW_LAB): {len(lab_llm_violations)} violation(s): "
            f"{'; '.join(lab_llm_violations[:3])}."
        )
    if desk_llm_mem_violations:
        pointers.append(
            f"Check 4 (Zero-LLM US_DESK memory): {len(desk_llm_mem_violations)} violation(s): "
            f"{'; '.join(desk_llm_mem_violations[:3])}."
        )

    # 4c. Tier-2 Investment Committee calls & US_DESK LLM leak in kairo_bot_runs
    tier2_today = 0
    tier2_24h = 0
    desk_run_violations: list[str] = []

    for run in bot_runs:
        started_at = parse_iso_utc(run.get("started_at"))
        if started_at is None or started_at < cutoff_24h:
            continue
        is_today = started_at >= today_utc_start
        summary = run.get("summary") if isinstance(run.get("summary"), dict) else {}
        ic = summary.get("investment_committee")
        evaluated = 0
        if isinstance(ic, dict):
            try:
                evaluated = int(ic.get("evaluated") or 0)
            except (TypeError, ValueError):
                evaluated = 0
        tier2_24h += evaluated
        if is_today:
            tier2_today += evaluated

        us_desk_summary = summary.get("us_desk")
        if isinstance(us_desk_summary, dict):
            desk_llm_calls = 0
            try:
                desk_llm_calls = int(us_desk_summary.get("llm_calls") or 0)
            except (TypeError, ValueError):
                desk_llm_calls = 0
            if (
                desk_llm_calls > 0
                or _has_nonempty_model(us_desk_summary.get("model_used"))
                or bool(us_desk_summary.get("investment_committee"))
            ):
                desk_run_violations.append(f"run_id={run.get('id')}")

    if tier2_today > TIER2_IC_DAILY_MAX:
        pointers.append(
            f"Check 4 (LLM Quota): Tier-2 IC calls today={tier2_today} "
            f"(exceeds {TIER2_IC_DAILY_MAX}/day)."
        )
    if desk_run_violations:
        pointers.append(
            f"Check 4 (Zero-LLM US_DESK runs): LLM usage recorded in summary for "
            f"{', '.join(desk_run_violations[:3])}."
        )

    # 4d. US_DESK LLM leak in kairo_bot_logs
    desk_log_violations: list[str] = []
    for log in bot_logs:
        created_at = parse_iso_utc(log.get("created_at"))
        if created_at is None or created_at < cutoff_24h:
            continue
        stage = str(log.get("stage") or "").lower().strip()
        meta = log.get("meta") if isinstance(log.get("meta"), dict) else {}
        sleeve = str(meta.get("sleeve_code") or "").upper().strip()
        is_desk_log = "us_desk" in stage or sleeve.startswith("US_DESK")
        if not is_desk_log:
            continue
        log_llm_calls = 0
        try:
            log_llm_calls = int(meta.get("llm_calls") or 0)
        except (TypeError, ValueError):
            log_llm_calls = 0
        rule_source = str(meta.get("rule_source") or "").upper().strip()
        if (
            log_llm_calls > 0
            or _has_nonempty_model(meta.get("model_used"))
            or rule_source == "LLM_TIER1"
            or stage in ("catalyst", "investment_committee")
        ):
            desk_log_violations.append(f"log_id={log.get('id')} stage={stage}")

    if desk_log_violations:
        pointers.append(
            f"Check 4 (Zero-LLM US_DESK logs): {len(desk_log_violations)} violation(s): "
            f"{'; '.join(desk_log_violations[:3])}."
        )

    desk_total_violations = (
        len(desk_llm_mem_violations) + len(desk_run_violations) + len(desk_log_violations)
    )
    t1_text = (
        f"{tier1_today}/{TIER1_MEMORY_DAILY_MAX} (24h: {tier1_24h})"
        if tier1_24h != tier1_today
        else f"{tier1_today}/{TIER1_MEMORY_DAILY_MAX}"
    )
    t2_text = (
        f"{tier2_today}/{TIER2_IC_DAILY_MAX} (24h: {tier2_24h})"
        if tier2_24h != tier2_today
        else f"{tier2_today}/{TIER2_IC_DAILY_MAX}"
    )
    summary_text = (
        f"kill_switch={kill_switch_str}, Tier-1={t1_text}, Tier-2_IC={t2_text}, "
        f"SHADOW_LAB_LLM={len(lab_llm_violations)}, US_DESK_LLM={desk_total_violations}."
    )

    if pointers:
        return CheckResult(
            name="LLM Quotas & Risk State",
            status="ACTION REQUIRED",
            summary=summary_text,
            pointers=pointers,
        )

    return CheckResult(
        name="LLM Quotas & Risk State",
        status="OK",
        summary=summary_text,
    )


def build_failure_report(now_utc: datetime, reason: str) -> WatchdogReport:
    """Build a fail-fast ACTION REQUIRED report when env or Supabase access fails."""
    checks = [
        CheckResult(name="Scans (US Daily)", status="ACTION REQUIRED", summary=f"BLOCKED ({reason})"),
        CheckResult(name="US Conviction Desk", status="ACTION REQUIRED", summary=f"BLOCKED ({reason})"),
        CheckResult(name="Shadow Ledger (US)", status="ACTION REQUIRED", summary=f"BLOCKED ({reason})"),
        CheckResult(name="LLM Quotas & Risk State", status="ACTION REQUIRED", summary=f"BLOCKED ({reason})"),
    ]
    return WatchdogReport(
        verdict="ACTION REQUIRED",
        now_utc=now_utc,
        checks=checks,
        root_cause_pointers=[reason],
    )


def run_watchdog(
    client: SupabaseReadOnlyClient,
    now_utc: datetime | None = None,
) -> WatchdogReport:
    """Fetch read-only telemetry from Supabase PostgREST and evaluate all 4 checks."""
    ref_now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    cutoff_24h_iso = (ref_now - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")

    try:
        # 1. Bot runs (last 24h; covers current UTC day too)
        bot_runs = client.get_paginated(
            "kairo_bot_runs",
            {
                "started_at": f"gte.{cutoff_24h_iso}",
                "order": "started_at.desc",
                "select": "id,market,status,summary,started_at,finished_at",
            },
        )

        # 2. US Conviction Desk latest scan & active positions
        desk_scans = client.get(
            "kairo_us_desk_scans",
            {
                "order": "created_at.desc",
                "limit": "1",
                "select": (
                    "id,scan_date,desk_status,cash_gate_reason,spy_close,spy_ema20,"
                    "spy_ema30,spy_ema90,spy_roc20,macro_regime_score,candidates_count,created_at"
                ),
            },
        )
        desk_positions = client.get(
            "kairo_us_desk_positions",
            {
                "status": "in.(OPEN,EXIT_SIGNALED)",
                "order": "opened_at.desc",
                "select": (
                    "id,symbol,status,entry_date,time_stop_date,time_stop_trading_days,"
                    "actual_entry_price,stop_loss,target_price,exit_signal_reason,"
                    "exit_signal_at,exit_alert_sent_at,exit_alert_status,exit_alert_error,opened_at"
                ),
            },
        )

        # 3. Shadow Ledger (US-only, paginated)
        shadow_ledger_rows = client.get_paginated(
            "kairo_shadow_ledger",
            {
                "asset_class": "eq.US",
                "order": "created_at.asc",
                "select": (
                    "trade_id,tier,sleeve_code,symbol,asset_class,event_type,side,"
                    "price,stop_loss,target_price,breakeven_armed,created_at"
                ),
            },
        )

        # 4. Risk state, agent memory, and recent bot logs
        risk_state_rows = client.get(
            "kairo_risk_state",
            {
                "id": "eq.1",
                "select": "id,kill_switch_active,kill_switch_reason,triggered_at,updated_at",
            },
        )
        agent_memory_rows = client.get_paginated(
            "kairo_agent_memory",
            {
                "created_at": f"gte.{cutoff_24h_iso}",
                "select": "id,created_at,ledger_tier,sleeve_code,symbol,rule_source,model_used",
            },
        )
        bot_logs = client.get_paginated(
            "kairo_bot_logs",
            {
                "created_at": f"gte.{cutoff_24h_iso}",
                "order": "created_at.desc",
                "select": "id,run_id,level,stage,message,meta,created_at",
            },
        )

        # Fetch trade picks only for open US shadow trades past 168h + >=2 NYSE sessions
        open_trades = reconstruct_open_shadow_trades(shadow_ledger_rows)
        now_et_date = ref_now.astimezone(ET_TZ).date()
        zombie_candidate_symbols: set[str] = set()
        for trade in open_trades:
            opened_at = parse_iso_utc(trade.get("created_at"))
            if opened_at is None:
                continue
            if (ref_now - opened_at).total_seconds() / 3600.0 <= US_SHADOW_MAX_HOLD_HOURS:
                continue
            ts_et_date = (
                opened_at + timedelta(hours=US_SHADOW_MAX_HOLD_HOURS)
            ).astimezone(ET_TZ).date()
            if count_nyse_trading_days_after(ts_et_date, now_et_date) >= ZOMBIE_MIN_ELAPSED_SESSIONS:
                sym = str(trade.get("symbol") or "").upper().strip()
                if sym:
                    zombie_candidate_symbols.add(sym)

        trade_picks: list[dict[str, Any]] = []
        if zombie_candidate_symbols:
            in_filter = ",".join(sorted(zombie_candidate_symbols))
            trade_picks = client.get(
                "kairo_trade_picks",
                {
                    "symbol": f"in.({in_filter})",
                    "order": "created_at.desc",
                    "limit": "100",
                    "select": "symbol,last_watched_price,live_price_at_check,last_watched_at,created_at",
                },
            )
    except SupabaseFetchError as exc:
        return build_failure_report(ref_now, f"Supabase GET failed: {exc.message}")

    latest_prices = extract_latest_prices(trade_picks=trade_picks, bot_logs=bot_logs)

    checks = [
        evaluate_scans_check(bot_runs, ref_now),
        evaluate_us_desk_check(desk_scans, desk_positions, ref_now),
        evaluate_shadow_ledger_check(shadow_ledger_rows, latest_prices, ref_now),
        evaluate_quotas_and_risk_check(
            risk_state_rows=risk_state_rows,
            agent_memory_rows=agent_memory_rows,
            bot_runs=bot_runs,
            bot_logs=bot_logs,
            now_utc=ref_now,
        ),
    ]

    all_pointers: list[str] = []
    for chk in checks:
        all_pointers.extend(chk.pointers)

    verdict = (
        "ACTION REQUIRED"
        if any(chk.status == "ACTION REQUIRED" for chk in checks)
        else "ALL GREEN"
    )
    return WatchdogReport(
        verdict=verdict,
        now_utc=ref_now,
        checks=checks,
        root_cause_pointers=all_pointers,
    )


def send_line_alert(
    text: str,
    *,
    env: Mapping[str, str] | None = None,
    timeout: float = 10.0,
    urlopen_fn: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Send a concise LINE OA push text alert. Fail-open if credentials unset or push errors."""
    source = os.environ if env is None else env
    token = (source.get("LINE_CHANNEL_ACCESS_TOKEN") or "").strip()
    target_user_id = (source.get("LINE_TARGET_USER_ID") or "").strip()

    if not _is_configured_secret(token) or not _is_configured_secret(target_user_id):
        return {"status": "skipped_unconfigured"}

    payload = json.dumps(
        {
            "to": target_user_id,
            "messages": [{"type": "text", "text": text[:5000]}],
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        LINE_PUSH_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    opener = urlopen_fn or urllib.request.urlopen
    try:
        with opener(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
        return {"status": "sent", "http_status": status}
    except urllib.error.HTTPError as exc:
        return {"status": "failed", "http_status": exc.code}
    except Exception as exc:
        return {"status": "failed", "error": type(exc).__name__}


def write_step_summary(
    report: WatchdogReport,
    *,
    env: Mapping[str, str] | None = None,
) -> bool:
    """Append concise Markdown report to GITHUB_STEP_SUMMARY when configured."""
    source = os.environ if env is None else env
    summary_path = (source.get("GITHUB_STEP_SUMMARY") or "").strip()
    if not summary_path:
        return False
    try:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(report.format_markdown())
        return True
    except OSError as exc:
        print(
            f"[watchdog] Warning: failed to write GITHUB_STEP_SUMMARY: {exc}",
            file=sys.stderr,
        )
        return False


def main(
    argv: list[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    now_utc: datetime | None = None,
    urlopen_fn: Callable[..., Any] | None = None,
) -> int:
    parser = argparse.ArgumentParser(
        description="Kairo read-only Morning Ops Watchdog (Supabase PostgREST)."
    )
    parser.add_argument(
        "--no-line-alert",
        action="store_true",
        help="Disable LINE OA alert dispatch even when ACTION REQUIRED.",
    )
    args = parser.parse_args(argv)

    source_env = os.environ if env is None else env
    ref_now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)

    base_url, api_key, missing = resolve_supabase_credentials(source_env)
    if missing or not base_url or not api_key:
        report = build_failure_report(
            ref_now, f"Missing required environment variable(s): {missing}"
        )
    else:
        client = SupabaseReadOnlyClient(
            base_url,
            api_key,
            urlopen_fn=urlopen_fn,
        )
        report = run_watchdog(client, now_utc=ref_now)

    print(report.format_text())
    write_step_summary(report, env=source_env)

    if report.verdict == "ACTION REQUIRED" and not args.no_line_alert:
        delivery = send_line_alert(
            report.format_line_alert(),
            env=source_env,
            urlopen_fn=urlopen_fn,
        )
        print(f"[watchdog] LINE alert status: {delivery.get('status')}")

    return 0 if report.verdict == "ALL GREEN" else 1


if __name__ == "__main__":
    raise SystemExit(main())
