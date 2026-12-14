-- Kairo Phase 4: Additive ML Meta-Labeling confidence columns
-- Strictly scoped to public.kairo_trade_picks (shared Supabase safety).

ALTER TABLE public.kairo_trade_picks
    ADD COLUMN IF NOT EXISTS meta_prob double precision,
    ADD COLUMN IF NOT EXISTS meta_tier text;
