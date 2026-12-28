-- Kairo v1.0.0 Prep (OB-07 Story 4): Free GitHub Actions Enrichment Snapshots
-- Strictly idempotent. Author locally for review before applying to live Supabase.
-- Zero impact on locked public.kairo_paper_ledger or V0_BASELINE tables.

CREATE TABLE IF NOT EXISTS public.kairo_enrichment_snapshots (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    as_of_date date NOT NULL,
    symbol text NOT NULL,
    source_tier text NOT NULL DEFAULT 'gha_enrichment',
    ohlcv_provider text NOT NULL DEFAULT 'none',
    macro_context jsonb NOT NULL DEFAULT '{}'::jsonb,
    edgar_catalysts jsonb NOT NULL DEFAULT '{}'::jsonb,
    time_machine_mc jsonb NOT NULL DEFAULT '{}'::jsonb,
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_kairo_enrichment_snapshots_date_symbol
    ON public.kairo_enrichment_snapshots (as_of_date, symbol);

CREATE INDEX IF NOT EXISTS idx_kairo_enrichment_snapshots_symbol_date
    ON public.kairo_enrichment_snapshots (symbol, as_of_date DESC);

GRANT SELECT ON public.kairo_enrichment_snapshots TO anon, authenticated;

ALTER TABLE public.kairo_enrichment_snapshots ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'kairo_enrichment_snapshots'
          AND policyname = 'kairo_v100_anon_select_enrichment_snapshots'
    ) THEN
        CREATE POLICY "kairo_v100_anon_select_enrichment_snapshots"
            ON public.kairo_enrichment_snapshots FOR SELECT TO anon, authenticated USING (true);
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_publication_tables
        WHERE pubname = 'supabase_realtime'
          AND schemaname = 'public'
          AND tablename = 'kairo_enrichment_snapshots'
    ) THEN
        ALTER PUBLICATION supabase_realtime ADD TABLE public.kairo_enrichment_snapshots;
    END IF;
END $$;
