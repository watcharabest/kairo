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

    @property
    def resolved_frontend_url(self) -> str:
        return (
            self.frontend_url or self.frontend_origin or "http://127.0.0.1:3000"
        ).rstrip("/")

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
    llm_timeout_seconds: float = 35.0
    llm_base_url: str = ""

    # Phase 3: Market-Open Gap Guardrail
    gap_max_chase_pct: float = 0.02
    gap_min_effective_rr: float = 1.5

    @property
    def resolved_llm_api_key(self) -> str:
        return (self.llm_api_key or self.gemini_api_key).strip()


@lru_cache
def get_settings() -> Settings:
    return Settings()
