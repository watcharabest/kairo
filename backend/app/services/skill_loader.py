from __future__ import annotations

import logging

from app.engine.skill_registry import EmaPullbackSkill, SkillRegistry

logger = logging.getLogger(__name__)


def build_default_skill_registry() -> SkillRegistry:
    """Composition-layer loader that registers core_engine skills and safely loads skills_rd."""
    registry = SkillRegistry()
    registry.register(EmaPullbackSkill())

    try:
        from skills_rd.donchian_breakout import DonchianBreakoutSkill

        registry.register(DonchianBreakoutSkill())
    except Exception as exc:
        logger.warning(
            "Skipping R&D skill skills_rd.donchian_breakout due to load error: %s",
            exc,
        )

    return registry


__all__ = ["build_default_skill_registry"]
