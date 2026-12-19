-- Kairo v0.9.0 Wave 2a: US-Only Spot LONG Conviction Desk & Crypto Sunset
-- Strictly scoped to public.kairo_* tables on shared Supabase instance.
-- Fully idempotent (IF NOT EXISTS / DO $$ / WHERE NOT EXISTS guards).
-- Do NOT apply automatically; review locally before applying to live Supabase.

-- ---------------------------------------------------------------------------
-- 1. public.kairo_us_desk_scans: Daily ACTIVE/CASH regime & scan snapshots
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.kairo_us_desk_scans (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid REFERENCES public.kairo_bot_runs(id) ON DELETE SET NULL,
    scan_date date NOT NULL,
    sleeve_code text NOT NULL DEFAULT 'US_DESK_U1_US_TREND_CONT',
    desk_status text NOT NULL CHECK (desk_status IN ('ACTIVE', 'CASH')),
    cash_gate_reason text NOT NULL,
    spy_close double precision,
    spy_ema20 double precision,
    spy_ema30 double precision,
    spy_ema90 double precision,
    spy_roc20 double precision,
    macro_regime_score double precision NOT NULL DEFAULT 0,
    universe_count integer NOT NULL DEFAULT 0,
    eligible_count integer NOT NULL DEFAULT 0,
    candidates_count integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_kairo_us_desk_scans_date_created
    ON public.kairo_us_desk_scans (scan_date DESC, created_at DESC);

-- ---------------------------------------------------------------------------
-- 2. public.kairo_us_desk_candidates: Ranked US Spot LONG candidates (1..N)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.kairo_us_desk_candidates (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    scan_id uuid NOT NULL REFERENCES public.kairo_us_desk_scans(id) ON DELETE CASCADE,
    scan_date date NOT NULL,
    sleeve_code text NOT NULL DEFAULT 'US_DESK_U1_US_TREND_CONT',
    rank integer NOT NULL CHECK (rank >= 1),
    symbol text NOT NULL,
    close_price double precision NOT NULL CHECK (close_price >= 6.67),
    atr14 double precision NOT NULL CHECK (atr14 > 0),
    atr_pct double precision NOT NULL,
    rsi14 double precision NOT NULL,
    vol_ratio double precision NOT NULL,
    rs_60 double precision NOT NULL,
    planned_entry double precision NOT NULL,
    planned_sl double precision NOT NULL,
    planned_tp double precision NOT NULL,
    stop_dist_pct double precision NOT NULL,
    conviction_score double precision NOT NULL,
    macro_regime_score double precision NOT NULL,
    stock_volume_score double precision NOT NULL,
    tie_breaker_score double precision NOT NULL,
    suggested_notional_usd double precision NOT NULL,
    suggested_shares double precision NOT NULL,
    suggested_risk_usd double precision NOT NULL,
    indicators jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_kairo_us_desk_candidates_scan_rank
    ON public.kairo_us_desk_candidates (scan_id, rank);

CREATE UNIQUE INDEX IF NOT EXISTS uq_kairo_us_desk_candidates_scan_symbol
    ON public.kairo_us_desk_candidates (scan_id, symbol);

CREATE INDEX IF NOT EXISTS idx_kairo_us_desk_candidates_date_rank
    ON public.kairo_us_desk_candidates (scan_date DESC, rank ASC);

-- ---------------------------------------------------------------------------
-- 3. public.kairo_us_desk_positions: Strict 1-slot operator conviction desk
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.kairo_us_desk_positions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    candidate_id uuid REFERENCES public.kairo_us_desk_candidates(id) ON DELETE SET NULL,
    sleeve_code text NOT NULL DEFAULT 'US_DESK_U1_US_TREND_CONT',
    symbol text NOT NULL,
    status text NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'EXIT_SIGNALED', 'CLOSED')),
    signal_close_price double precision NOT NULL,
    actual_entry_price double precision NOT NULL CHECK (actual_entry_price > 0),
    entry_gap_pct double precision NOT NULL DEFAULT 0,
    chase_warning boolean NOT NULL DEFAULT false,
    atr14_at_entry double precision NOT NULL CHECK (atr14_at_entry > 0),
    stop_loss double precision NOT NULL CHECK (stop_loss > 0),
    target_price double precision NOT NULL CHECK (target_price > 0),
    notional_usd double precision NOT NULL CHECK (notional_usd > 0),
    shares double precision NOT NULL CHECK (shares > 0),
    entry_date date NOT NULL,
    time_stop_date date NOT NULL,
    time_stop_trading_days integer NOT NULL DEFAULT 25,
    exit_signal_reason text CHECK (exit_signal_reason IN ('TP_HIT', 'SL_HIT', 'TIME_STOP_25TD')),
    exit_signal_price double precision,
    exit_signal_at timestamptz,
    exit_alert_sent_at timestamptz,
    exit_alert_status text,
    exit_alert_error text,
    actual_exit_price double precision,
    actual_exit_date date,
    used_free_quota_leg boolean NOT NULL DEFAULT false,
    dime_fee_usd double precision,
    realized_pnl_usd double precision,
    realized_pnl_pct double precision,
    realized_r double precision,
    close_reason text,
    note text,
    opened_at timestamptz NOT NULL DEFAULT now(),
    closed_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- DB-level enforcement of strict 1-slot rule (max 1 OPEN or EXIT_SIGNALED position)
CREATE UNIQUE INDEX IF NOT EXISTS uq_kairo_us_desk_single_active_slot
    ON public.kairo_us_desk_positions ((true))
    WHERE status IN ('OPEN', 'EXIT_SIGNALED');

CREATE INDEX IF NOT EXISTS idx_kairo_us_desk_positions_status_opened
    ON public.kairo_us_desk_positions (status, opened_at DESC);

-- ---------------------------------------------------------------------------
-- 4. RLS & Supabase Realtime (Read-only for anon/authenticated frontend)
-- ---------------------------------------------------------------------------
GRANT SELECT ON public.kairo_us_desk_scans, public.kairo_us_desk_candidates, public.kairo_us_desk_positions
    TO anon, authenticated;

ALTER TABLE public.kairo_us_desk_scans ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.kairo_us_desk_candidates ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.kairo_us_desk_positions ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'kairo_us_desk_scans'
          AND policyname = 'kairo_v090_anon_select_us_desk_scans'
    ) THEN
        CREATE POLICY "kairo_v090_anon_select_us_desk_scans"
            ON public.kairo_us_desk_scans FOR SELECT TO anon, authenticated USING (true);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'kairo_us_desk_candidates'
          AND policyname = 'kairo_v090_anon_select_us_desk_candidates'
    ) THEN
        CREATE POLICY "kairo_v090_anon_select_us_desk_candidates"
            ON public.kairo_us_desk_candidates FOR SELECT TO anon, authenticated USING (true);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'kairo_us_desk_positions'
          AND policyname = 'kairo_v090_anon_select_us_desk_positions'
    ) THEN
        CREATE POLICY "kairo_v090_anon_select_us_desk_positions"
            ON public.kairo_us_desk_positions FOR SELECT TO anon, authenticated USING (true);
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_publication_tables
        WHERE pubname = 'supabase_realtime'
          AND schemaname = 'public'
          AND tablename = 'kairo_us_desk_scans'
    ) THEN
        ALTER PUBLICATION supabase_realtime ADD TABLE public.kairo_us_desk_scans;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_publication_tables
        WHERE pubname = 'supabase_realtime'
          AND schemaname = 'public'
          AND tablename = 'kairo_us_desk_candidates'
    ) THEN
        ALTER PUBLICATION supabase_realtime ADD TABLE public.kairo_us_desk_candidates;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_publication_tables
        WHERE pubname = 'supabase_realtime'
          AND schemaname = 'public'
          AND tablename = 'kairo_us_desk_positions'
    ) THEN
        ALTER PUBLICATION supabase_realtime ADD TABLE public.kairo_us_desk_positions;
    END IF;
END $$;

-- ---------------------------------------------------------------------------
-- 5. Idempotent Crypto Sunset Cleanup (preserves historical audit records)
-- ---------------------------------------------------------------------------
-- Close any still-OPEN CRYPTO rows in kairo_shadow_ledger so Zombie Guard stops
-- fetching Binance candles while keeping full historical audit trail intact.
INSERT INTO public.kairo_shadow_ledger (
    trade_id,
    run_id,
    pick_id,
    tier,
    sleeve_code,
    symbol,
    asset_class,
    event_type,
    side,
    quantity,
    price,
    stop_loss,
    initial_stop_loss,
    target_price,
    breakeven_armed,
    realized_pnl,
    realized_pnl_pct,
    realized_r,
    entry_fee_usd,
    exit_fee_usd,
    slippage_usd,
    exit_reason,
    entry_context,
    note,
    closed_at
)
SELECT
    o.trade_id,
    o.run_id,
    o.pick_id,
    o.tier,
    o.sleeve_code,
    o.symbol,
    o.asset_class,
    'CLOSE_MANUAL',
    o.side,
    o.quantity,
    o.price,
    o.stop_loss,
    o.initial_stop_loss,
    o.target_price,
    o.breakeven_armed,
    0,
    0,
    0,
    COALESCE(o.entry_fee_usd, 0),
    0,
    0,
    'CRYPTO_DECOMMISSIONED',
    COALESCE(o.entry_context, '{}'::jsonb),
    'Closed by v0.9.0 Crypto decommission (audit history preserved)',
    now()
FROM public.kairo_shadow_ledger o
WHERE o.asset_class = 'CRYPTO'
  AND o.event_type = 'OPEN'
  AND NOT EXISTS (
      SELECT 1
      FROM public.kairo_shadow_ledger c
      WHERE c.trade_id = o.trade_id
        AND c.event_type IN ('CLOSE_TP', 'CLOSE_SL', 'CLOSE_TIME_STOP', 'CLOSE_MANUAL')
  );

-- Close any still-OPEN CRYPTO rows in kairo_paper_ledger (zero audit loss).
INSERT INTO public.kairo_paper_ledger (
    trade_id,
    pick_id,
    symbol,
    asset_class,
    event_type,
    side,
    quantity,
    price,
    realized_pnl,
    note
)
SELECT
    o.trade_id,
    o.pick_id,
    o.symbol,
    o.asset_class,
    'CLOSE_MANUAL',
    o.side,
    o.quantity,
    o.price,
    0,
    'Closed by v0.9.0 Crypto decommission (audit history preserved)'
FROM public.kairo_paper_ledger o
WHERE o.asset_class = 'CRYPTO'
  AND o.event_type = 'OPEN'
  AND NOT EXISTS (
      SELECT 1
      FROM public.kairo_paper_ledger c
      WHERE c.trade_id = o.trade_id
        AND c.event_type IN ('CLOSE_TP', 'CLOSE_SL', 'CLOSE_TIME_STOP', 'CLOSE_MANUAL')
  );

-- Clear stale CRYPTO rows from Proximity Radar
DELETE FROM public.kairo_proximity_radar
WHERE market = 'CRYPTO';

-- Archive any pending/approved CRYPTO trade picks so Sniper Watch ignores them
UPDATE public.kairo_trade_picks
SET status = 'archived'
WHERE market = 'CRYPTO'
  AND status IN ('pending', 'approved');
