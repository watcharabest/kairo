-- Kairo Phase 9B: Live Proximity Radar Snapshot & Strategy Column
-- Strictly scoped to public.kairo_* tables on shared Supabase instance.
-- Fully idempotent (IF NOT EXISTS / ON CONFLICT DO NOTHING).

CREATE TABLE IF NOT EXISTS public.kairo_proximity_radar (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    patrol_run_id uuid REFERENCES public.kairo_bot_runs(id) ON DELETE SET NULL,
    symbol text NOT NULL,
    market text NOT NULL CHECK (market IN ('US', 'CRYPTO')),
    strategy text NOT NULL CHECK (strategy IN ('EMA_PULLBACK', 'VOLATILITY_SQUEEZE')),
    current_price double precision NOT NULL,
    entry_zone_low double precision NOT NULL,
    entry_zone_high double precision NOT NULL,
    trigger_price double precision NOT NULL,
    distance_pct double precision NOT NULL,
    proximity_score double precision NOT NULL,
    regime_aligned boolean NOT NULL DEFAULT true,
    status text NOT NULL CHECK (status IN ('AT_ZONE', 'APPROACHING', 'WATCHING')),
    updated_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_kairo_proximity_radar_updated_at
    ON public.kairo_proximity_radar (updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_kairo_proximity_radar_market_score
    ON public.kairo_proximity_radar (market, proximity_score DESC);

ALTER TABLE public.kairo_trade_picks
    ADD COLUMN IF NOT EXISTS strategy text;

GRANT SELECT ON public.kairo_proximity_radar
    TO anon, authenticated;

ALTER TABLE public.kairo_proximity_radar ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'kairo_proximity_radar'
          AND policyname = 'kairo_phase9b_anon_select_proximity_radar'
    ) THEN
        CREATE POLICY "kairo_phase9b_anon_select_proximity_radar"
            ON public.kairo_proximity_radar FOR SELECT TO anon, authenticated USING (true);
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_publication_tables
        WHERE pubname = 'supabase_realtime'
          AND schemaname = 'public'
          AND tablename = 'kairo_proximity_radar'
    ) THEN
        ALTER PUBLICATION supabase_realtime ADD TABLE public.kairo_proximity_radar;
    END IF;
END $$;
