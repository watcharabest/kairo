from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.core.version import APP_VERSION
from app.routers import backtest, cron, health, jobs, ledger, market, meta, picks, skills, telemetry, us_desk

settings = get_settings()

app = FastAPI(title="Kairo Trading Signal Monitor API", version=APP_VERSION)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.resolved_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(cron.router)
app.include_router(jobs.router)
app.include_router(picks.router)
app.include_router(backtest.router)
app.include_router(ledger.router)
app.include_router(skills.router)
app.include_router(meta.router)
app.include_router(market.router)
app.include_router(telemetry.router)
app.include_router(us_desk.router)
