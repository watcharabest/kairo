from __future__ import annotations

from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from app.engine.rules.ema_pullback import evaluate_ema_pullback


class SkillMetadata(BaseModel):
    """Metadata describing a registered trading strategy skill."""

    skill_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    source: Literal["core_engine", "skills_rd"]
    description: str = Field(min_length=1)
    enabled_for_live: bool = False


@runtime_checkable
class StrategySkill(Protocol):
    """Protocol implemented by all Kairo core and R&D strategy skills."""

    metadata: SkillMetadata

    def evaluate(
        self,
        candles: list[dict[str, Any]],
        symbol: str,
        asset_class: str,
    ) -> dict[str, Any] | None:
        """Evaluate closed OHLCV candles and return a trade-plan dict or None."""
        ...


class SkillRegistry:
    """In-memory registry for core_engine and skills_rd trading strategies."""

    def __init__(self) -> None:
        self._skills: dict[str, StrategySkill] = {}

    def register(
        self,
        skill: StrategySkill,
        *,
        overwrite: bool = False,
    ) -> None:
        skill_id = skill.metadata.skill_id.strip()
        if not skill_id:
            raise ValueError("skill_id must not be empty")
        if skill_id in self._skills and not overwrite:
            raise ValueError(f"Duplicate skill_id: '{skill_id}'")
        self._skills[skill_id] = skill

    def get(self, skill_id: str) -> StrategySkill:
        key = skill_id.strip()
        if key not in self._skills:
            raise KeyError(f"Unknown strategy skill_id: '{key}'")
        return self._skills[key]

    def list_metadata(self) -> list[SkillMetadata]:
        return [skill.metadata for skill in self._skills.values()]

    def list_live_skills(self) -> list[StrategySkill]:
        return [
            skill
            for skill in self._skills.values()
            if skill.metadata.enabled_for_live
        ]


def _normalize_market(asset_class: str) -> str:
    norm = asset_class.upper().strip()
    if norm in ("US", "US_EQUITY", "EQUITY", "STOCK", "ETF"):
        return "US"
    if norm == "CRYPTO":
        return "CRYPTO"
    return norm


class EmaPullbackSkill:
    """Core deterministic EMA20/50 pullback strategy skill."""

    metadata = SkillMetadata(
        skill_id="ema_pullback",
        name="EMA20/50 Pullback",
        version="1.0.0",
        source="core_engine",
        description=(
            "Deterministic trend pullback: Close > EMA20 > EMA50 with "
            "RSI(14) in [42, 65] and ATR-sized stop/target (>= 1:2.5 R:R)."
        ),
        enabled_for_live=True,
    )

    def evaluate(
        self,
        candles: list[dict[str, Any]],
        symbol: str,
        asset_class: str,
    ) -> dict[str, Any] | None:
        return evaluate_ema_pullback(
            symbol=symbol,
            market=_normalize_market(asset_class),
            candles=candles,
        )


__all__ = [
    "EmaPullbackSkill",
    "SkillMetadata",
    "SkillRegistry",
    "StrategySkill",
]
