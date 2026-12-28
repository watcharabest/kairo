-- Kairo v1.0.0 (OB-09): Append-Only Hash-Chained Audit Ledger & HAA_Top2_PosFilter Sleeve Snapshots
-- Strictly idempotent. Author locally for review before applying to live Supabase.
-- Zero impact on locked public.kairo_paper_ledger, V0_BASELINE, or SPY 2-State + R5 tables.

CREATE TABLE IF NOT EXISTS public.kairo_audit_ledger (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    seq_no bigserial UNIQUE NOT NULL,
    stream_key text NOT NULL DEFAULT 'kairo_v100',
    event_type text NOT NULL,
    sleeve_code text NOT NULL,
    symbol text,
    actor text NOT NULL DEFAULT 'system',
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    prev_hash text NOT NULL,
    entry_hash text NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_kairo_audit_ledger_stream_seq
    ON public.kairo_audit_ledger (stream_key, seq_no DESC);

CREATE INDEX IF NOT EXISTS idx_kairo_audit_ledger_sleeve_created
    ON public.kairo_audit_ledger (sleeve_code, created_at DESC);

CREATE OR REPLACE FUNCTION public.kairo_audit_ledger_prevent_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'kairo_audit_ledger is append-only; UPDATE and DELETE are forbidden';
END;
$$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_trigger
        WHERE tgname = 'trg_kairo_audit_ledger_immutable'
          AND tgrelid = 'public.kairo_audit_ledger'::regclass
    ) THEN
        CREATE TRIGGER trg_kairo_audit_ledger_immutable
            BEFORE UPDATE OR DELETE ON public.kairo_audit_ledger
            FOR EACH ROW
            EXECUTE FUNCTION public.kairo_audit_ledger_prevent_mutation();
    END IF;
END $$;

GRANT SELECT ON public.kairo_audit_ledger TO anon, authenticated;

ALTER TABLE public.kairo_audit_ledger ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'kairo_audit_ledger'
          AND policyname = 'kairo_v100_anon_select_audit_ledger'
    ) THEN
        CREATE POLICY "kairo_v100_anon_select_audit_ledger"
            ON public.kairo_audit_ledger FOR SELECT TO anon, authenticated USING (true);
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_publication_tables
        WHERE pubname = 'supabase_realtime'
          AND schemaname = 'public'
          AND tablename = 'kairo_audit_ledger'
    ) THEN
        ALTER PUBLICATION supabase_realtime ADD TABLE public.kairo_audit_ledger;
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS public.kairo_haa_sleeve_snapshots (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    as_of_date date NOT NULL,
    sleeve_code text NOT NULL DEFAULT 'HAA_Top2_PosFilter',
    is_month_end_rebalance boolean NOT NULL DEFAULT false,
    canary_symbol text NOT NULL DEFAULT 'TIP',
    canary_score_13612u double precision,
    canary_risk_on boolean NOT NULL DEFAULT false,
    etf_scores jsonb NOT NULL DEFAULT '{}'::jsonb,
    target_weights jsonb NOT NULL DEFAULT '{}'::jsonb,
    fcd_cash_weight double precision NOT NULL DEFAULT 1.0,
    fcd_annual_rate double precision NOT NULL DEFAULT 0.045,
    rt_fee_rate double precision NOT NULL DEFAULT 0.00421,
    rationale text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_kairo_haa_sleeve_snapshots_date_code
    ON public.kairo_haa_sleeve_snapshots (as_of_date, sleeve_code);

CREATE INDEX IF NOT EXISTS idx_kairo_haa_sleeve_snapshots_as_of
    ON public.kairo_haa_sleeve_snapshots (as_of_date DESC);

GRANT SELECT ON public.kairo_haa_sleeve_snapshots TO anon, authenticated;

ALTER TABLE public.kairo_haa_sleeve_snapshots ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'kairo_haa_sleeve_snapshots'
          AND policyname = 'kairo_v100_anon_select_haa_sleeve_snapshots'
    ) THEN
        CREATE POLICY "kairo_v100_anon_select_haa_sleeve_snapshots"
            ON public.kairo_haa_sleeve_snapshots FOR SELECT TO anon, authenticated USING (true);
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_publication_tables
        WHERE pubname = 'supabase_realtime'
          AND schemaname = 'public'
          AND tablename = 'kairo_haa_sleeve_snapshots'
    ) THEN
        ALTER PUBLICATION supabase_realtime ADD TABLE public.kairo_haa_sleeve_snapshots;
    END IF;
END $$;
