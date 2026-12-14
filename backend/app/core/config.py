from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(_ROOT_ENV), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    frontend_origin: str = "http://127.0.0.1:3000"
    frontend_url: str = ""
    cors_origins: str = "http://localhost:3000,https://kairo-delta-khaki.vercel.app"

    @property
    def resolved_frontend_url(self) -> str:
        return (
            self.frontend_url or self.frontend_origin or "http://127.0.0.1:3000"
        ).rstrip("/")

    @property
    def resolved_cors_origins(self) -> list[str]:
        origins = parse_cors_origins(self.cors_origins)
        for extra in (self.frontend_url, self.frontend_origin):
            cleaned = extra.strip().rstrip("/")
            if cleaned and cleaned != "*" and cleaned not in origins:
                origins.append(cleaned)
        return origins or ["http://localhost:3000"]

    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_service_role_key: str = ""

    cron_secret: str = ""

    line_channel_access_token: str = ""
    line_channel_secret: str = ""
    line_target_user_id: str = ""

    # Phase 3: LLM Catalyst Agent
    llm_provider: str = "gemini"
    llm_api_key: str = ""
    gemini_api_key: str = ""
    llm_model: str = "gemini-2.5-flash"
    llm_timeout_seconds: float = 65.0
    llm_base_url: str = ""

    # Phase 3: Market-Open Gap Guardrail
    gap_max_chase_pct: float = 0.02
    gap_min_effective_rr: float = 1.5

    # Phase 8: Finnhub Free API (Earnings Blackout, News & Live US Quotes)
    finnhub_api_key: str = ""

    # Phase 9B: Watchlist Overrides & Supabase Storage Model Cache
    us_watchlist: str = ""
    crypto_watchlist: str = ""
    kairo_model_cache_ttl_hours: float = 168.0
    kairo_model_cache_bucket: str = "kairo-models"

    # Phase 9C (v0.4.1): Execution Mode & Position Sizing
    execution_mode: str = "PAPER"
    live_broker_enabled: bool = False
    default_risk_pct: float = 0.01
    max_position_pct: float = 0.20

    @property
    def resolved_execution_mode(self) -> str:
        return (self.execution_mode or "PAPER").upper().strip() or "PAPER"

    @property
    def FINNHUB_API_KEY(self) -> str:
        return self.finnhub_api_key.strip()

    @property
    def resolved_llm_api_key(self) -> str:
        return (self.llm_api_key or self.gemini_api_key).strip()


def parse_cors_origins(raw: str | None) -> list[str]:
    """Parse comma-separated CORS_ORIGINS, stripping blanks and rejecting wildcard '*'."""
    if not raw:
        return ["http://localhost:3000"]
    seen: list[str] = []
    for item in raw.split(","):
        cleaned = item.strip().rstrip("/")
        if cleaned and cleaned != "*" and cleaned not in seen:
            seen.append(cleaned)
    return seen or ["http://localhost:3000"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
