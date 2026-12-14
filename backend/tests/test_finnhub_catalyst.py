from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
import pytest

from app.core.config import Settings, get_settings
from app.engine.catalyst import evaluate_earnings_blackout
from app.engine.telemetry import extract_telemetry_event_from_log
from app.main import app
from app.routers import jobs as jobs_module
from app.routers import picks as picks_module
from app.services import finnhub_client, market_data


class _FakeTable:
    def __init__(self, name: str, store: dict[str, list[dict[str, Any]]]) -> None:
        self._name = name
        self._store = store
        self._op = ""
        self._payload: dict[str, Any] | None = None
        self._filters: list[tuple[str, Any]] = []
        self._order_col: str | None = None
        self._order_desc: bool = False
        self._limit: int | None = None

    def select(self, *_args: Any) -> _FakeTable:
        self._op = "select"
        return self

    def insert(self, row: dict[str, Any]) -> _FakeTable:
        self._op = "insert"
        self._payload = dict(row)
        return self

    def update(self, row: dict[str, Any]) -> _FakeTable:
        self._op = "update"
        self._payload = dict(row)
        return self

    def eq(self, col: str, val: Any) -> _FakeTable:
        self._filters.append((col, val))
        return self

    def order(self, col: str, desc: bool = False) -> _FakeTable:
        self._order_col = col
        self._order_desc = desc
        return self

    def limit(self, n: int) -> _FakeTable:
        self._limit = n
        return self

    def execute(self) -> Any:
        rows = self._store.setdefault(self._name, [])
        if self._op == "insert" and self._payload is not None:
            row = dict(self._payload)
            row.setdefault("id", str(uuid4()))
            row.setdefault("created_at", datetime.now(timezone.utc).isoformat())
            rows.append(row)
            return type("_Resp", (), {"data": [row]})()

        if self._op == "update" and self._payload is not None:
            updated: list[dict[str, Any]] = []
            for r in rows:
                if all(r.get(k) == v for k, v in self._filters):
                    r.update(self._payload)
                    updated.append(dict(r))
            return type("_Resp", (), {"data": updated})()

        matched = [
            dict(r)
            for r in rows
            if all(r.get(k) == v for k, v in self._filters)
        ]
        if self._order_col:
            matched.sort(
                key=lambda r: str(r.get(self._order_col) or ""),
                reverse=self._order_desc,
            )
        if self._limit is not None:
            matched = matched[: self._limit]
        return type("_Resp", (), {"data": matched})()


class _FakeDB:
    def __init__(self) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {
            "kairo_risk_state": [
                {
                    "id": 1,
                    "starting_equity": 10000.0,
                    "max_drawdown_pct": 0.05,
                    "max_consecutive_losses": 3,
                    "kill_switch_active": False,
                    "kill_switch_reason": None,
                    "triggered_at": None,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
            ],
            "kairo_paper_ledger": [],
            "kairo_trade_picks": [],
            "kairo_bot_runs": [],
            "kairo_bot_logs": [],
            "kairo_notification_logs": [],
        }

    def table(self, name: str) -> _FakeTable:
        return _FakeTable(name, self.tables)


def _make_bull_benchmark(count: int = 120) -> list[dict[str, Any]]:
    candles: list[dict[str, Any]] = []
    price = 420.0
    for i in range(count):
        price += 1.2
        candles.append(
            {
                "timestamp": f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}T00:00:00+00:00",
                "open": price - 0.5,
                "high": price + 1.0,
                "low": price - 1.0,
                "close": price,
                "volume": 2_000_000.0,
            }
        )
    return candles


# ---------------------------------------------------------------------------
# 1. Pure Earnings Blackout Boundary Tests
# ---------------------------------------------------------------------------


def test_earnings_blackout_boundaries() -> None:
    as_of = date(2026, 12, 14)

    for days_ahead in (0, 3, 5):
        target = as_of + timedelta(days=days_ahead)
        res = evaluate_earnings_blackout(target.isoformat(), as_of_date=as_of, blackout_days=5)
        assert res.is_blackout is True
        assert res.status == "BLACKOUT_BLOCK"
        assert res.days_until_earnings == days_ahead
        assert res.next_earnings_date == target.isoformat()
        assert res.blackout_days == 5
        assert res.formula == "days_until_earnings > 5 (or no upcoming earnings)"

    # 6 days -> CLEAR
    clear_target = as_of + timedelta(days=6)
    res_clear = evaluate_earnings_blackout(clear_target.isoformat(), as_of_date=as_of, blackout_days=5)
    assert res_clear.is_blackout is False
    assert res_clear.status == "CLEAR"
    assert res_clear.days_until_earnings == 6
    assert res_clear.next_earnings_date == clear_target.isoformat()

    # None -> NO_SCHEDULED_EARNINGS
    res_none = evaluate_earnings_blackout(None, as_of_date=as_of, blackout_days=5)
    assert res_none.is_blackout is False
    assert res_none.status == "NO_SCHEDULED_EARNINGS"
    assert res_none.days_until_earnings is None
    assert res_none.next_earnings_date is None

    # Past date -> NO_SCHEDULED_EARNINGS
    past_target = as_of - timedelta(days=2)
    res_past = evaluate_earnings_blackout(past_target.isoformat(), as_of_date=as_of, blackout_days=5)
    assert res_past.is_blackout is False
    assert res_past.status == "NO_SCHEDULED_EARNINGS"
    assert res_past.days_until_earnings is None


# ---------------------------------------------------------------------------
# 2. Finnhub Client Graceful Fallback & TTL Cache Tests
# ---------------------------------------------------------------------------


def test_finnhub_client_graceful_fallback_when_api_key_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    finnhub_client.clear_finnhub_caches()
    monkeypatch.setattr(
        finnhub_client,
        "get_settings",
        lambda: Settings(_env_file=None, finnhub_api_key=""),  # type: ignore[call-arg]
    )

    assert finnhub_client.is_finnhub_configured() is False
    assert finnhub_client.get_us_quote("NVDA") is None
    assert finnhub_client.get_upcoming_earnings("NVDA") is None
    assert finnhub_client.get_company_news("NVDA") == []


def test_finnhub_client_endpoints_caching_and_error_handling() -> None:
    finnhub_client.clear_finnhub_caches()
    call_counts = {"quote": 0, "earnings": 0, "news": 0}
    today = date(2026, 12, 14)

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/quote"):
            call_counts["quote"] += 1
            return httpx.Response(200, json={"c": 141.25, "pc": 139.0})
        if path.endswith("/calendar/earnings"):
            call_counts["earnings"] += 1
            return httpx.Response(
                200,
                json={
                    "earningsCalendar": [
                        {
                            "date": "2026-12-22",
                            "epsEstimate": 0.92,
                            "hour": "amc",
                            "symbol": "NVDA",
                        },
                        {
                            "date": "2026-12-17",
                            "epsEstimate": 0.89,
                            "hour": "bmo",
                            "symbol": "NVDA",
                        },
                    ]
                },
            )
        if path.endswith("/company-news"):
            call_counts["news"] += 1
            return httpx.Response(
                200,
                json=[
                    {
                        "headline": "Old story",
                        "source": "Wire",
                        "datetime": 1700000000,
                        "url": "https://example.com/old",
                    },
                    {
                        "headline": "Newest AI chip demand update",
                        "source": "Reuters",
                        "datetime": 1765700000,
                        "url": "https://example.com/new",
                    },
                ],
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(_mock_handler)
    token = "test-finnhub-token"

    # Quote + TTL cache hit
    assert finnhub_client.get_us_quote("NVDA", api_key=token, transport=transport) == 141.25
    assert finnhub_client.get_us_quote("NVDA", api_key=token, transport=transport) == 141.25
    assert call_counts["quote"] == 1

    # Upcoming earnings selects nearest upcoming date + TTL cache hit
    earnings = finnhub_client.get_upcoming_earnings(
        "NVDA", lookahead_days=14, api_key=token, as_of_date=today, transport=transport
    )
    assert earnings == {
        "symbol": "NVDA",
        "date": "2026-12-17",
        "hour": "bmo",
        "eps_estimate": 0.89,
    }
    _ = finnhub_client.get_upcoming_earnings(
        "NVDA", lookahead_days=14, api_key=token, as_of_date=today, transport=transport
    )
    assert call_counts["earnings"] == 1

    # Company news sorted newest-first + TTL cache hit
    news = finnhub_client.get_company_news(
        "NVDA", lookback_days=7, limit=3, api_key=token, as_of_date=today, transport=transport
    )
    assert len(news) == 2
    assert news[0]["headline"] == "Newest AI chip demand update"
    assert news[0]["source"] == "Reuters"
    assert news[0]["datetime_utc"] is not None
    assert news[0]["url"] == "https://example.com/new"
    _ = finnhub_client.get_company_news(
        "NVDA", lookback_days=7, limit=3, api_key=token, as_of_date=today, transport=transport
    )
    assert call_counts["news"] == 1

    # Rate-limit 429 returns None/[] cleanly without raising
    finnhub_client.clear_finnhub_caches()
    rate_limited = httpx.MockTransport(lambda _req: httpx.Response(429, text="rate limited"))
    assert finnhub_client.get_us_quote("AAPL", api_key=token, transport=rate_limited) is None
    assert finnhub_client.get_upcoming_earnings("AAPL", api_key=token, transport=rate_limited) is None
    assert finnhub_client.get_company_news("AAPL", api_key=token, transport=rate_limited) == []


# ---------------------------------------------------------------------------
# 3. Live US Quotes Primary (Finnhub) + Fallback (yfinance) in Batch Pricing
# ---------------------------------------------------------------------------


def test_fetch_latest_prices_batch_finnhub_primary_and_yfinance_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    market_data.clear_price_cache()
    finnhub_client.clear_finnhub_caches()

    monkeypatch.setattr(market_data, "is_finnhub_configured", lambda: True)

    def _fake_finnhub_quote(symbol: str, **_kwargs: Any) -> float | None:
        if symbol == "NVDA":
            return 135.50
        return None  # Force fallback for MSFT

    yfinance_called_for: list[tuple[str, str]] = []

    def _fake_fetch_latest_price(symbol: str, asset_class: str, **_kwargs: Any) -> float | None:
        yfinance_called_for.append((symbol, asset_class))
        if symbol == "MSFT":
            return 442.10
        if symbol == "BTCUSDT" and asset_class == "CRYPTO":
            return 95200.0
        return None

    monkeypatch.setattr(market_data, "get_us_quote", _fake_finnhub_quote)
    monkeypatch.setattr(market_data, "fetch_latest_price", _fake_fetch_latest_price)

    prices = market_data.fetch_latest_prices_batch(
        [("NVDA", "US"), ("MSFT", "US"), ("BTCUSDT", "CRYPTO")],
        ttl_seconds=0.0,
    )

    assert prices[("NVDA", "US")] == 135.50
    assert prices[("MSFT", "US")] == 442.10
    assert prices[("BTCUSDT", "CRYPTO")] == 95200.0
    # NVDA used Finnhub directly (never called yfinance); MSFT fell back; BTCUSDT stayed on Binance path
    assert ("NVDA", "US") not in yfinance_called_for
    assert ("MSFT", "US") in yfinance_called_for
    assert ("BTCUSDT", "CRYPTO") in yfinance_called_for


# ---------------------------------------------------------------------------
# 4. 06 Catalyst Earnings Blackout REJECT Telemetry in /jobs/scan
# ---------------------------------------------------------------------------


def test_scan_catalyst_emits_reject_and_skips_pick_on_earnings_blackout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_db = _FakeDB()
    valid_candles = jobs_module._generate_uptrend_pullback_candles(
        130.0, step_pct=0.005, pullback_bars=4
    )
    upcoming_blackout_date = (datetime.now(timezone.utc).date() + timedelta(days=2)).isoformat()

    monkeypatch.setattr(jobs_module, "get_supabase_admin", lambda: fake_db)
    monkeypatch.setattr(jobs_module, "fetch_benchmark_candles", lambda _m: _make_bull_benchmark())
    monkeypatch.setattr(jobs_module, "fetch_us_candles", lambda _sym: valid_candles)
    monkeypatch.setattr(jobs_module, "fetch_news_headlines", lambda _s, _m, max_items=5: [])
    monkeypatch.setattr(
        jobs_module,
        "fetch_latest_price",
        lambda _s, _m: float(valid_candles[-1]["close"]),
    )
    monkeypatch.setattr(jobs_module, "is_finnhub_configured", lambda: True)
    monkeypatch.setattr(
        jobs_module,
        "get_upcoming_earnings",
        lambda _sym, lookahead_days=14: {
            "symbol": "NVDA",
            "date": upcoming_blackout_date,
            "hour": "amc",
            "eps_estimate": 0.95,
        },
    )
    monkeypatch.setattr(
        jobs_module,
        "get_company_news",
        lambda _sym, lookback_days=7, limit=3: [
            {
                "headline": "NVDA earnings preview ahead of report",
                "source": "Reuters",
                "datetime_utc": "2026-12-14T10:00:00+00:00",
                "url": "https://example.com/nvda",
            }
        ],
    )

    client = TestClient(app)
    cron_secret = get_settings().cron_secret
    headers = {"X-Cron-Secret": cron_secret} if cron_secret else {}

    resp = client.post(
        "/jobs/scan",
        json={"market": "US", "demo_mode": False, "symbols": ["NVDA"]},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["picks_created"] == 0
    assert body["picks"] == []
    assert fake_db.tables["kairo_trade_picks"] == []

    events = [
        ev
        for row in fake_db.tables["kairo_bot_logs"]
        if (ev := extract_telemetry_event_from_log(row)) is not None
    ]
    blackout_events = [
        ev
        for ev in events
        if ev.agent_id == "catalyst"
        and ev.ticker == "NVDA"
        and ev.formula == "days_until_earnings > 5 (or no upcoming earnings)"
    ]
    assert len(blackout_events) == 1
    ev = blackout_events[0]
    assert ev.state == "REJECT"
    assert ev.metrics["days_until_earnings"] == 2
    assert ev.metrics["next_earnings_date"] == upcoming_blackout_date
    assert ev.metrics["news_count"] == 1
    assert ev.metrics["finnhub_enabled"] is True


# ---------------------------------------------------------------------------
# 5. GET /api/picks Returns Clean catalyst_context
# ---------------------------------------------------------------------------


def test_get_picks_returns_catalyst_context_from_trace_and_finnhub(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_db = _FakeDB()
    fake_db.tables["kairo_trade_picks"].extend(
        [
            {
                "id": "pick-with-stored-catalyst",
                "symbol": "NVDA",
                "market": "US",
                "strategy_name": "EMA20/50 Pullback",
                "win_prob": 70.0,
                "entry_low": 130.0,
                "entry_high": 132.0,
                "stop_loss": 125.0,
                "target_price": 148.0,
                "rr_ratio": 2.5,
                "status": "approved",
                "created_at": "2026-12-14T12:00:00+00:00",
                "catalyst_report": {
                    "status": "ok",
                    "calculation_trace": {
                        "catalyst": {
                            "next_earnings_date": "2026-12-28",
                            "days_until_earnings": 14,
                            "earnings_status": "CLEAR",
                            "is_earnings_blackout": False,
                            "news_headlines": [
                                {
                                    "headline": "NVDA expands data center supply",
                                    "source": "Bloomberg",
                                    "datetime_utc": "2026-12-14T08:00:00+00:00",
                                    "url": "https://example.com/1",
                                }
                            ],
                            "data_source": "finnhub",
                        }
                    },
                },
            },
            {
                "id": "pick-legacy-us-enrich",
                "symbol": "AAPL",
                "market": "US",
                "strategy_name": "EMA20/50 Pullback",
                "win_prob": 66.0,
                "entry_low": 225.0,
                "entry_high": 228.0,
                "stop_loss": 219.0,
                "target_price": 246.0,
                "rr_ratio": 2.4,
                "status": "pending",
                "created_at": "2026-12-14T11:00:00+00:00",
            },
            {
                "id": "pick-crypto-fallback",
                "symbol": "BTCUSDT",
                "market": "CRYPTO",
                "strategy_name": "EMA20/50 Pullback",
                "win_prob": 68.0,
                "entry_low": 94000.0,
                "entry_high": 95000.0,
                "stop_loss": 91000.0,
                "target_price": 103000.0,
                "rr_ratio": 2.5,
                "status": "pending",
                "created_at": "2026-12-14T10:00:00+00:00",
            },
        ]
    )

    far_earnings_date = (datetime.now(timezone.utc).date() + timedelta(days=10)).isoformat()
    monkeypatch.setattr(picks_module, "get_supabase_admin", lambda: fake_db)
    monkeypatch.setattr(
        picks_module,
        "fetch_latest_prices_batch",
        lambda _keys, **_kw: {
            ("NVDA", "US"): 131.0,
            ("AAPL", "US"): 226.5,
            ("BTCUSDT", "CRYPTO"): 94500.0,
        },
    )
    monkeypatch.setattr(picks_module, "is_finnhub_configured", lambda: True)
    monkeypatch.setattr(
        picks_module,
        "get_upcoming_earnings",
        lambda _sym, lookahead_days=14: {
            "symbol": "AAPL",
            "date": far_earnings_date,
            "hour": "amc",
            "eps_estimate": 2.1,
        },
    )
    monkeypatch.setattr(
        picks_module,
        "get_company_news",
        lambda _sym, lookback_days=7, limit=3: [
            {
                "headline": "Apple launches next-gen silicon",
                "source": "CNBC",
                "datetime_utc": "2026-12-14T09:00:00+00:00",
                "url": "https://example.com/aapl",
            }
        ],
    )

    client = TestClient(app)
    resp = client.get("/api/picks")
    assert resp.status_code == 200
    by_id = {p["id"]: p for p in resp.json()["picks"]}

    # Stored calculation_trace["catalyst"]
    nvda_ctx = by_id["pick-with-stored-catalyst"]["catalyst_context"]
    assert nvda_ctx["next_earnings_date"] == "2026-12-28"
    assert nvda_ctx["days_until_earnings"] == 14
    assert nvda_ctx["is_earnings_blackout"] is False
    assert nvda_ctx["data_source"] == "finnhub"
    assert len(nvda_ctx["news_headlines"]) == 1
    assert nvda_ctx["news_headlines"][0]["headline"] == "NVDA expands data center supply"

    # Legacy US pick opportunistically enriched from cached Finnhub
    aapl_ctx = by_id["pick-legacy-us-enrich"]["catalyst_context"]
    assert aapl_ctx["next_earnings_date"] == far_earnings_date
    assert aapl_ctx["days_until_earnings"] == 10
    assert aapl_ctx["is_earnings_blackout"] is False
    assert aapl_ctx["data_source"] == "finnhub"
    assert len(aapl_ctx["news_headlines"]) == 1
    assert aapl_ctx["news_headlines"][0]["source"] == "CNBC"

    # Crypto pick uses fallback cleanly
    btc_ctx = by_id["pick-crypto-fallback"]["catalyst_context"]
    assert btc_ctx == {
        "next_earnings_date": None,
        "days_until_earnings": None,
        "is_earnings_blackout": False,
        "news_headlines": [],
        "data_source": "fallback",
    }
