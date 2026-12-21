-- Kairo v0.9.4: R5 Calm Pullback Ranker & 09 Earnings Shield (K=5 TD) Telemetry
-- Strictly scoped to public.kairo_us_desk_scans; zero impact on V0_BASELINE / kairo_paper_ledger.

ALTER TABLE public.kairo_us_desk_scans
    ADD COLUMN IF NOT EXISTS ranker_code text NOT NULL DEFAULT 'R5_CALM_PULLBACK_COMPOSITE',
    ADD COLUMN IF NOT EXISTS earnings_shield_enabled boolean NOT NULL DEFAULT true,
    ADD COLUMN IF NOT EXISTS earnings_shield_window_td integer NOT NULL DEFAULT 5,
    ADD COLUMN IF NOT EXISTS earnings_shield_source text NOT NULL DEFAULT 'none',
    ADD COLUMN IF NOT EXISTS earnings_shield_blocked_count integer NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS earnings_shield_blocked jsonb NOT NULL DEFAULT '[]'::jsonb;
