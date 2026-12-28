from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(_ROOT_ENV), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    frontend_origin: str = "http://127.0.0.1:3000"
    frontend_url: str = ""
    cors_origins: str = "http://localhost:3000,https://kairo-delta-khaki.vercel.app"

    @property
    def resolved_frontend_url(self) -> str:
        return (
            self.frontend_url or self.frontend_origin or "http://127.0.0.1:3000"
        ).rstrip("/")

    @property
    def resolved_cors_origins(self) -> list[str]:
        origins = parse_cors_origins(self.cors_origins)
        for extra in (self.frontend_url, self.frontend_origin):
            cleaned = extra.strip().rstrip("/")
            if cleaned and cleaned != "*" and cleaned not in origins:
                origins.append(cleaned)
        return origins or ["http://localhost:3000"]

    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_service_role_key: str = ""

    cron_secret: str = ""

    line_channel_access_token: str = ""
    line_channel_secret: str = ""
    line_target_user_id: str = ""

    # Phase 3: LLM Catalyst Agent
    llm_provider: str = "gemini"
    llm_api_key: str = ""
    gemini_api_key: str = ""
    llm_model: str = "gemini-2.5-flash"
    llm_timeout_seconds: float = 65.0
    llm_base_url: str = ""

    # Phase 3: Market-Open Gap Guardrail
    gap_max_chase_pct: float = 0.02
    gap_min_effective_rr: float = 1.5

    # Phase 8: Finnhub Free API (Earnings Blackout, News & Live US Quotes)
    finnhub_api_key: str = ""

    # Phase 9B: Watchlist Overrides & Supabase Storage Model Cache
    us_watchlist: str = ""
    crypto_watchlist: str = ""
    kairo_model_cache_ttl_hours: float = 168.0
    kairo_model_cache_bucket: str = "kairo-models"

    # Phase 9C (v0.4.1): Execution Mode & Position Sizing
    execution_mode: str = "PAPER"
    live_broker_enabled: bool = False
    default_risk_pct: float = 0.01
    max_position_pct: float = 0.20

    # Phase 10 (v0.5.0): Dynamic Universe Screener (Sub-Agent 01-A)
    enable_dynamic_universe: bool = True
    dynamic_universe_cache_ttl_minutes: float = 60.0
    dynamic_us_top_n: int = 30
    dynamic_crypto_top_n: int = 25
    dynamic_min_shortlist_threshold: int = 5

    # Phase 10 (v0.5.0): 2-Tier Gemini Model Router
    gemini_tier1_models: str = "gemini-3.5-flash-lite,gemini-3.1-flash-lite"
    gemini_tier2_models: str = "gemini-4-hydrogen,gemini-3.8-flash,gemini-3.6-flash"
    gemini_request_timeout_sec: float = 25.0
    gemini_tier1_daily_budget: int = 900
    gemini_tier2_daily_budget: int = 55
    gemini_tier2_per_model_rpm_cap: int = 4
    gemini_tier2_per_model_daily_cap: int = 18
    gemini_cooldown_seconds: float = 60.0

    # Phase 10 (v0.5.0): Agent #07 Investment Committee
    enable_investment_committee: bool = True
    committee_max_evals_per_scan: int = 5
    committee_reduce_size_multiplier: float = 0.5

    # Phase 10 (v0.5.0): Agent #08 Chief Risk & Coach (CRO) + Reflective Memory
    enable_cro_guard: bool = True
    cro_max_portfolio_heat_pct: float = 3.5
    cro_min_viable_risk_pct: float = 0.25
    cro_correlation_threshold: float = 0.75
    cro_max_correlated_positions: int = 2
    enable_reflective_memory: bool = True
    reflective_memory_max_lessons: int = 5

    # Phase 10 (v0.5.0): Bear Short Playbook & Crypto Funding Filter
    enable_bear_short_playbook: bool = True
    bear_short_risk_multiplier: float = 0.5
    enable_crypto_funding_filter: bool = True
    crypto_funding_crowded_long_threshold: float = 0.0005
    crypto_funding_crowded_short_threshold: float = -0.0005

    # Hotfix v0.7.1: Sniper Watch Auto-Expiry TTL
    sniper_watch_ttl_hours: float = 72.0

    # v0.8.0 (Wave 1): Shadow Ledger & 2-Stage Mistake Forensics
    enable_shadow_ledger: bool = True
    enable_shadow_core_entries: bool = False  # v0.9.5: Frozen (DEGRADED); open positions settle naturally
    enable_shadow_lab: bool = True
    shadow_virtual_equity: float = 10000.0
    shadow_core_max_open: int = 6
    shadow_lab_risk_pct: float = 0.005
    shadow_lab_max_open: int = 8
    shadow_lab_max_new_per_scan: int = 2
    post_mortem_llm_daily_cap: int = 10
    post_mortem_llm_per_scan_cap: int = 3
    post_mortem_llm_timeout_sec: float = 12.0

    # v0.9.0 - v0.10.0: US-Only Spot LONG Conviction Desk & U2_EXPANDED_ATR2 Universe
    enable_crypto_market: bool = False
    enable_us_conviction_desk: bool = True
    us_desk_universe_mode: str = "U2_EXPANDED_ATR2"
    us_desk_default_slot_usd: float = 184.0
    us_desk_risk_cap_pct: float = 0.06
    us_desk_time_stop_trading_days: int = 25
    us_desk_min_share_price: float = 10.0
    us_desk_min_adv50_usd: float = 5_000_000.0
    us_desk_min_atr_pct: float = 2.0
    us_desk_chunk_size: int = 80
    us_desk_earnings_shield_top_n: int = 25
    enable_cash_radar_preview: bool = True
    us_desk_cash_radar_top_n: int = 5
    us_desk_max_chase_warn_pct: float = 0.03
    enable_us_desk_earnings_shield: bool = True
    us_desk_earnings_shield_trading_days: int = 5

    # v1.0.0 (OB-09): Orthogonal HAA_Top2_PosFilter Sleeve
    enable_haa_orthogonal_sleeve: bool = True
    haa_fcd_annual_rate: float = 0.045
    haa_rt_fee_rate: float = 0.00421

    # v1.1.0 (OB-11): Living Minds Office Persona Routing (Flash Lite ONLY)
    gemini_office_models: str = "gemini-3.5-flash-lite,gemini-3.1-flash-lite"
    office_llm_min_interval_sec: float = 4.6

    @property
    def resolved_execution_mode(self) -> str:
        return (self.execution_mode or "PAPER").upper().strip() or "PAPER"

    @property
    def FINNHUB_API_KEY(self) -> str:
        return self.finnhub_api_key.strip()

    @property
    def resolved_llm_api_key(self) -> str:
        return (self.llm_api_key or self.gemini_api_key).strip()

    @property
    def resolved_gemini_tier1_models(self) -> list[str]:
        return _parse_model_list(
            self.gemini_tier1_models,
            fallback=["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"],
        )

    @property
    def resolved_gemini_tier2_models(self) -> list[str]:
        return _parse_model_list(
            self.gemini_tier2_models,
            fallback=["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.6-flash"],
        )

    @property
    def resolved_gemini_office_models(self) -> list[str]:
        """Strictly allow Flash Lite models only; strip 20-RPD / non-lite models."""
        candidates = _parse_model_list(
            self.gemini_office_models,
            fallback=["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"],
        )
        blocked_tokens = ("hydrogen", "helium", "3.8", "3.6", "pro")
        safe = [
            m for m in candidates
            if "flash-lite" in m.lower() and not any(tok in m.lower() for tok in blocked_tokens)
        ]
        return safe or ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]


def _parse_model_list(raw: str | None, *, fallback: list[str]) -> list[str]:
    if not raw:
        return list(fallback)
    seen: list[str] = []
    for item in raw.split(","):
        cleaned = item.strip()
        if cleaned and cleaned not in seen:
            seen.append(cleaned)
    return seen or list(fallback)


def parse_cors_origins(raw: str | None) -> list[str]:
    """Parse comma-separated CORS_ORIGINS, stripping blanks and rejecting wildcard '*'."""
    if not raw:
        return ["http://localhost:3000"]
    seen: list[str] = []
    for item in raw.split(","):
        cleaned = item.strip().rstrip("/")
        if cleaned and cleaned != "*" and cleaned not in seen:
            seen.append(cleaned)
    return seen or ["http://localhost:3000"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
