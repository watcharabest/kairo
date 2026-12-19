from __future__ import annotations

import hmac
from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, Header, HTTPException
from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.routers.jobs import ScanRequest, run_market_scan

router = APIRouter(prefix="/api/cron", tags=["cron"])


class CronScanRequest(BaseModel):
    market: Literal["US", "CRYPTO", "ALL"] = "US"
    dry_run: bool = False
    symbols: list[str] | None = None
    bypass_regime: bool = False
    force_retrain: bool = False


def verify_cron_header(
    x_cron_secret: str | None = Header(default=None, alias="X-CRON-SECRET"),
    settings: Settings = Depends(get_settings),
) -> None:
    """Require non-empty CRON_SECRET and constant-time match with X-CRON-SECRET."""
    expected = (settings.cron_secret or "").strip()
    provided = (x_cron_secret or "").strip()
    if not expected or not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing X-CRON-SECRET")


@router.post("/scan", dependencies=[Depends(verify_cron_header)])
def trigger_cron_scan(
    body: CronScanRequest | None = Body(default=None),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Production scheduled scan entrypoint protected by X-CRON-SECRET."""
    req = body or CronScanRequest()
    if req.market == "CRYPTO" and not settings.enable_crypto_market:
        raise HTTPException(
            status_code=410,
            detail="Crypto market is decommissioned in v0.9.0; Kairo is US-equities only.",
        )
    decommissioned: list[str] = []
    if req.market == "ALL":
        if settings.enable_crypto_market:
            markets: list[Literal["US", "CRYPTO"]] = ["US", "CRYPTO"]
        else:
            markets = ["US"]
            decommissioned = ["CRYPTO"]
    else:
        markets = [req.market]
    results: dict[str, Any] = {}
    for mkt in markets:
        results[mkt] = run_market_scan(
            ScanRequest(
                market=mkt,
                demo_mode=req.dry_run,
                symbols=req.symbols,
                bypass_regime=req.bypass_regime,
                force_retrain=req.force_retrain,
            )
        )

    payload: dict[str, Any] = {
        "status": "ok",
        "market": req.market,
        "dry_run": req.dry_run,
        "results": results,
    }
    if decommissioned:
        payload["decommissioned_markets"] = decommissioned
    return payload
