from fastapi import APIRouter

from app.core.supabase import is_supabase_admin_configured
from app.core.version import APP_VERSION

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check() -> dict[str, object]:
    return {
        "status": "ok",
        "service": "kairo-api",
        "version": APP_VERSION,
        "supabase_configured": is_supabase_admin_configured(),
    }
