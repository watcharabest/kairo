from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.routers import backtest, health, jobs, ledger, meta, picks, skills

settings = get_settings()

app = FastAPI(title="Kairo Trading Signal Monitor API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(
        {
            settings.resolved_frontend_url,
            settings.frontend_origin,
            "http://127.0.0.1:3000",
            "http://localhost:3000",
        }
    ),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(jobs.router)
app.include_router(picks.router)
app.include_router(backtest.router)
app.include_router(ledger.router)
app.include_router(skills.router)
app.include_router(meta.router)
