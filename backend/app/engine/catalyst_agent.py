from __future__ import annotations

import json
import logging
import re
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field, ValidationError, field_validator

from app.core.config import Settings, get_settings
from app.engine.news_fetcher import NewsHeadline

logger = logging.getLogger(__name__)

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_INTERACTIONS_API_REVISION = "2026-05-20"
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"


def _redact_secrets(text: str) -> str:
    """Redact API key query parameters from exception messages before logging."""
    return re.sub(r"(key=)[^&\s'\"()]+", r"\1***", text)

SYSTEM_PROMPT = (
    "You are an objective, risk-focused institutional trading analyst for Kairo. "
    "You ONLY enrich trade setups that have already passed quantitative macro regime, "
    "trend-pullback, and risk-reward (>=1:2) gates. NEVER alter, recommend changing, "
    "or override the provided quantitative entry, stop_loss, or target_price levels.\n"
    "Rules:\n"
    "- No hype, no generic filler, no disclaimers.\n"
    "- Return concise, concrete bull_case (1 to 3 bullets) and bear_case (1 to 3 bullets) "
    "grounded strictly in the provided signal metrics and news headlines.\n"
    "- Provide a concrete invalidation_trigger (fundamental/news catalyst or price-context "
    "condition that breaks the thesis).\n"
    "- Assign conviction_score from 1 (weak/conflicted) to 5 (strong aligned catalyst).\n"
    "- Populate risk_flags with short UPPER_SNAKE_CASE tags when applicable "
    "(e.g., EARNINGS_SOON, HIGH_VOLATILITY, MACRO_EVENT, NO_FRESH_NEWS).\n"
    "- If no news headlines are supplied, explicitly state in catalyst_summary that the "
    "thesis is technical-only and include NO_FRESH_NEWS in risk_flags.\n"
    "- Output strictly valid JSON matching the requested schema."
)

INTERACTIONS_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "catalyst_summary": {"type": "string"},
        "bull_case": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 1,
            "maxItems": 3,
        },
        "bear_case": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 1,
            "maxItems": 3,
        },
        "invalidation_trigger": {"type": "string"},
        "conviction_score": {
            "type": "integer",
            "minimum": 1,
            "maximum": 5,
        },
        "risk_flags": {
            "type": "array",
            "items": {"type": "string"},
        },
    },
    "required": [
        "catalyst_summary",
        "bull_case",
        "bear_case",
        "invalidation_trigger",
        "conviction_score",
        "risk_flags",
    ],
    "additionalProperties": False,
}


def _clean_bullet_list(values: list[str]) -> list[str]:
    cleaned = [item.strip() for item in values if isinstance(item, str) and item.strip()]
    return cleaned


def _normalize_risk_flags(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for raw in values:
        if not isinstance(raw, str):
            continue
        flag = raw.strip().upper().replace(" ", "_")
        if flag and flag not in seen:
            seen.add(flag)
            result.append(flag)
    return result


class CatalystReport(BaseModel):
    """Structured LLM catalyst enrichment report for a risk-gated trade setup."""

    symbol: str = Field(min_length=1)
    catalyst_summary: str = Field(min_length=1)
    bull_case: list[str] = Field(min_length=1, max_length=3)
    bear_case: list[str] = Field(min_length=1, max_length=3)
    invalidation_trigger: str = Field(min_length=1)
    conviction_score: int = Field(ge=1, le=5)
    risk_flags: list[str] = Field(default_factory=list)
    status: Literal["ok", "fallback_no_key", "fallback_error"]
    model_used: str = Field(min_length=1)

    @field_validator("bull_case", "bear_case", mode="before")
    @classmethod
    def _strip_bullets(cls, value: Any) -> Any:
        if isinstance(value, list):
            return _clean_bullet_list(value)
        return value

    @field_validator("risk_flags", mode="before")
    @classmethod
    def _clean_flags(cls, value: Any) -> Any:
        if isinstance(value, list):
            return _normalize_risk_flags(value)
        return value


class _LLMCatalystPayload(BaseModel):
    """Strict validation model for raw JSON returned by the LLM."""

    catalyst_summary: str = Field(min_length=1)
    bull_case: list[str] = Field(min_length=1, max_length=3)
    bear_case: list[str] = Field(min_length=1, max_length=3)
    invalidation_trigger: str = Field(min_length=1)
    conviction_score: int = Field(ge=1, le=5)
    risk_flags: list[str] = Field(default_factory=list)

    @field_validator("catalyst_summary", "invalidation_trigger")
    @classmethod
    def _require_non_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be blank")
        return cleaned

    @field_validator("bull_case", "bear_case", mode="before")
    @classmethod
    def _strip_bullets(cls, value: Any) -> Any:
        if isinstance(value, list):
            return _clean_bullet_list(value)
        return value

    @field_validator("risk_flags", mode="before")
    @classmethod
    def _clean_flags(cls, value: Any) -> Any:
        if isinstance(value, list):
            return _normalize_risk_flags(value)
        return value


def _build_user_prompt(
    signal: dict[str, Any],
    headlines: list[NewsHeadline],
) -> str:
    symbol = str(signal.get("symbol") or "UNKNOWN").upper().strip()
    market = str(signal.get("market") or signal.get("asset_class") or "UNKNOWN").upper().strip()
    strategy = signal.get("strategy_name") or "EMA20/50 Pullback"

    lines = [
        f"Symbol: {symbol} ({market})",
        f"Strategy: {strategy}",
        (
            f"Quant Plan (DO NOT ALTER): "
            f"entry_zone=[{signal.get('entry_low')}, {signal.get('entry_high')}], "
            f"stop_loss={signal.get('stop_loss')}, "
            f"target_price={signal.get('target_price')}, "
            f"rr_ratio=1:{signal.get('rr_ratio')}, "
            f"win_prob={signal.get('win_prob')}%"
        ),
    ]

    indicators = signal.get("indicators")
    if isinstance(indicators, dict) and indicators:
        lines.append(f"Technical Indicators: {json.dumps(indicators, sort_keys=True)}")

    tech_summary = signal.get("catalyst_summary")
    if isinstance(tech_summary, str) and tech_summary.strip():
        lines.append(f"Technical Summary: {tech_summary.strip()}")

    lines.append("")
    if headlines:
        lines.append("Recent News Headlines:")
        for idx, item in enumerate(headlines, start=1):
            pub = item.publisher or "Unknown"
            ts = item.published_at or "Unknown time"
            lines.append(f"{idx}. [{pub} | {ts}] {item.title}")
    else:
        lines.append(
            "Recent News Headlines: NONE AVAILABLE. "
            "Treat thesis as technical-only and include NO_FRESH_NEWS in risk_flags."
        )

    lines.append("")
    lines.append(
        "Return JSON with keys: catalyst_summary, bull_case (1-3 items), "
        "bear_case (1-3 items), invalidation_trigger, conviction_score (1-5), risk_flags."
    )
    return "\n".join(lines)


def _extract_json_text(raw_text: str) -> str:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 2 and lines[-1].strip() == "```":
            return "\n".join(lines[1:-1]).strip()
    return cleaned


def _build_fallback_report(
    *,
    symbol: str,
    signal: dict[str, Any],
    status: Literal["fallback_no_key", "fallback_error"],
    model_used: str,
    has_news: bool,
) -> CatalystReport:
    stop_loss = signal.get("stop_loss")
    invalidation = (
        f"Close below quantitative stop-loss level {stop_loss}."
        if stop_loss is not None
        else "Break below quantitative pullback support / stop-loss level."
    )

    if status == "fallback_no_key":
        summary = (
            "Technical-only setup: LLM catalyst enrichment skipped because no API key is configured."
            if not has_news
            else "LLM catalyst enrichment skipped because no API key is configured; relying on quant gates."
        )
    else:
        summary = (
            "Technical-only setup: LLM catalyst enrichment unavailable due to upstream error."
            if not has_news
            else "LLM catalyst enrichment unavailable due to upstream error; relying on quant gates."
        )

    risk_flags: list[str] = []
    if not has_news:
        risk_flags.append("NO_FRESH_NEWS")

    return CatalystReport(
        symbol=symbol,
        catalyst_summary=summary,
        bull_case=["Setup passed macro regime, EMA pullback, and >=1:2 R:R quantitative gates."],
        bear_case=["Qualitative news/catalyst risk was not verified by LLM enrichment."],
        invalidation_trigger=invalidation,
        conviction_score=3,
        risk_flags=risk_flags,
        status=status,
        model_used=model_used,
    )


class CatalystAgent:
    """Structured LLM Catalyst Agent that enriches risk-gated trade signals."""

    def __init__(
        self,
        *,
        provider: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout_seconds: float | None = None,
        base_url: str | None = None,
        settings: Settings | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        cfg = settings if settings is not None else get_settings()
        self.provider = (
            (provider if provider is not None else cfg.llm_provider).strip().lower()
            or "gemini"
        )
        self.api_key = (
            api_key if api_key is not None else cfg.resolved_llm_api_key
        ).strip()
        self.model = (
            (model if model is not None else cfg.llm_model).strip()
            or "gemini-2.5-flash"
        )
        self.timeout_seconds = float(
            timeout_seconds if timeout_seconds is not None else cfg.llm_timeout_seconds
        )
        self.base_url = (
            (base_url if base_url is not None else cfg.llm_base_url).strip().rstrip("/")
        )
        self._transport = transport

    def _call_gemini(self, user_prompt: str) -> str:
        if self.base_url:
            url = (
                self.base_url
                if self.base_url.endswith("/interactions")
                else f"{self.base_url}/interactions"
            )
        else:
            url = f"{GEMINI_API_BASE}/interactions"

        headers = {
            "x-goog-api-key": self.api_key,
            "Content-Type": "application/json",
            "Api-Revision": GEMINI_INTERACTIONS_API_REVISION,
        }
        combined_input = f"{SYSTEM_PROMPT}\n\n{user_prompt}"
        body: dict[str, Any] = {
            "model": self.model,
            "store": False,
            "input": combined_input,
            "response_format": {
                "type": "text",
                "mime_type": "application/json",
                "schema": INTERACTIONS_RESPONSE_SCHEMA,
            },
        }
        with httpx.Client(
            timeout=self.timeout_seconds,
            transport=self._transport,
        ) as client:
            resp = client.post(url, headers=headers, json=body)
            resp.raise_for_status()
            data = resp.json()

        steps = data.get("steps")
        if not isinstance(steps, list) or not steps:
            raise ValueError("Gemini Interactions response missing steps")

        text_chunks: list[str] = []
        for step in steps:
            if not isinstance(step, dict):
                continue
            if step.get("type") != "model_output":
                continue
            content = step.get("content")
            if isinstance(content, list):
                for block in content:
                    if (
                        isinstance(block, dict)
                        and block.get("type") == "text"
                        and isinstance(block.get("text"), str)
                        and block["text"].strip()
                    ):
                        text_chunks.append(block["text"])
            elif isinstance(content, str) and content.strip():
                text_chunks.append(content)

        if not text_chunks:
            raise ValueError("Gemini Interactions response missing model_output text")
        return "\n".join(text_chunks)

    def _call_openai_compatible(self, user_prompt: str) -> str:
        base = self.base_url or DEFAULT_OPENAI_BASE_URL
        url = f"{base}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        body: dict[str, Any] = {
            "model": self.model,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
        }
        with httpx.Client(
            timeout=self.timeout_seconds,
            transport=self._transport,
        ) as client:
            resp = client.post(url, headers=headers, json=body)
            resp.raise_for_status()
            data = resp.json()

        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ValueError("OpenAI-compatible response missing choices")
        content = choices[0].get("message", {}).get("content")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("OpenAI-compatible response returned empty content")
        return content

    def analyze(
        self,
        signal: dict[str, Any],
        headlines: list[NewsHeadline] | None = None,
    ) -> CatalystReport:
        """Analyze a risk-gated trade signal + news headlines and return a structured report.

        Never raises on missing keys, network errors, timeouts, or malformed LLM output.
        """
        symbol = str(signal.get("symbol") or "UNKNOWN").upper().strip() or "UNKNOWN"
        news_list = list(headlines) if headlines is not None else []
        has_news = len(news_list) > 0

        if not self.api_key:
            return _build_fallback_report(
                symbol=symbol,
                signal=signal,
                status="fallback_no_key",
                model_used=self.model,
                has_news=has_news,
            )

        user_prompt = _build_user_prompt(signal, news_list)

        try:
            if self.provider == "gemini":
                raw_text = self._call_gemini(user_prompt)
            elif self.provider == "openai_compatible":
                raw_text = self._call_openai_compatible(user_prompt)
            else:
                raise ValueError(f"Unsupported LLM_PROVIDER: {self.provider}")

            parsed_json = json.loads(_extract_json_text(raw_text))
            payload = _LLMCatalystPayload.model_validate(parsed_json)

            flags = list(payload.risk_flags)
            if not has_news and "NO_FRESH_NEWS" not in flags:
                flags.append("NO_FRESH_NEWS")

            return CatalystReport(
                symbol=symbol,
                catalyst_summary=payload.catalyst_summary,
                bull_case=payload.bull_case,
                bear_case=payload.bear_case,
                invalidation_trigger=payload.invalidation_trigger,
                conviction_score=payload.conviction_score,
                risk_flags=flags,
                status="ok",
                model_used=self.model,
            )
        except (
            httpx.HTTPError,
            json.JSONDecodeError,
            ValidationError,
            KeyError,
            IndexError,
            TypeError,
            ValueError,
            Exception,
        ) as exc:
            logger.warning(
                "CatalystAgent failed for %s (provider=%s, model=%s): %s",
                symbol,
                self.provider,
                self.model,
                _redact_secrets(str(exc)),
            )
            return _build_fallback_report(
                symbol=symbol,
                signal=signal,
                status="fallback_error",
                model_used=self.model,
                has_news=has_news,
            )


__all__ = [
    "CatalystAgent",
    "CatalystReport",
    "NewsHeadline",
]
