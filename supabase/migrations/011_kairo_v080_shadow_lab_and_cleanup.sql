-- Kairo v0.8.0 (Wave 1): Shadow Ledger, Mistake Forensics & Schema Cleanup
-- Strictly scoped to public.kairo_* tables on shared Supabase instance.
-- Fully idempotent (IF NOT EXISTS / ADD COLUMN IF NOT EXISTS / DO $$ blocks).

-- ---------------------------------------------------------------------------
-- 1. kairo_proximity_radar: allow EMA_PULLBACK_SHORT directly, add side/distance_atr/miss_reason
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    constraint_name text;
BEGIN
    SELECT con.conname INTO constraint_name
    FROM pg_constraint con
    JOIN pg_class rel ON rel.oid = con.conrelid
    JOIN pg_namespace nsp ON nsp.oid = rel.relnamespace
    WHERE nsp.nspname = 'public'
      AND rel.relname = 'kairo_proximity_radar'
      AND con.contype = 'c'
      AND pg_get_constraintdef(con.oid) ILIKE '%strategy%';

    IF constraint_name IS NOT NULL THEN
        EXECUTE format('ALTER TABLE public.kairo_proximity_radar DROP CONSTRAINT %I', constraint_name);
    END IF;

    ALTER TABLE public.kairo_proximity_radar
        ADD CONSTRAINT kairo_proximity_radar_strategy_check
        CHECK (strategy IN ('EMA_PULLBACK', 'EMA_PULLBACK_SHORT', 'VOLATILITY_SQUEEZE'));
END $$;

ALTER TABLE public.kairo_proximity_radar
    ADD COLUMN IF NOT EXISTS side text NOT NULL DEFAULT 'LONG',
    ADD COLUMN IF NOT EXISTS distance_atr double precision,
    ADD COLUMN IF NOT EXISTS miss_reason text;

DO $$
DECLARE
    constraint_name text;
BEGIN
    SELECT con.conname INTO constraint_name
    FROM pg_constraint con
    JOIN pg_class rel ON rel.oid = con.conrelid
    JOIN pg_namespace nsp ON nsp.oid = rel.relnamespace
    WHERE nsp.nspname = 'public'
      AND rel.relname = 'kairo_proximity_radar'
      AND con.contype = 'c'
      AND pg_get_constraintdef(con.oid) ILIKE '%side%';

    IF constraint_name IS NOT NULL THEN
        EXECUTE format('ALTER TABLE public.kairo_proximity_radar DROP CONSTRAINT %I', constraint_name);
    END IF;

    ALTER TABLE public.kairo_proximity_radar
        ADD CONSTRAINT kairo_proximity_radar_side_check
        CHECK (side IN ('LONG', 'SHORT'));
END $$;

-- ---------------------------------------------------------------------------
-- 2. kairo_paper_ledger: allow LONG & SHORT sides + forensics columns
-- ---------------------------------------------------------------------------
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
      AND pg_get_constraintdef(con.oid) ILIKE '%side%';

    IF constraint_name IS NOT NULL THEN
        EXECUTE format('ALTER TABLE public.kairo_paper_ledger DROP CONSTRAINT %I', constraint_name);
    END IF;

    ALTER TABLE public.kairo_paper_ledger
        ADD CONSTRAINT kairo_paper_ledger_side_check
        CHECK (side IN ('LONG', 'SHORT'));
END $$;

ALTER TABLE public.kairo_paper_ledger
    ADD COLUMN IF NOT EXISTS entry_context jsonb NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS mfe_r numeric,
    ADD COLUMN IF NOT EXISTS mae_r numeric,
    ADD COLUMN IF NOT EXISTS hold_hours numeric;

-- ---------------------------------------------------------------------------
-- 3. kairo_trade_picks: allow committee_rejected & cro_rejected statuses
-- ---------------------------------------------------------------------------
ALTER TABLE public.kairo_trade_picks
    DROP CONSTRAINT IF EXISTS kairo_trade_picks_status_check;

ALTER TABLE public.kairo_trade_picks
    ADD CONSTRAINT kairo_trade_picks_status_check CHECK (
        status IN (
            'pending',
            'approved',
            'alerted',
            'skipped_gap',
            'rejected',
            'invalidated',
            'committee_rejected',
            'cro_rejected',
            'archived',
            'expired'
        )
    );

-- ---------------------------------------------------------------------------
-- 4. public.kairo_shadow_ledger: physically isolated SHADOW_CORE & SHADOW_LAB
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.kairo_shadow_ledger (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    trade_id uuid NOT NULL,
    run_id uuid REFERENCES public.kairo_bot_runs(id) ON DELETE SET NULL,
    pick_id uuid REFERENCES public.kairo_trade_picks(id) ON DELETE SET NULL,
    tier text NOT NULL CHECK (tier IN ('SHADOW_CORE', 'SHADOW_LAB')),
    sleeve_code text NOT NULL,
    symbol text NOT NULL,
    asset_class text NOT NULL CHECK (asset_class IN ('US', 'CRYPTO')),
    event_type text NOT NULL CHECK (
        event_type IN ('OPEN', 'CLOSE_TP', 'CLOSE_SL', 'CLOSE_TIME_STOP', 'CLOSE_MANUAL')
    ),
    side text NOT NULL DEFAULT 'LONG' CHECK (side IN ('LONG', 'SHORT')),
    quantity double precision NOT NULL CHECK (quantity > 0),
    price double precision NOT NULL CHECK (price > 0),
    stop_loss double precision,
    initial_stop_loss double precision,
    target_price double precision,
    breakeven_armed boolean NOT NULL DEFAULT false,
    realized_pnl double precision,
    realized_pnl_pct double precision,
    realized_r double precision,
    entry_fee_usd numeric DEFAULT 0,
    exit_fee_usd numeric DEFAULT 0,
    slippage_usd numeric DEFAULT 0,
    mfe_r numeric,
    mae_r numeric,
    hold_hours numeric,
    exit_reason text,
    entry_context jsonb NOT NULL DEFAULT '{}'::jsonb,
    note text,
    closed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_kairo_shadow_ledger_tier_created
    ON public.kairo_shadow_ledger (tier, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_kairo_shadow_ledger_trade_created
    ON public.kairo_shadow_ledger (trade_id, created_at ASC);

CREATE INDEX IF NOT EXISTS idx_kairo_shadow_ledger_tier_sleeve_event
    ON public.kairo_shadow_ledger (tier, sleeve_code, event_type);

GRANT SELECT ON public.kairo_shadow_ledger
    TO anon, authenticated;

ALTER TABLE public.kairo_shadow_ledger ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'kairo_shadow_ledger'
          AND policyname = 'kairo_v080_anon_select_shadow_ledger'
    ) THEN
        CREATE POLICY "kairo_v080_anon_select_shadow_ledger"
            ON public.kairo_shadow_ledger FOR SELECT TO anon, authenticated USING (true);
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_publication_tables
        WHERE pubname = 'supabase_realtime'
          AND schemaname = 'public'
          AND tablename = 'kairo_shadow_ledger'
    ) THEN
        ALTER PUBLICATION supabase_realtime ADD TABLE public.kairo_shadow_ledger;
    END IF;
END $$;

-- ---------------------------------------------------------------------------
-- 5. public.kairo_agent_memory: extend for multi-tier forensics & mistake taxonomy
-- ---------------------------------------------------------------------------
ALTER TABLE public.kairo_agent_memory
    ADD COLUMN IF NOT EXISTS ledger_tier text NOT NULL DEFAULT 'OPERATOR',
    ADD COLUMN IF NOT EXISTS sleeve_code text,
    ADD COLUMN IF NOT EXISTS rule_source text NOT NULL DEFAULT 'DETERMINISTIC',
    ADD COLUMN IF NOT EXISTS mfe_r numeric,
    ADD COLUMN IF NOT EXISTS mae_r numeric,
    ADD COLUMN IF NOT EXISTS hold_hours numeric,
    ADD COLUMN IF NOT EXISTS forensics jsonb NOT NULL DEFAULT '{}'::jsonb;

DO $$
DECLARE
    constraint_name text;
BEGIN
    SELECT con.conname INTO constraint_name
    FROM pg_constraint con
    JOIN pg_class rel ON rel.oid = con.conrelid
    JOIN pg_namespace nsp ON nsp.oid = rel.relnamespace
    WHERE nsp.nspname = 'public'
      AND rel.relname = 'kairo_agent_memory'
      AND con.contype = 'c'
      AND pg_get_constraintdef(con.oid) ILIKE '%ledger_tier%';

    IF constraint_name IS NOT NULL THEN
        EXECUTE format('ALTER TABLE public.kairo_agent_memory DROP CONSTRAINT %I', constraint_name);
    END IF;

    ALTER TABLE public.kairo_agent_memory
        ADD CONSTRAINT kairo_agent_memory_ledger_tier_check
        CHECK (ledger_tier IN ('OPERATOR', 'SHADOW_CORE', 'SHADOW_LAB'));
END $$;

DO $$
DECLARE
    constraint_name text;
BEGIN
    SELECT con.conname INTO constraint_name
    FROM pg_constraint con
    JOIN pg_class rel ON rel.oid = con.conrelid
    JOIN pg_namespace nsp ON nsp.oid = rel.relnamespace
    WHERE nsp.nspname = 'public'
      AND rel.relname = 'kairo_agent_memory'
      AND con.contype = 'c'
      AND pg_get_constraintdef(con.oid) ILIKE '%rule_source%';

    IF constraint_name IS NOT NULL THEN
        EXECUTE format('ALTER TABLE public.kairo_agent_memory DROP CONSTRAINT %I', constraint_name);
    END IF;

    ALTER TABLE public.kairo_agent_memory
        ADD CONSTRAINT kairo_agent_memory_rule_source_check
        CHECK (rule_source IN ('DETERMINISTIC', 'LLM_TIER1'));
END $$;

CREATE INDEX IF NOT EXISTS idx_kairo_agent_memory_tier_created
    ON public.kairo_agent_memory (ledger_tier, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_kairo_agent_memory_category_created
    ON public.kairo_agent_memory (mistake_category, created_at DESC);
