from fastapi import APIRouter

from app.core.supabase import is_supabase_admin_configured

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check() -> dict[str, object]:
    return {
        "status": "ok",
        "service": "kairo-api",
        "version": "0.8.0",
        "supabase_configured": is_supabase_admin_configured(),
    }
