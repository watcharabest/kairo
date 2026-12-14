-- Kairo Phase 4: Append-only Paper Trade Ledger & Hard Kill Switch State
-- Strictly scoped to public.kairo_* tables on shared Supabase instance.

CREATE TABLE IF NOT EXISTS public.kairo_paper_ledger (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    trade_id uuid NOT NULL,
    pick_id uuid REFERENCES public.kairo_trade_picks(id) ON DELETE SET NULL,
    symbol text NOT NULL,
    asset_class text NOT NULL,
    event_type text NOT NULL CHECK (
        event_type IN ('OPEN', 'CLOSE_TP', 'CLOSE_SL', 'CLOSE_MANUAL')
    ),
    side text NOT NULL DEFAULT 'LONG' CHECK (side IN ('LONG')),
    quantity double precision NOT NULL CHECK (quantity > 0),
    price double precision NOT NULL CHECK (price > 0),
    realized_pnl double precision,
    note text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_kairo_paper_ledger_trade_id_created_at
    ON public.kairo_paper_ledger (trade_id, created_at ASC);

CREATE INDEX IF NOT EXISTS idx_kairo_paper_ledger_created_at_desc
    ON public.kairo_paper_ledger (created_at DESC);

CREATE TABLE IF NOT EXISTS public.kairo_risk_state (
    id integer PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    starting_equity double precision NOT NULL DEFAULT 10000.0,
    max_drawdown_pct double precision NOT NULL DEFAULT 0.05,
    max_consecutive_losses integer NOT NULL DEFAULT 3,
    kill_switch_active boolean NOT NULL DEFAULT false,
    kill_switch_reason text,
    triggered_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO public.kairo_risk_state (id)
VALUES (1)
ON CONFLICT (id) DO NOTHING;

GRANT SELECT ON public.kairo_paper_ledger, public.kairo_risk_state
    TO anon, authenticated;

ALTER TABLE public.kairo_paper_ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.kairo_risk_state ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'kairo_paper_ledger'
          AND policyname = 'kairo_phase4_anon_select_paper_ledger'
    ) THEN
        CREATE POLICY "kairo_phase4_anon_select_paper_ledger"
            ON public.kairo_paper_ledger FOR SELECT TO anon, authenticated USING (true);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'kairo_risk_state'
          AND policyname = 'kairo_phase4_anon_select_risk_state'
    ) THEN
        CREATE POLICY "kairo_phase4_anon_select_risk_state"
            ON public.kairo_risk_state FOR SELECT TO anon, authenticated USING (true);
    END IF;
END $$;
