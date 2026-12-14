from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.core.config import Settings
from app.engine import news_fetcher
from app.engine.catalyst_agent import CatalystAgent, CatalystReport, NewsHeadline


SAMPLE_SIGNAL: dict[str, Any] = {
    "symbol": "NVDA",
    "market": "US",
    "strategy_name": "EMA20/50 Pullback",
    "win_prob": 68.5,
    "entry_low": 124.20,
    "entry_high": 126.10,
    "stop_loss": 119.50,
    "target_price": 142.60,
    "rr_ratio": 2.5,
    "catalyst_summary": "Uptrend pullback: Close 125.50 > EMA20 125.15 > EMA50 118.40, RSI(14) 51.2.",
    "indicators": {
        "close": 125.50,
        "ema20": 125.15,
        "ema50": 118.40,
        "rsi14": 51.2,
        "atr14": 3.15,
    },
}


# ---------------------------------------------------------------------------
# News Fetcher Tests
# ---------------------------------------------------------------------------


def test_news_fetcher_parses_legacy_and_nested_yfinance_formats(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_raw_news = [
        # Legacy flat yfinance format
        {
            "title": "NVIDIA expands data center GPU supply",
            "publisher": "Reuters",
            "providerPublishTime": 1735689600,
            "link": "https://example.com/nvda-legacy",
        },
        # Newer nested yfinance content format
        {
            "id": "abc-123",
            "content": {
                "title": "Hyperscalers raise AI capex guidance for 2026",
                "provider": {"displayName": "Bloomberg"},
                "pubDate": "2026-01-15T14:30:00Z",
                "canonicalUrl": {"url": "https://example.com/nvda-nested"},
            },
        },
        # Newer nested format using clickThroughUrl fallback
        {
            "id": "def-456",
            "content": {
                "title": "Semiconductor index pulls back on macro rates",
                "provider": {"name": "WSJ"},
                "displayTime": "2026-01-14T09:00:00Z",
                "clickThroughUrl": {"url": "https://example.com/nvda-click"},
            },
        },
        # Malformed entry without title should be skipped cleanly
        {"content": {"title": "   "}},
    ]

    class FakeTicker:
        def __init__(self, symbol: str) -> None:
            self.symbol = symbol
            self.news = fake_raw_news

    monkeypatch.setattr(news_fetcher.yf, "Ticker", FakeTicker)

    items = news_fetcher.fetch_news_headlines("NVDA", "US_EQUITY", max_items=5)
    assert len(items) == 3

    assert items[0].title == "NVIDIA expands data center GPU supply"
    assert items[0].publisher == "Reuters"
    assert items[0].published_at == "2025-01-01T00:00:00+00:00"
    assert items[0].link == "https://example.com/nvda-legacy"

    assert items[1].title == "Hyperscalers raise AI capex guidance for 2026"
    assert items[1].publisher == "Bloomberg"
    assert items[1].published_at == "2026-01-15T14:30:00Z"
    assert items[1].link == "https://example.com/nvda-nested"

    assert items[2].title == "Semiconductor index pulls back on macro rates"
    assert items[2].publisher == "WSJ"
    assert items[2].link == "https://example.com/nvda-click"


def test_news_fetcher_handles_yfinance_exception_gracefully(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(_symbol: str) -> Any:
        raise RuntimeError("yfinance upstream failure")

    monkeypatch.setattr(news_fetcher.yf, "Ticker", boom)

    items = news_fetcher.fetch_news_headlines("AAPL", "US_EQUITY", max_items=5)
    assert items == []


def test_news_fetcher_crypto_parses_and_handles_timeout() -> None:
    def ok_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params.get("categories") == "BTC"
        return httpx.Response(
            200,
            json={
                "Data": [
                    {
                        "title": "Spot Bitcoin ETF inflows accelerate",
                        "source_info": {"name": "CoinDesk"},
                        "published_on": 1735689600,
                        "url": "https://example.com/btc-etf",
                    }
                ]
            },
        )

    items = news_fetcher.fetch_news_headlines(
        "BTCUSDT",
        "CRYPTO",
        max_items=3,
        transport=httpx.MockTransport(ok_handler),
    )
    assert len(items) == 1
    assert items[0].title == "Spot Bitcoin ETF inflows accelerate"
    assert items[0].publisher == "CoinDesk"

    def timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    empty = news_fetcher.fetch_news_headlines(
        "BTCUSDT",
        "CRYPTO",
        max_items=3,
        transport=httpx.MockTransport(timeout_handler),
    )
    assert empty == []


# ---------------------------------------------------------------------------
# CatalystAgent Tests
# ---------------------------------------------------------------------------


def test_catalyst_agent_missing_api_key_skips_http_and_returns_fallback() -> None:
    called = False

    def fail_if_called(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        raise AssertionError("HTTP transport must not be called when API key is missing")

    agent = CatalystAgent(
        provider="gemini",
        api_key="",
        model="gemini-2.5-flash",
        transport=httpx.MockTransport(fail_if_called),
    )
    report = agent.analyze(SAMPLE_SIGNAL, headlines=[])

    assert called is False
    assert isinstance(report, CatalystReport)
    assert report.symbol == "NVDA"
    assert report.status == "fallback_no_key"
    assert report.model_used == "gemini-2.5-flash"
    assert 1 <= report.conviction_score <= 5
    assert 1 <= len(report.bull_case) <= 3
    assert 1 <= len(report.bear_case) <= 3
    assert "NO_FRESH_NEWS" in report.risk_flags


def _interactions_response(text: str) -> dict[str, Any]:
    return {
        "id": "int-test-123",
        "steps": [
            {
                "type": "thought",
                "content": [{"type": "text", "text": "Evaluating setup and headlines..."}],
            },
            {
                "type": "model_output",
                "content": [{"type": "text", "text": text}],
            },
        ],
    }


def test_catalyst_agent_gemini_valid_structured_json() -> None:
    captured_payload: dict[str, Any] = {}
    captured_url = ""

    llm_output = {
        "catalyst_summary": "Cloud AI capex expansion supports the EMA20 pullback setup, though rate sensitivity warrants discipline.",
        "bull_case": [
            "Hyperscaler capex revisions confirm sustained GPU demand.",
            "Pullback into EMA20 holds trend structure with RSI near 51.",
        ],
        "bear_case": [
            "Elevated valuation leaves limited cushion if macro yields spike.",
            "Export-control headlines can trigger overnight gap risk.",
        ],
        "invalidation_trigger": "Daily close below 119.50 stop or downward guidance from major cloud buyers.",
        "conviction_score": 4,
        "risk_flags": ["HIGH_VOLATILITY"],
    }

    def gemini_handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_url
        captured_url = str(request.url)
        assert request.headers.get("x-goog-api-key") == "test-key"
        assert request.headers.get("api-revision") == "2026-05-20"
        captured_payload.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json=_interactions_response(json.dumps(llm_output)))

    headlines = [
        NewsHeadline(
            title="Hyperscalers raise AI capex guidance for 2026",
            publisher="Bloomberg",
            published_at="2026-01-15T14:30:00Z",
            link="https://example.com/nvda",
        )
    ]

    agent = CatalystAgent(
        provider="gemini",
        api_key="test-key",
        model="gemini-4-hydrogen",
        transport=httpx.MockTransport(gemini_handler),
    )
    report = agent.analyze(SAMPLE_SIGNAL, headlines=headlines)

    assert captured_url == "https://generativelanguage.googleapis.com/v1beta/interactions"
    assert captured_payload["model"] == "gemini-4-hydrogen"
    assert captured_payload["store"] is False
    assert captured_payload["response_format"]["type"] == "text"
    assert captured_payload["response_format"]["mime_type"] == "application/json"
    assert "schema" in captured_payload["response_format"]
    assert report.status == "ok"
    assert report.symbol == "NVDA"
    assert report.model_used == "gemini-4-hydrogen"
    assert report.conviction_score == 4
    assert len(report.bull_case) == 2
    assert len(report.bear_case) == 2
    assert "119.50" in report.invalidation_trigger
    assert report.risk_flags == ["HIGH_VOLATILITY"]


def test_catalyst_agent_openai_compatible_valid_json() -> None:
    llm_output = {
        "catalyst_summary": "ETF inflow momentum aligns with technical pullback.",
        "bull_case": ["Sustained institutional inflows support spot demand."],
        "bear_case": ["Weekend liquidity pockets can widen stop slippage."],
        "invalidation_trigger": "Break below 119.50 or net ETF outflows across two sessions.",
        "conviction_score": 4,
        "risk_flags": [],
    }

    def openai_handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://mock-llm.local/v1/chat/completions"
        assert request.headers.get("authorization") == "Bearer test-openai-key"
        body = json.loads(request.content.decode("utf-8"))
        assert body["response_format"] == {"type": "json_object"}
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(llm_output),
                        }
                    }
                ]
            },
        )

    agent = CatalystAgent(
        provider="openai_compatible",
        api_key="test-openai-key",
        model="gpt-4o-mini",
        base_url="https://mock-llm.local/v1",
        transport=httpx.MockTransport(openai_handler),
    )
    headlines = [NewsHeadline(title="Spot BTC ETF sees net inflows", publisher="CoinDesk")]
    report = agent.analyze(SAMPLE_SIGNAL, headlines=headlines)

    assert report.status == "ok"
    assert report.model_used == "gpt-4o-mini"
    assert report.conviction_score == 4


def test_catalyst_agent_malformed_json_and_timeout_return_fallback_error() -> None:
    # 1) Malformed JSON text from LLM
    def malformed_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_interactions_response("{not valid json"),
        )

    agent_bad_json = CatalystAgent(
        provider="gemini",
        api_key="test-key",
        model="gemini-2.5-flash",
        transport=httpx.MockTransport(malformed_handler),
    )
    report_bad_json = agent_bad_json.analyze(
        SAMPLE_SIGNAL,
        headlines=[NewsHeadline(title="Sample headline")],
    )
    assert report_bad_json.status == "fallback_error"
    assert report_bad_json.symbol == "NVDA"
    assert 1 <= report_bad_json.conviction_score <= 5

    # 2) HTTP timeout
    def timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("request timed out")

    agent_timeout = CatalystAgent(
        provider="gemini",
        api_key="test-key",
        model="gemini-2.5-flash",
        transport=httpx.MockTransport(timeout_handler),
    )
    report_timeout = agent_timeout.analyze(
        SAMPLE_SIGNAL,
        headlines=[NewsHeadline(title="Sample headline")],
    )
    assert report_timeout.status == "fallback_error"
    assert report_timeout.symbol == "NVDA"

    # 3) Schema violation (conviction_score out of 1..5 range)
    def bad_schema_handler(_request: httpx.Request) -> httpx.Response:
        bad = {
            "catalyst_summary": "Summary",
            "bull_case": ["Bull 1"],
            "bear_case": ["Bear 1"],
            "invalidation_trigger": "Below stop",
            "conviction_score": 9,
            "risk_flags": [],
        }
        return httpx.Response(
            200,
            json=_interactions_response(json.dumps(bad)),
        )

    agent_bad_schema = CatalystAgent(
        provider="gemini",
        api_key="test-key",
        model="gemini-2.5-flash",
        transport=httpx.MockTransport(bad_schema_handler),
    )
    report_bad_schema = agent_bad_schema.analyze(SAMPLE_SIGNAL, headlines=[])
    assert report_bad_schema.status == "fallback_error"
    assert "NO_FRESH_NEWS" in report_bad_schema.risk_flags


def test_catalyst_agent_empty_news_enforces_no_fresh_news_flag() -> None:
    captured_user_text = ""

    # Even if the LLM omits NO_FRESH_NEWS, CatalystAgent must enforce it
    llm_output = {
        "catalyst_summary": "Technical-only pullback setup with no fresh news catalysts.",
        "bull_case": ["Trend alignment remains intact above EMA20 and EMA50."],
        "bear_case": ["Absence of fresh catalyst leaves setup vulnerable to macro drift."],
        "invalidation_trigger": "Close below 119.50 stop loss.",
        "conviction_score": 3,
        "risk_flags": ["HIGH_VOLATILITY"],
    }

    def gemini_handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_user_text
        body = json.loads(request.content.decode("utf-8"))
        captured_user_text = body["input"]
        return httpx.Response(200, json=_interactions_response(json.dumps(llm_output)))

    agent = CatalystAgent(
        provider="gemini",
        api_key="test-key",
        model="gemini-2.5-flash",
        transport=httpx.MockTransport(gemini_handler),
    )
    report = agent.analyze(SAMPLE_SIGNAL, headlines=[])

    assert "NONE AVAILABLE" in captured_user_text
    assert report.status == "ok"
    assert "NO_FRESH_NEWS" in report.risk_flags
    assert "HIGH_VOLATILITY" in report.risk_flags


def test_settings_resolves_gemini_api_key_fallback() -> None:
    cfg = Settings(
        _env_file=None,
        llm_api_key="",
        gemini_api_key="fallback-gemini-secret",
    )
    assert cfg.resolved_llm_api_key == "fallback-gemini-secret"

    agent = CatalystAgent(settings=cfg)
    assert agent.api_key == "fallback-gemini-secret"
    assert agent.provider == "gemini"
    assert agent.model == "gemini-2.5-flash"
    assert agent.timeout_seconds == 65.0


def test_catalyst_agent_aq_key_uses_interactions_api_endpoint() -> None:
    captured_url = ""
    captured_key_header = ""

    llm_output = {
        "catalyst_summary": "Services growth supports EMA pullback setup.",
        "bull_case": ["Record services revenue widens margin profile."],
        "bear_case": ["Hardware upgrade cycle uncertainty remains."],
        "invalidation_trigger": "Close below 219.00 stop loss.",
        "conviction_score": 4,
        "risk_flags": [],
    }

    def interactions_handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_url, captured_key_header
        captured_url = str(request.url)
        captured_key_header = request.headers.get("x-goog-api-key", "")
        assert request.headers.get("api-revision") == "2026-05-20"
        return httpx.Response(200, json=_interactions_response(json.dumps(llm_output)))

    agent = CatalystAgent(
        provider="gemini",
        api_key="AQ.test-ai-studio-key",
        model="gemini-4-hydrogen",
        transport=httpx.MockTransport(interactions_handler),
    )
    report = agent.analyze(
        SAMPLE_SIGNAL,
        headlines=[NewsHeadline(title="Services revenue hits record", publisher="Reuters")],
    )

    assert captured_url == "https://generativelanguage.googleapis.com/v1beta/interactions"
    assert captured_key_header == "AQ.test-ai-studio-key"
    assert report.status == "ok"
    assert report.conviction_score == 4
