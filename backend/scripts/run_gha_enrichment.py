from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from enrichment.data_fallback import (
    fetch_equity_ohlcv_with_fallback,
    fetch_macro_context_with_fallback,
)
from enrichment.edgar_scanner import scan_edgar_catalysts
from enrichment.time_machine_mc import run_time_machine_monte_carlo

DEFAULT_DRY_RUN_SYMBOLS: tuple[str, ...] = ("SPY", "NVDA", "MSFT", "AAPL", "QQQ")


def _load_dotenv_if_present() -> None:
    candidates = [SCRIPT_DIR.parents[1] / ".env", SCRIPT_DIR.parent / ".env"]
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


def assert_not_anon_supabase_key(key: str) -> None:
    """Fail fast if SUPABASE_SERVICE_ROLE_KEY is accidentally an anon JWT."""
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
            "FAIL-FAST: SUPABASE_SERVICE_ROLE_KEY has JWT role='anon'. Configure the service_role key."
        )


def build_enrichment_row(
    *,
    as_of_date: str,
    symbol: str,
    ohlcv_provider: str,
    macro_context: dict[str, Any],
    edgar_catalysts: dict[str, Any],
    time_machine_mc: dict[str, Any],
    errors: list[str] | None = None,
) -> dict[str, Any]:
    sym = symbol.upper().strip()
    now_iso = datetime.now(timezone.utc).isoformat()
    return {
        "as_of_date": as_of_date,
        "symbol": sym,
        "source_tier": "gha_enrichment",
        "ohlcv_provider": ohlcv_provider,
        "macro_context": macro_context,
        "edgar_catalysts": edgar_catalysts,
        "time_machine_mc": time_machine_mc,
        "payload": {
            "version": "1.0.0",
            "errors": list(errors or []),
            "generated_at_utc": now_iso,
        },
        "updated_at": now_iso,
    }


def _fetch_latest_desk_symbols(url: str, key: str, max_symbols: int) -> list[str]:
    from supabase import create_client

    db = create_client(url, key)
    resp = (
        db.table("kairo_us_desk_candidates")
        .select("symbol,scan_date,rank")
        .order("scan_date", desc=True)
        .order("rank", desc=False)
        .limit(max_symbols)
        .execute()
    )
    syms: list[str] = []
    for row in resp.data or []:
        s = str(row.get("symbol") or "").upper().strip()
        if s and s not in syms:
            syms.append(s)
    return syms[:max_symbols]


def _upsert_enrichment_rows(url: str, key: str, rows: list[dict[str, Any]]) -> int:
    from supabase import create_client

    if not rows:
        return 0
    db = create_client(url, key)
    db.table("kairo_enrichment_snapshots").upsert(
        rows,
        on_conflict="as_of_date,symbol",
    ).execute()
    return len(rows)


def main(argv: list[str] | None = None) -> int:
    _load_dotenv_if_present()
    parser = argparse.ArgumentParser(description="Kairo free public GitHub Actions enrichment runner.")
    parser.add_argument("--symbols", default="", help="Optional comma-separated ticker list.")
    parser.add_argument("--max-symbols", type=int, default=15, help="Max symbols to enrich per run.")
    parser.add_argument("--replays", type=int, default=10_000, help="Monte Carlo replay count.")
    parser.add_argument("--dry-run", action="store_true", help="Compute enrichment without Supabase writes.")
    parser.add_argument(
        "--skip-if-unconfigured",
        action="store_true",
        help="Exit 0 cleanly if Supabase credentials are missing.",
    )
    parser.add_argument("--output-json", default="", help="Optional path to write enrichment JSON output.")
    args = parser.parse_args(argv)

    url = (os.getenv("SUPABASE_URL") or "").strip()
    key = (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    if not args.dry_run:
        if not url or not key:
            if args.skip_if_unconfigured:
                print("GHA enrichment skipped: SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY not configured.")
                return 0
            print("ERROR: SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required.", file=sys.stderr)
            return 1
        assert_not_anon_supabase_key(key)

    max_syms = max(1, int(args.max_symbols))
    if args.symbols.strip():
        symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()][:max_syms]
    elif url and key and not args.dry_run:
        try:
            symbols = _fetch_latest_desk_symbols(url, key, max_syms)
        except Exception as exc:
            print(f"WARNING: Could not read kairo_us_desk_candidates: {exc}", file=sys.stderr)
            symbols = []
        if not symbols:
            symbols = list(DEFAULT_DRY_RUN_SYMBOLS[:max_syms])
    else:
        symbols = list(DEFAULT_DRY_RUN_SYMBOLS[:max_syms])

    as_of_date = datetime.now(timezone.utc).date().isoformat()
    macro_context = fetch_macro_context_with_fallback()

    rows: list[dict[str, Any]] = []
    for sym in symbols:
        ohlcv = fetch_equity_ohlcv_with_fallback(sym, lookback_days=750)
        mc = run_time_machine_monte_carlo(ohlcv.bars, n_replays=max(100, int(args.replays)))
        edgar_cat = scan_edgar_catalysts(sym, lookback_days=30, as_of_date=as_of_date)
        row_errors = list(ohlcv.errors)
        if edgar_cat.get("error"):
            row_errors.append(f"edgar: {edgar_cat['error']}")
        rows.append(
            build_enrichment_row(
                as_of_date=as_of_date,
                symbol=sym,
                ohlcv_provider=ohlcv.provider,
                macro_context=macro_context,
                edgar_catalysts=edgar_cat,
                time_machine_mc=mc,
                errors=row_errors,
            )
        )

    upserted = 0
    if not args.dry_run:
        upserted = _upsert_enrichment_rows(url, key, rows)

    summary = {
        "status": "ok",
        "dry_run": bool(args.dry_run),
        "as_of_date": as_of_date,
        "symbols_processed": len(rows),
        "upserted": upserted,
        "macro_providers": macro_context.get("providers_used", {}),
        "rows": rows if args.dry_run else [{"symbol": r["symbol"], "ohlcv_provider": r["ohlcv_provider"], "mc_status": r["time_machine_mc"].get("status"), "edgar_status": r["edgar_catalysts"].get("status")} for r in rows],
    }

    if args.output_json.strip():
        out_path = Path(args.output_json.strip())
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
