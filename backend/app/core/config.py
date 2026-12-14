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


@lru_cache
def get_settings() -> Settings:
    return Settings()
