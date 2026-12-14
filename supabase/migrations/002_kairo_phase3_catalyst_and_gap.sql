-- Kairo Phase 3: Additive Catalyst Report & Market-Open Gap Guardrail columns
-- Strictly scoped to public.kairo_trade_picks (shared Supabase project safety).

ALTER TABLE public.kairo_trade_picks
    ADD COLUMN IF NOT EXISTS catalyst_report jsonb,
    ADD COLUMN IF NOT EXISTS gap_status text,
    ADD COLUMN IF NOT EXISTS gap_pct double precision,
    ADD COLUMN IF NOT EXISTS live_price_at_check double precision,
    ADD COLUMN IF NOT EXISTS effective_rr double precision;
