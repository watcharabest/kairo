-- Kairo Phase 3.3: Expand kairo_notification_logs.status CHECK constraint
-- to support dry_run and skipped_invalidated_gap audit records.

ALTER TABLE public.kairo_notification_logs
    DROP CONSTRAINT IF EXISTS kairo_notification_logs_status_check;

ALTER TABLE public.kairo_notification_logs
    ADD CONSTRAINT kairo_notification_logs_status_check CHECK (
        status IN ('sent', 'failed', 'dry_run', 'skipped_gap', 'skipped_invalidated_gap')
    );
