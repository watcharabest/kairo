-- Kairo Phase 10 (v0.5.0): Agent #08 Reflective Memory Table
-- Strictly scoped to public.kairo_* tables on shared Supabase instance.
-- Fully idempotent (IF NOT EXISTS / DO $$).

CREATE TABLE IF NOT EXISTS public.kairo_agent_memory (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    trade_id text,
    symbol text NOT NULL,
    asset_class text NOT NULL CHECK (asset_class IN ('US', 'CRYPTO')),
    strategy text NOT NULL,
    regime text,
    outcome text NOT NULL,
    pnl_r numeric,
    pnl_usd numeric,
    mistake_category text NOT NULL DEFAULT 'NONE',
    lesson_summary text NOT NULL,
    tags jsonb NOT NULL DEFAULT '[]'::jsonb,
    model_used text
);

CREATE INDEX IF NOT EXISTS idx_kairo_agent_memory_created_at
    ON public.kairo_agent_memory (created_at DESC);

CREATE INDEX IF NOT EXISTS idx_kairo_agent_memory_symbol_created
    ON public.kairo_agent_memory (symbol, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_kairo_agent_memory_strategy_created
    ON public.kairo_agent_memory (strategy, created_at DESC);

GRANT SELECT ON public.kairo_agent_memory
    TO anon, authenticated;

ALTER TABLE public.kairo_agent_memory ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'kairo_agent_memory'
          AND policyname = 'kairo_phase10_anon_select_agent_memory'
    ) THEN
        CREATE POLICY "kairo_phase10_anon_select_agent_memory"
            ON public.kairo_agent_memory FOR SELECT TO anon, authenticated USING (true);
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_publication_tables
        WHERE pubname = 'supabase_realtime'
          AND schemaname = 'public'
          AND tablename = 'kairo_agent_memory'
    ) THEN
        ALTER PUBLICATION supabase_realtime ADD TABLE public.kairo_agent_memory;
    END IF;
END $$;
