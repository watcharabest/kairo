from __future__ import annotations

from fastapi import APIRouter

from app.services.skill_loader import build_default_skill_registry

router = APIRouter(prefix="/api", tags=["skills"])


@router.get("/skills")
def list_skills() -> dict[str, object]:
    """List all registered core_engine and skills_rd strategy skills."""
    registry = build_default_skill_registry()
    return {
        "status": "ok",
        "skills": [meta.model_dump() for meta in registry.list_metadata()],
    }
