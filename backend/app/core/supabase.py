from functools import lru_cache

from supabase import Client, create_client

from app.core.config import get_settings


def is_supabase_admin_configured() -> bool:
    settings = get_settings()
    url = settings.supabase_url.strip()
    key = settings.supabase_service_role_key.strip()
    if not url or not key:
        return False
    if "your-project" in url or key.startswith("your-"):
        return False
    return True


@lru_cache
def get_supabase_admin() -> Client | None:
    if not is_supabase_admin_configured():
        return None
    settings = get_settings()
    return create_client(
        settings.supabase_url.strip(),
        settings.supabase_service_role_key.strip(),
    )
