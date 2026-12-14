from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Any

import httpx
from pydantic import BaseModel, Field
import yfinance as yf

logger = logging.getLogger(__name__)

CRYPTOCOMPARE_NEWS_URL = "https://min-api.cryptocompare.com/data/v2/news/"
DEFAULT_CRYPTO_TIMEOUT_SECONDS = 5.0


class NewsHeadline(BaseModel):
    """Normalized news headline item for LLM catalyst context."""

    title: str = Field(min_length=1)
    publisher: str | None = None
    published_at: str | None = None
    link: str | None = None


def _clean_str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned if cleaned else None


def _timestamp_to_iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned or None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc).isoformat()
        except (TypeError, ValueError, OSError, OverflowError):
            return None
    return None


def _parse_yfinance_item(item: Any) -> NewsHeadline | None:
    """Parse both legacy flat yfinance news dicts and newer nested content dicts."""
    if not isinstance(item, dict):
        return None

    content = item.get("content")
    if isinstance(content, dict):
        title = _clean_str(content.get("title")) or _clean_str(item.get("title"))
        if not title:
            return None

        provider = content.get("provider")
        publisher = None
        if isinstance(provider, dict):
            publisher = _clean_str(provider.get("displayName")) or _clean_str(
                provider.get("name")
            )
        if not publisher:
            publisher = _clean_str(content.get("publisher")) or _clean_str(
                item.get("publisher")
            )

        published_at = (
            _timestamp_to_iso(content.get("pubDate"))
            or _timestamp_to_iso(content.get("displayTime"))
            or _timestamp_to_iso(item.get("providerPublishTime"))
        )

        canonical = content.get("canonicalUrl")
        click_through = content.get("clickThroughUrl")
        link = None
        if isinstance(canonical, dict):
            link = _clean_str(canonical.get("url"))
        if not link and isinstance(click_through, dict):
            link = _clean_str(click_through.get("url"))
        if not link:
            link = _clean_str(content.get("link")) or _clean_str(item.get("link"))

        return NewsHeadline(
            title=title,
            publisher=publisher,
            published_at=published_at,
            link=link,
        )

    # Legacy flat yfinance schema
    title = _clean_str(item.get("title"))
    if not title:
        return None

    publisher = _clean_str(item.get("publisher"))
    published_at = _timestamp_to_iso(item.get("providerPublishTime")) or _timestamp_to_iso(
        item.get("pubDate")
    )
    link = _clean_str(item.get("link"))

    return NewsHeadline(
        title=title,
        publisher=publisher,
        published_at=published_at,
        link=link,
    )


def _extract_crypto_base_asset(symbol: str) -> str:
    upper = symbol.upper().strip()
    for suffix in ("USDT", "USDC", "BUSD", "USD", "-USD"):
        if upper.endswith(suffix) and len(upper) > len(suffix):
            return upper[: -len(suffix)]
    return upper


def _fetch_us_news(symbol: str, max_items: int) -> list[NewsHeadline]:
    ticker = yf.Ticker(symbol.upper().strip())
    raw_news = getattr(ticker, "news", None)
    if not isinstance(raw_news, list):
        return []

    headlines: list[NewsHeadline] = []
    for item in raw_news:
        parsed = _parse_yfinance_item(item)
        if parsed is not None:
            headlines.append(parsed)
        if len(headlines) >= max_items:
            break
    return headlines


def _fetch_crypto_news(
    symbol: str,
    max_items: int,
    timeout: float = DEFAULT_CRYPTO_TIMEOUT_SECONDS,
    transport: httpx.BaseTransport | None = None,
) -> list[NewsHeadline]:
    base_asset = _extract_crypto_base_asset(symbol)
    clamped_timeout = max(0.5, min(float(timeout), DEFAULT_CRYPTO_TIMEOUT_SECONDS))
    params = {
        "lang": "EN",
        "categories": base_asset,
    }
    with httpx.Client(timeout=clamped_timeout, transport=transport) as client:
        resp = client.get(CRYPTOCOMPARE_NEWS_URL, params=params)
        resp.raise_for_status()
        payload = resp.json()

    if not isinstance(payload, dict):
        return []
    items = payload.get("Data")
    if not isinstance(items, list):
        return []

    headlines: list[NewsHeadline] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        title = _clean_str(item.get("title"))
        if not title:
            continue
        source_info = item.get("source_info")
        publisher = None
        if isinstance(source_info, dict):
            publisher = _clean_str(source_info.get("name"))
        if not publisher:
            publisher = _clean_str(item.get("source"))
        published_at = _timestamp_to_iso(item.get("published_on"))
        link = _clean_str(item.get("url")) or _clean_str(item.get("guid"))
        headlines.append(
            NewsHeadline(
                title=title,
                publisher=publisher,
                published_at=published_at,
                link=link,
            )
        )
        if len(headlines) >= max_items:
            break
    return headlines


def fetch_news_headlines(
    symbol: str,
    asset_class: str,
    max_items: int = 5,
    *,
    timeout: float = DEFAULT_CRYPTO_TIMEOUT_SECONDS,
    transport: httpx.BaseTransport | None = None,
) -> list[NewsHeadline]:
    """Fetch recent news headlines for a US equity or Crypto symbol.

    Never raises on network errors, timeouts, or malformed payloads; logs a
    warning and returns an empty list instead.
    """
    clean_symbol = symbol.upper().strip()
    if not clean_symbol or max_items <= 0:
        return []

    asset_norm = asset_class.upper().strip()
    try:
        if asset_norm in ("US", "US_EQUITY", "EQUITY", "STOCK", "ETF"):
            return _fetch_us_news(clean_symbol, max_items=max_items)
        if asset_norm == "CRYPTO":
            return _fetch_crypto_news(
                clean_symbol,
                max_items=max_items,
                timeout=timeout,
                transport=transport,
            )
        logger.warning(
            "Unsupported asset_class '%s' for news fetch on %s; returning empty list.",
            asset_class,
            clean_symbol,
        )
        return []
    except Exception as exc:
        logger.warning(
            "News fetch failed for %s (%s): %s",
            clean_symbol,
            asset_norm,
            exc,
        )
        return []
