from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import logging
import threading
import time
from typing import Any, Callable, Generic, TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

MIN_GEMINI_TIMEOUT_SEC = 10.0

T = TypeVar("T", bound=BaseModel)


class Tier(str, Enum):
    WORKER = "tier1_worker"
    JUDGE = "tier2_judge"


class GeminiRouterError(RuntimeError):
    """Base error for 2-tier Gemini model router."""


class GeminiConfigError(GeminiRouterError):
    """Raised when Gemini API key or authentication configuration is invalid/missing."""


class GeminiQuotaExhaustedError(GeminiRouterError):
    """Raised when all models in a tier exhaust quota/budget or are in cooldown."""


class GeminiAllModelsFailedError(GeminiRouterError):
    """Raised when all candidate models in a tier fail with non-quota errors."""


class GeminiCallTelemetry(BaseModel):
    model_used: str
    tier: str
    attempts: int
    latency_ms: float
    fallback_triggered: bool
    error_chain: list[str]


@dataclass(frozen=True)
class StructuredGenerationResult(Generic[T]):
    data: T
    telemetry: GeminiCallTelemetry
    raw_text: str = ""


@dataclass(frozen=True)
class TextGenerationResult:
    text: str
    telemetry: GeminiCallTelemetry


def _default_utc_date() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _classify_exception(exc: Exception) -> str:
    """Classify exception into 'auth', 'quota', or 'transient'."""
    status_code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    msg = f"{type(exc).__name__}: {exc}".lower()

    if status_code in (401, 403) or "api key not valid" in msg or "permission denied" in msg or "unauthenticated" in msg:
        return "auth"
    if (
        status_code == 429
        or "429" in msg
        or "resource_exhausted" in msg
        or "resource exhausted" in msg
        or "quota" in msg
        or "rate limit" in msg
    ):
        return "quota"
    return "transient"


def _is_daily_quota_error(exc: Exception) -> bool:
    msg = f"{exc}".lower()
    return any(
        token in msg
        for token in ("perday", "generaterequestsperday", "per day", "daily")
    )


class GeminiModelRouter:
    """Centralized, thread-safe 2-tier Gemini router using the official google-genai SDK."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        api_key: str | None = None,
        client: Any | None = None,
        clock: Callable[[], float] | None = None,
        utc_date_fn: Callable[[], str] | None = None,
    ) -> None:
        cfg = settings or get_settings()
        self._api_key = (api_key if api_key is not None else cfg.resolved_llm_api_key).strip()
        self._client = client
        self._clock = clock or time.monotonic
        self._utc_date_fn = utc_date_fn or _default_utc_date

        self._tier_models: dict[Tier, list[str]] = {
            Tier.WORKER: list(cfg.resolved_gemini_tier1_models),
            Tier.JUDGE: list(cfg.resolved_gemini_tier2_models),
        }
        self._tier_budgets: dict[Tier, int] = {
            Tier.WORKER: max(1, int(cfg.gemini_tier1_daily_budget)),
            Tier.JUDGE: max(1, int(cfg.gemini_tier2_daily_budget)),
        }
        self._timeout_sec = max(MIN_GEMINI_TIMEOUT_SEC, float(cfg.gemini_request_timeout_sec))
        self._cooldown_sec = max(0.0, float(cfg.gemini_cooldown_seconds))
        self._tier2_per_model_rpm_cap = max(1, int(cfg.gemini_tier2_per_model_rpm_cap))
        self._tier2_per_model_daily_cap = max(1, int(cfg.gemini_tier2_per_model_daily_cap))

        self._lock = threading.Lock()
        self._usage_day: str = self._utc_date_fn()
        self._tier_counts: dict[Tier, int] = {Tier.WORKER: 0, Tier.JUDGE: 0}
        self._model_counts: dict[str, int] = {}
        self._cooldown_until: dict[str, float] = {}
        self._model_rpm_timestamps: dict[str, list[float]] = {}
        self._model_daily_exhausted: set[str] = set()

    def _rollover_if_needed_locked(self) -> None:
        today = self._utc_date_fn()
        if today != self._usage_day:
            self._usage_day = today
            self._tier_counts = {Tier.WORKER: 0, Tier.JUDGE: 0}
            self._model_counts.clear()
            self._model_daily_exhausted.clear()

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self._api_key:
            raise GeminiConfigError(
                "Gemini API key is not configured (set GEMINI_API_KEY or LLM_API_KEY)."
            )
        self._client = genai.Client(
            api_key=self._api_key,
            http_options=types.HttpOptions(timeout=int(self._timeout_sec * 1000)),
        )
        return self._client

    def get_usage_snapshot(self) -> dict[str, Any]:
        """Return thread-safe snapshot of daily usage counts and active model cooldowns."""
        now = self._clock()
        with self._lock:
            self._rollover_if_needed_locked()
            active_cooldowns = {
                model: round(until - now, 2)
                for model, until in self._cooldown_until.items()
                if until > now
            }
            model_rpm_counts = {
                model: len([ts for ts in stamps if (now - ts) < 60.0])
                for model, stamps in self._model_rpm_timestamps.items()
            }
            return {
                "utc_day": self._usage_day,
                "tier_counts": {t.value: c for t, c in self._tier_counts.items()},
                "tier_budgets": {t.value: b for t, b in self._tier_budgets.items()},
                "model_counts": dict(self._model_counts),
                "model_rpm_counts": model_rpm_counts,
                "daily_exhausted_models": sorted(self._model_daily_exhausted),
                "active_cooldowns": active_cooldowns,
            }

    def generate_structured(
        self,
        tier: Tier,
        prompt: str,
        response_schema: type[T],
        *,
        system_instruction: str | None = None,
        temperature: float = 0.2,
        allow_tier1_emergency_fallback: bool = False,
    ) -> StructuredGenerationResult[T]:
        """Generate a Pydantic-validated structured output using the requested tier."""
        config = types.GenerateContentConfig(
            temperature=temperature,
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=response_schema,
        )
        raw_text, parsed, telemetry = self._execute_with_fallback(
            tier=tier,
            prompt=prompt,
            config=config,
            response_schema=response_schema,
            allow_tier1_emergency_fallback=allow_tier1_emergency_fallback,
        )
        return StructuredGenerationResult(data=parsed, telemetry=telemetry, raw_text=raw_text)

    def generate_text(
        self,
        tier: Tier,
        prompt: str,
        *,
        system_instruction: str | None = None,
        temperature: float = 0.3,
        allow_tier1_emergency_fallback: bool = False,
    ) -> TextGenerationResult:
        """Generate plain text using the requested tier."""
        config = types.GenerateContentConfig(
            temperature=temperature,
            system_instruction=system_instruction,
        )
        text, _parsed, telemetry = self._execute_with_fallback(
            tier=tier,
            prompt=prompt,
            config=config,
            response_schema=None,
            allow_tier1_emergency_fallback=allow_tier1_emergency_fallback,
        )
        return TextGenerationResult(text=text, telemetry=telemetry)

    def _execute_with_fallback(
        self,
        *,
        tier: Tier,
        prompt: str,
        config: types.GenerateContentConfig,
        response_schema: type[T] | None,
        allow_tier1_emergency_fallback: bool,
    ) -> tuple[str, Any, GeminiCallTelemetry]:
        started = self._clock()
        client = self._get_client()
        error_chain: list[str] = []

        try:
            return self._run_tier_loop(
                client=client,
                tier=tier,
                prompt=prompt,
                config=config,
                response_schema=response_schema,
                started=started,
                error_chain=error_chain,
            )
        except GeminiQuotaExhaustedError as exc:
            if tier == Tier.JUDGE and allow_tier1_emergency_fallback:
                logger.warning(
                    "Tier 2 Judge quota exhausted (%s); downgrading to Tier 1 Worker emergency fallback.",
                    exc,
                )
                error_chain.append(f"tier2_downgrade: {exc}")
                return self._run_tier_loop(
                    client=client,
                    tier=Tier.WORKER,
                    prompt=prompt,
                    config=config,
                    response_schema=response_schema,
                    started=started,
                    error_chain=error_chain,
                    force_fallback_flag=True,
                )
            raise

    def _run_tier_loop(
        self,
        *,
        client: Any,
        tier: Tier,
        prompt: str,
        config: types.GenerateContentConfig,
        response_schema: type[T] | None,
        started: float,
        error_chain: list[str],
        force_fallback_flag: bool = False,
    ) -> tuple[str, Any, GeminiCallTelemetry]:
        models = self._tier_models.get(tier, [])
        if not models:
            raise GeminiConfigError(f"No models configured for {tier.value}.")

        with self._lock:
            self._rollover_if_needed_locked()
            if self._tier_counts[tier] >= self._tier_budgets[tier]:
                raise GeminiQuotaExhaustedError(
                    f"Daily budget exhausted for {tier.value} "
                    f"({self._tier_counts[tier]}/{self._tier_budgets[tier]})."
                )

        attempts = 0
        quota_or_cooldown_only = True

        for idx, model_name in enumerate(models):
            now = self._clock()
            with self._lock:
                self._rollover_if_needed_locked()
                if self._tier_counts[tier] >= self._tier_budgets[tier]:
                    raise GeminiQuotaExhaustedError(
                        f"Daily budget exhausted for {tier.value} "
                        f"({self._tier_counts[tier]}/{self._tier_budgets[tier]})."
                    )
                cooldown_until = self._cooldown_until.get(model_name, 0.0)
                if cooldown_until > now:
                    remaining = round(cooldown_until - now, 1)
                    error_chain.append(f"{model_name}: skipped (cooldown {remaining}s remaining)")
                    continue
                if model_name in self._model_daily_exhausted:
                    error_chain.append(f"{model_name}: skipped (daily quota exhausted)")
                    continue
                if tier == Tier.JUDGE:
                    if self._model_counts.get(model_name, 0) >= self._tier2_per_model_daily_cap:
                        error_chain.append(
                            f"{model_name}: skipped (per-model daily cap {self._tier2_per_model_daily_cap} reached)"
                        )
                        continue
                    recent = [
                        ts for ts in self._model_rpm_timestamps.get(model_name, [])
                        if (now - ts) < 60.0
                    ]
                    self._model_rpm_timestamps[model_name] = recent
                    if len(recent) >= self._tier2_per_model_rpm_cap:
                        error_chain.append(
                            f"{model_name}: skipped (per-model RPM cap {self._tier2_per_model_rpm_cap} reached)"
                        )
                        continue
                    recent.append(now)
                self._tier_counts[tier] += 1
                self._model_counts[model_name] = self._model_counts.get(model_name, 0) + 1

            attempts += 1
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=config,
                )
                raw_text = str(getattr(response, "text", None) or "").strip()
                parsed: Any = None
                if response_schema is not None:
                    resp_parsed = getattr(response, "parsed", None)
                    if isinstance(resp_parsed, response_schema):
                        parsed = resp_parsed
                    else:
                        if not raw_text:
                            raise ValueError(f"{model_name} returned empty structured response")
                        parsed = response_schema.model_validate_json(raw_text)
                elif not raw_text:
                    raise ValueError(f"{model_name} returned empty text response")

                latency_ms = round(max(0.0, (self._clock() - started) * 1000.0), 2)
                telemetry = GeminiCallTelemetry(
                    model_used=model_name,
                    tier=tier.value,
                    attempts=attempts,
                    latency_ms=latency_ms,
                    fallback_triggered=force_fallback_flag or idx > 0 or len(error_chain) > 0,
                    error_chain=error_chain,
                )
                return raw_text, parsed, telemetry

            except Exception as exc:
                kind = _classify_exception(exc)
                if kind == "auth":
                    raise GeminiConfigError(f"Gemini authentication failed on {model_name}: {exc}") from exc

                err_entry = f"{model_name}: {type(exc).__name__}: {exc}"
                error_chain.append(err_entry)

                if kind == "quota":
                    if _is_daily_quota_error(exc):
                        with self._lock:
                            self._model_daily_exhausted.add(model_name)
                    elif self._cooldown_sec > 0.0:
                        with self._lock:
                            self._cooldown_until[model_name] = self._clock() + self._cooldown_sec
                    logger.warning(
                        "Gemini %s model %s hit quota/rate limit; advancing to fallback (%s).",
                        tier.value,
                        model_name,
                        exc,
                    )
                else:
                    quota_or_cooldown_only = False
                    logger.warning(
                        "Gemini %s model %s failed; advancing to fallback (%s).",
                        tier.value,
                        model_name,
                        exc,
                    )

        summary = "; ".join(error_chain) if error_chain else "no models available"
        if quota_or_cooldown_only:
            raise GeminiQuotaExhaustedError(
                f"All {tier.value} models exhausted quota or are in cooldown: {summary}"
            )
        raise GeminiAllModelsFailedError(
            f"All {tier.value} models failed: {summary}"
        )
