from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _block_unmocked_yfinance_in_unit_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent unit tests from making live Yahoo Finance downloads during /jobs/scan."""
    import app.routers.jobs as jobs_module
    import app.services.us_desk_service as us_desk_service

    monkeypatch.setattr(
        us_desk_service,
        "_download_us_desk_chunk",
        lambda chunk, **_kwargs: {},
    )
    monkeypatch.setattr(
        jobs_module,
        "fetch_haa_etf_closes",
        lambda **_kwargs: ({}, "2026-12-28"),
    )
    monkeypatch.setattr(
        jobs_module,
        "fetch_us_desk_earnings_map",
        lambda symbols, **_kwargs: ({}, "test_mock"),
    )
