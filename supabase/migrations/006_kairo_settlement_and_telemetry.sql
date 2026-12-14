-- Kairo Phase 6A.2: Paper Ledger Auto-Settlement Columns & 6-Agent Telemetry Index
-- Strictly scoped to public.kairo_* tables on shared Supabase instance.
-- Fully idempotent (ADD COLUMN IF NOT EXISTS / CREATE INDEX IF NOT EXISTS).

ALTER TABLE public.kairo_paper_ledger
    ADD COLUMN IF NOT EXISTS stop_loss double precision,
    ADD COLUMN IF NOT EXISTS target_price double precision,
    ADD COLUMN IF NOT EXISTS exit_reason text,
    ADD COLUMN IF NOT EXISTS realized_pnl_pct double precision,
    ADD COLUMN IF NOT EXISTS realized_r double precision,
    ADD COLUMN IF NOT EXISTS closed_at timestamptz;

CREATE INDEX IF NOT EXISTS idx_kairo_bot_logs_agent_id_created_at
    ON public.kairo_bot_logs ((meta->>'agent_id'), created_at DESC);
