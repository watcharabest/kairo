-- Kairo v0.4.1 (Phase 9C): Execution Cost, Active Trade Management & Strategy Edge Columns
-- Strictly scoped to public.kairo_* tables on shared Supabase instance.
-- Fully idempotent (ADD COLUMN IF NOT EXISTS / CREATE INDEX IF NOT EXISTS).

ALTER TABLE public.kairo_paper_ledger
    ADD COLUMN IF NOT EXISTS entry_fee_usd numeric DEFAULT 0,
    ADD COLUMN IF NOT EXISTS exit_fee_usd numeric DEFAULT 0,
    ADD COLUMN IF NOT EXISTS slippage_usd numeric DEFAULT 0,
    ADD COLUMN IF NOT EXISTS initial_stop_loss numeric,
    ADD COLUMN IF NOT EXISTS breakeven_armed boolean DEFAULT false,
    ADD COLUMN IF NOT EXISTS strategy_name text DEFAULT 'EMA_PULLBACK',
    ADD COLUMN IF NOT EXISTS ml_prob numeric;

DO $$
DECLARE
    constraint_name text;
BEGIN
    SELECT con.conname INTO constraint_name
    FROM pg_constraint con
    JOIN pg_class rel ON rel.oid = con.conrelid
    JOIN pg_namespace nsp ON nsp.oid = rel.relnamespace
    WHERE nsp.nspname = 'public'
      AND rel.relname = 'kairo_paper_ledger'
      AND con.contype = 'c'
      AND pg_get_constraintdef(con.oid) ILIKE '%event_type%';

    IF constraint_name IS NOT NULL THEN
        EXECUTE format('ALTER TABLE public.kairo_paper_ledger DROP CONSTRAINT %I', constraint_name);
    END IF;

    ALTER TABLE public.kairo_paper_ledger
        ADD CONSTRAINT kairo_paper_ledger_event_type_check
        CHECK (event_type IN ('OPEN', 'CLOSE_TP', 'CLOSE_SL', 'CLOSE_MANUAL', 'CLOSE_TIME_STOP'));
END $$;

CREATE INDEX IF NOT EXISTS idx_kairo_paper_ledger_strategy_event
    ON public.kairo_paper_ledger (strategy_name, event_type, created_at DESC);
