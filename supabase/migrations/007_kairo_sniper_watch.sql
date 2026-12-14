-- Kairo Phase 7.1: Sniper Watch Tracking Columns & Extended Pick Statuses
-- Strictly scoped to public.kairo_* tables on shared Supabase instance.
-- Fully idempotent (ADD COLUMN IF NOT EXISTS / DROP CONSTRAINT IF EXISTS / CREATE INDEX IF NOT EXISTS).

ALTER TABLE public.kairo_trade_picks
    ADD COLUMN IF NOT EXISTS entry_alert_sent_at timestamptz,
    ADD COLUMN IF NOT EXISTS invalidated_at timestamptz,
    ADD COLUMN IF NOT EXISTS last_watched_price double precision,
    ADD COLUMN IF NOT EXISTS last_watched_at timestamptz;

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
            'archived',
            'expired'
        )
    );

CREATE INDEX IF NOT EXISTS idx_kairo_trade_picks_approved_watch
    ON public.kairo_trade_picks (created_at DESC)
    WHERE status = 'approved';
