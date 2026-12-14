-- Kairo Phase 1 Core Schema (prefixed kairo_* for zero collision on shared Supabase)

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- 1. Bot execution runs (US Stocks / Crypto)
CREATE TABLE IF NOT EXISTS public.kairo_bot_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    market text NOT NULL CHECK (market IN ('US', 'CRYPTO')),
    status text NOT NULL CHECK (status IN ('running', 'completed', 'failed')),
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);

CREATE INDEX IF NOT EXISTS idx_kairo_bot_runs_market_started_at
    ON public.kairo_bot_runs (market, started_at DESC);

-- 2. Structured real-time bot logs
CREATE TABLE IF NOT EXISTS public.kairo_bot_logs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES public.kairo_bot_runs(id) ON DELETE CASCADE,
    level text NOT NULL CHECK (level IN ('INFO', 'WARN', 'ERROR')),
    stage text NOT NULL,
    message text NOT NULL,
    meta jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_kairo_bot_logs_run_id_created_at
    ON public.kairo_bot_logs (run_id, created_at DESC);

-- 3. Rule-based trade picks & approval workflow
CREATE TABLE IF NOT EXISTS public.kairo_trade_picks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid REFERENCES public.kairo_bot_runs(id) ON DELETE SET NULL,
    symbol text NOT NULL,
    market text NOT NULL CHECK (market IN ('US', 'CRYPTO')),
    strategy_name text NOT NULL,
    win_prob numeric(5,2) NOT NULL,
    entry_low numeric NOT NULL,
    entry_high numeric NOT NULL,
    stop_loss numeric NOT NULL,
    target_price numeric NOT NULL,
    rr_ratio numeric(5,2) NOT NULL,
    catalyst_summary text NOT NULL DEFAULT '',
    status text NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'approved', 'alerted', 'skipped_gap', 'rejected')
    ),
    approved_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_kairo_trade_picks_status_market_created_at
    ON public.kairo_trade_picks (status, market, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_kairo_trade_picks_run_id
    ON public.kairo_trade_picks (run_id);

-- 4. Outbound notification audit trail
CREATE TABLE IF NOT EXISTS public.kairo_notification_logs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    pick_id uuid NOT NULL REFERENCES public.kairo_trade_picks(id) ON DELETE CASCADE,
    channel text NOT NULL DEFAULT 'LINE',
    payload jsonb NOT NULL,
    status text NOT NULL CHECK (status IN ('sent', 'failed', 'skipped_gap')),
    error_message text,
    sent_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_kairo_notification_logs_pick_id_sent_at
    ON public.kairo_notification_logs (pick_id, sent_at DESC);

-- Phase 1 dev read access for Next.js browser client & Realtime subscriptions
GRANT SELECT ON public.kairo_bot_runs, public.kairo_bot_logs, public.kairo_trade_picks, public.kairo_notification_logs
    TO anon, authenticated;

ALTER TABLE public.kairo_bot_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.kairo_bot_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.kairo_trade_picks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.kairo_notification_logs ENABLE ROW LEVEL SECURITY;

CREATE POLICY "kairo_phase1_anon_select_bot_runs"
    ON public.kairo_bot_runs FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY "kairo_phase1_anon_select_bot_logs"
    ON public.kairo_bot_logs FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY "kairo_phase1_anon_select_trade_picks"
    ON public.kairo_trade_picks FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY "kairo_phase1_anon_select_notification_logs"
    ON public.kairo_notification_logs FOR SELECT TO anon, authenticated USING (true);

-- Enable Supabase Realtime on kairo_bot_logs and kairo_trade_picks
ALTER PUBLICATION supabase_realtime ADD TABLE kairo_bot_logs, kairo_trade_picks;
