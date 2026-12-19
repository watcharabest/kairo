from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings, parse_cors_origins
from app.main import app
from app.routers import cron as cron_router


def test_health_endpoint_returns_200() -> None:
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"


def test_default_llm_timeout_is_65() -> None:
    cfg = Settings(_env_file=None)  # type: ignore[call-arg]
    assert cfg.llm_timeout_seconds == 65.0


def test_parse_cors_origins_single_and_multiple() -> None:
    assert parse_cors_origins("http://localhost:3000") == ["http://localhost:3000"]
    assert parse_cors_origins(
        " https://kairo.vercel.app/ , http://localhost:3000 , , * , https://kairo.vercel.app "
    ) == ["https://kairo.vercel.app", "http://localhost:3000"]
    assert parse_cors_origins("*") == ["http://localhost:3000"]
    assert parse_cors_origins("") == ["http://localhost:3000"]


def test_cron_scan_rejects_missing_or_wrong_secret(monkeypatch: Any) -> None:
    called: list[Any] = []
    monkeypatch.setattr(
        cron_router,
        "run_market_scan",
        lambda req: called.append(req) or {"status": "ok"},
    )
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, cron_secret="top-secret-123"  # type: ignore[call-arg]
    )
    try:
        client = TestClient(app)
        resp_missing = client.post("/api/cron/scan", json={"market": "US"})
        assert resp_missing.status_code == 401

        resp_wrong = client.post(
            "/api/cron/scan",
            headers={"X-CRON-SECRET": "wrong-secret"},
            json={"market": "US"},
        )
        assert resp_wrong.status_code == 401
        assert called == []
    finally:
        app.dependency_overrides.pop(get_settings, None)


def test_cron_scan_rejects_when_cron_secret_unconfigured(monkeypatch: Any) -> None:
    called: list[Any] = []
    monkeypatch.setattr(
        cron_router,
        "run_market_scan",
        lambda req: called.append(req) or {"status": "ok"},
    )
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, cron_secret=""  # type: ignore[call-arg]
    )
    try:
        client = TestClient(app)
        resp = client.post(
            "/api/cron/scan",
            headers={"X-CRON-SECRET": "anything"},
            json={"market": "US"},
        )
        assert resp.status_code == 401
        assert called == []
    finally:
        app.dependency_overrides.pop(get_settings, None)


def test_cron_scan_succeeds_with_valid_secret(monkeypatch: Any) -> None:
    calls: list[tuple[str, bool]] = []

    def _fake_scan(req: Any) -> dict[str, Any]:
        calls.append((req.market, req.demo_mode))
        return {"status": "ok", "market": req.market, "picks_created": 0}

    monkeypatch.setattr(cron_router, "run_market_scan", _fake_scan)
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, cron_secret="top-secret-123"  # type: ignore[call-arg]
    )
    try:
        client = TestClient(app)
        resp_single = client.post(
            "/api/cron/scan",
            headers={"X-CRON-SECRET": "top-secret-123"},
            json={"market": "US", "dry_run": True},
        )
        assert resp_single.status_code == 200
        body_single = resp_single.json()
        assert body_single["status"] == "ok"
        assert body_single["market"] == "US"
        assert body_single["dry_run"] is True
        assert "US" in body_single["results"]

        resp_all = client.post(
            "/api/cron/scan",
            headers={"X-CRON-SECRET": "top-secret-123"},
        )
        assert resp_all.status_code == 200
        body_all = resp_all.json()
        assert body_all["market"] == "US"
        assert set(body_all["results"].keys()) == {"US"}

        resp_crypto = client.post(
            "/api/cron/scan",
            headers={"X-CRON-SECRET": "top-secret-123"},
            json={"market": "CRYPTO"},
        )
        assert resp_crypto.status_code == 410
        assert calls == [("US", True), ("US", False)]
    finally:
        app.dependency_overrides.pop(get_settings, None)
