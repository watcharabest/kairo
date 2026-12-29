-- Kairo v1.2.0 (OB-13): Support US Desk lifecycle notification audit rows in kairo_notification_logs.
-- Idempotent migration: relaxes pick_id NOT NULL and adds nullable position_id + event_type columns.

ALTER TABLE public.kairo_notification_logs
    ALTER COLUMN pick_id DROP NOT NULL;

ALTER TABLE public.kairo_notification_logs
    ADD COLUMN IF NOT EXISTS position_id uuid REFERENCES public.kairo_us_desk_positions(id) ON DELETE SET NULL;

ALTER TABLE public.kairo_notification_logs
    ADD COLUMN IF NOT EXISTS event_type text;

ALTER TABLE public.kairo_notification_logs
    DROP CONSTRAINT IF EXISTS kairo_notification_logs_status_check;

ALTER TABLE public.kairo_notification_logs
    ADD CONSTRAINT kairo_notification_logs_status_check CHECK (
        status IN (
            'sent',
            'failed',
            'dry_run',
            'skipped_gap',
            'skipped_invalidated_gap',
            'skipped_cash_regime'
        )
    );

CREATE INDEX IF NOT EXISTS idx_kairo_notification_logs_position_id_sent_at
    ON public.kairo_notification_logs (position_id, sent_at DESC);
