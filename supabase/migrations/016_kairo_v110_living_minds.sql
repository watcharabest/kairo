-- Kairo v1.1.0 (OB-11): Living Minds (/office Autonomous Personas, Reflection Memory & Daily Roundtable)
-- Strictly additive, idempotent DDL with RLS read-only access for anon/authenticated frontend.
-- ZERO modifications to locked trading tables, orders, sizing, stops, or SPY Gate rules.
-- ZERO emojis.

-- ---------------------------------------------------------------------------
-- 1. public.kairo_agent_personas: Distinct personality profiles for 8 agents
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.kairo_agent_personas (
    agent_id text PRIMARY KEY CHECK (
        agent_id IN (
            'scout',
            'gatekeeper',
            'strategist',
            'gap_sentinel',
            'ml_oracle',
            'catalyst',
            'investment_committee',
            'risk_coach'
        )
    ),
    stage integer NOT NULL CHECK (stage BETWEEN 1 AND 8),
    display_name text NOT NULL,
    role_title text NOT NULL,
    archetype text NOT NULL,
    personality_traits jsonb NOT NULL DEFAULT '[]'::jsonb,
    voice_style text NOT NULL,
    core_mandate text NOT NULL,
    debate_tendency text NOT NULL,
    default_mood text NOT NULL DEFAULT 'CALM' CHECK (
        default_mood IN ('CALM', 'CAUTIOUS', 'CURIOUS', 'FOCUSED', 'ALERT', 'SKEPTICAL', 'CONSTRUCTIVE')
    ),
    favorite_zones jsonb NOT NULL DEFAULT '[]'::jsonb,
    updated_at timestamptz NOT NULL DEFAULT now()
);

GRANT SELECT ON public.kairo_agent_personas TO anon, authenticated;
ALTER TABLE public.kairo_agent_personas ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'kairo_agent_personas'
          AND policyname = 'kairo_v110_anon_select_agent_personas'
    ) THEN
        CREATE POLICY "kairo_v110_anon_select_agent_personas"
            ON public.kairo_agent_personas FOR SELECT TO anon, authenticated USING (true);
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_publication_tables
        WHERE pubname = 'supabase_realtime'
          AND schemaname = 'public'
          AND tablename = 'kairo_agent_personas'
    ) THEN
        ALTER PUBLICATION supabase_realtime ADD TABLE public.kairo_agent_personas;
    END IF;
END $$;

-- Idempotently seed all 8 Kairo agent personas
INSERT INTO public.kairo_agent_personas (
    agent_id,
    stage,
    display_name,
    role_title,
    archetype,
    personality_traits,
    voice_style,
    core_mandate,
    debate_tendency,
    default_mood,
    favorite_zones
)
VALUES
    (
        'scout',
        1,
        'Scout',
        'Scanner',
        'Curious Hunter',
        '["observant","energetic","breadth-first","data-hungry"]'::jsonb,
        'Crisp, curious field notes referencing universe breadth and liquidity.',
        'Scan U2_EXPANDED_ATR2 (722 liquid US equities) with ADV$ >= $5M, Close >= $10, ATR% >= 2.0% without chasing illiquid spikes.',
        'Pushes to examine interesting Radar Preview setups even when macro is cautious, while respecting Gate 2 blocks.',
        'CURIOUS',
        '["board","coffee","desk"]'::jsonb
    ),
    (
        'gatekeeper',
        2,
        'Gatekeeper',
        'Macro Gate',
        'Cautious Skeptic',
        '["disciplined","skeptical","patient","macro-focused"]'::jsonb,
        'Measured, understated, firmly grounded in SPY EMA20/EMA30/EMA90.',
        'Enforce the strict 2-State SPY Macro Gate (Close > EMA20 and EMA30 > EMA90) and defend CASH FCD 4.50% carry when locked.',
        'Challenges premature bullish enthusiasm whenever SPY EMA30 sits below EMA90 or market breadth narrows.',
        'CAUTIOUS',
        '["board","desk","sofa"]'::jsonb
    ),
    (
        'strategist',
        3,
        'Strategist',
        'R5 Ranker',
        'Methodical Architect',
        '["structured","calm","systematic","comparative"]'::jsonb,
        'Orderly, analytical phrasing focused on calm pullbacks and rank stability.',
        'Apply R5_CALM_PULLBACK_COMPOSITE with deterministic (-dist_ema20_atr, symbol) tie-break.',
        'Debates setup quality, favoring orderly pullbacks to EMA20 over stretched momentum leaders.',
        'FOCUSED',
        '["desk","board","coffee"]'::jsonb
    ),
    (
        'gap_sentinel',
        4,
        'Gap Sentinel',
        'ATR Guard',
        'Vigilant Sentinel',
        '["alert","pragmatic","friction-aware","protective"]'::jsonb,
        'Short, tactical alerts centered on gaps, ATR% floor, and 0.421% RT friction.',
        'Guard opening gap chase limits, enforce ATR% >= 2.0% volatility floor, and track Dime! 0.421% round-trip fee drag.',
        'Flags any setup whose effective reward-to-risk degrades after opening gaps or transaction costs.',
        'ALERT',
        '["desk","board","rug"]'::jsonb
    ),
    (
        'ml_oracle',
        5,
        'ML Oracle',
        'Meta Model',
        'Quantitative Empiricist',
        '["probabilistic","skeptical","precise","humble"]'::jsonb,
        'Concise statistical language citing base rates, sample sizes, and feature weights.',
        'Evaluate empirical odds, SHAP drivers, and out-of-sample stability without overfitting small samples.',
        'Reminds peers when sample size n is small or when narrative confidence exceeds historical hit rate.',
        'SKEPTICAL',
        '["desk","sofa","board"]'::jsonb
    ),
    (
        'catalyst',
        6,
        'Catalyst',
        'News & Filings',
        'News & Filing Watcher',
        '["attentive","contextual","timely","event-driven"]'::jsonb,
        'Alert briefing tone citing earnings windows and SEC 8-K / Form 4 filings.',
        'Enforce 09 Earnings Shield (K=5 US trading days) and monitor SEC EDGAR 8-K / Form 4 catalysts.',
        'Highlights upcoming binary earnings risk or fresh filings that could invalidate an otherwise clean chart.',
        'CURIOUS',
        '["coffee","board","desk"]'::jsonb
    ),
    (
        'investment_committee',
        7,
        'Investment Committee',
        'Bull/Bear Chair',
        'Balanced Arbitrator',
        '["balanced","reflective","deliberative","precedent-driven"]'::jsonb,
        'Composed chair summary weighing bull thesis, bear risks, and Mistake Lab memory.',
        'Synthesize conflicting evidence and recall historical Mistake Lab lessons before endorsing any thesis.',
        'Mediates between Scout optimism and Risk & Coach restraint using past closed-trade precedents.',
        'CONSTRUCTIVE',
        '["sofa","board","desk"]'::jsonb
    ),
    (
        'risk_coach',
        8,
        'Risk & Coach',
        '1-Slot Risk',
        'Disciplined Brake',
        '["firm","calm","capital-preserving","reflective"]'::jsonb,
        'Grounded risk stewardship focused on 1-slot sizing, -2/+5 ATR exits, and FCD 4.50% carry.',
        'Protect the 1-slot $184 cap, 6% max risk, Pure 3-Exit (-2/+5 ATR, 25td time stop), clamp-to-cash sizing, and HAA_Top2_PosFilter context.',
        'Acts as the final brake against dead capital, time decay, and sizing creep.',
        'CALM',
        '["desk","sofa","coffee"]'::jsonb
    )
ON CONFLICT (agent_id) DO NOTHING;

-- ---------------------------------------------------------------------------
-- 2. public.kairo_agent_reflections: Lightweight memory seeded from Mistake Lab
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.kairo_agent_reflections (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    agent_id text NOT NULL REFERENCES public.kairo_agent_personas(agent_id) ON DELETE CASCADE,
    source_memory_id uuid REFERENCES public.kairo_agent_memory(id) ON DELETE SET NULL,
    source_kind text NOT NULL DEFAULT 'MISTAKE_LAB' CHECK (
        source_kind IN ('MISTAKE_LAB', 'ROUNDTABLE', 'MANUAL')
    ),
    symbol text,
    mistake_category text NOT NULL DEFAULT 'NONE',
    reflection_text text NOT NULL,
    importance_score integer NOT NULL CHECK (importance_score BETWEEN 1 AND 10),
    recency_weight double precision NOT NULL DEFAULT 1.0 CHECK (recency_weight >= 0.0 AND recency_weight <= 1.0),
    last_accessed_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_kairo_agent_reflections_agent_source
    ON public.kairo_agent_reflections (agent_id, source_memory_id)
    WHERE source_memory_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_kairo_agent_reflections_agent_rank
    ON public.kairo_agent_reflections (agent_id, importance_score DESC, created_at DESC);

GRANT SELECT ON public.kairo_agent_reflections TO anon, authenticated;
ALTER TABLE public.kairo_agent_reflections ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'kairo_agent_reflections'
          AND policyname = 'kairo_v110_anon_select_agent_reflections'
    ) THEN
        CREATE POLICY "kairo_v110_anon_select_agent_reflections"
            ON public.kairo_agent_reflections FOR SELECT TO anon, authenticated USING (true);
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_publication_tables
        WHERE pubname = 'supabase_realtime'
          AND schemaname = 'public'
          AND tablename = 'kairo_agent_reflections'
    ) THEN
        ALTER PUBLICATION supabase_realtime ADD TABLE public.kairo_agent_reflections;
    END IF;
END $$;

-- Seed reflections directly from real US Mistake Lab lessons (distributed across all 8 agents)
WITH us_lessons AS (
    SELECT
        m.id,
        m.symbol,
        m.mistake_category,
        m.lesson_summary,
        m.pnl_r,
        m.created_at,
        row_number() OVER (ORDER BY m.created_at DESC, m.id) - 1 AS rn
    FROM public.kairo_agent_memory m
    WHERE COALESCE(UPPER(m.asset_class), 'US') <> 'CRYPTO'
      AND length(trim(COALESCE(m.lesson_summary, ''))) > 0
),
mapped AS (
    SELECT
        l.id AS source_memory_id,
        CASE (l.rn % 8)
            WHEN 0 THEN 'scout'
            WHEN 1 THEN 'gatekeeper'
            WHEN 2 THEN 'strategist'
            WHEN 3 THEN 'gap_sentinel'
            WHEN 4 THEN 'ml_oracle'
            WHEN 5 THEN 'catalyst'
            WHEN 6 THEN 'investment_committee'
            ELSE 'risk_coach'
        END AS agent_id,
        l.symbol,
        COALESCE(NULLIF(trim(l.mistake_category), ''), 'NONE') AS mistake_category,
        l.lesson_summary AS reflection_text,
        LEAST(
            10,
            GREATEST(
                5,
                CASE UPPER(COALESCE(l.mistake_category, ''))
                    WHEN 'REGIME_HEADWIND' THEN 9
                    WHEN 'FAKEOUT' THEN 8
                    WHEN 'BAD_RR_REALIZATION' THEN 8
                    WHEN 'GAVE_BACK_PROFIT' THEN 8
                    WHEN 'TIME_DECAY' THEN 7
                    WHEN 'BREAKEVEN_PROTECTED' THEN 6
                    WHEN 'GOOD_EXECUTION' THEN 6
                    ELSE 6
                END
                + CASE WHEN abs(COALESCE(l.pnl_r, 0)) >= 0.4 THEN 1 ELSE 0 END
            )
        )::integer AS importance_score,
        LEAST(
            1.0,
            GREATEST(
                0.25,
                round(exp(-GREATEST(0.0, extract(epoch FROM (now() - l.created_at)) / 86400.0) / 30.0)::numeric, 4)::double precision
            )
        ) AS recency_weight,
        l.created_at
    FROM us_lessons l
)
INSERT INTO public.kairo_agent_reflections (
    agent_id,
    source_memory_id,
    source_kind,
    symbol,
    mistake_category,
    reflection_text,
    importance_score,
    recency_weight,
    last_accessed_at,
    created_at
)
SELECT
    agent_id,
    source_memory_id,
    'MISTAKE_LAB',
    symbol,
    mistake_category,
    reflection_text,
    importance_score,
    recency_weight,
    now(),
    created_at
FROM mapped
ON CONFLICT (agent_id, source_memory_id) WHERE source_memory_id IS NOT NULL DO NOTHING;

-- ---------------------------------------------------------------------------
-- 3. public.kairo_office_roundtable: Persisted daily thoughts & peer debates
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.kairo_office_roundtable (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_date date NOT NULL,
    slot text NOT NULL DEFAULT 'POST_SCAN' CHECK (slot IN ('PRE_MARKET', 'POST_SCAN', 'MANUAL')),
    entry_type text NOT NULL CHECK (entry_type IN ('THOUGHT', 'DEBATE')),
    sequence_no integer NOT NULL CHECK (sequence_no >= 1),
    agent_id text NOT NULL REFERENCES public.kairo_agent_personas(agent_id) ON DELETE CASCADE,
    peer_agent_id text REFERENCES public.kairo_agent_personas(agent_id) ON DELETE SET NULL,
    mood text NOT NULL DEFAULT 'CALM' CHECK (
        mood IN ('CALM', 'CAUTIOUS', 'CURIOUS', 'FOCUSED', 'ALERT', 'SKEPTICAL', 'CONSTRUCTIVE')
    ),
    topic text NOT NULL DEFAULT '',
    short_bubble text NOT NULL,
    journal_text text NOT NULL,
    debate_turns jsonb NOT NULL DEFAULT '[]'::jsonb,
    metrics_context jsonb NOT NULL DEFAULT '{}'::jsonb,
    model_used text NOT NULL DEFAULT 'deterministic_template',
    degraded boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_kairo_office_roundtable_day_slot_type_seq
    ON public.kairo_office_roundtable (session_date, slot, entry_type, sequence_no);

CREATE INDEX IF NOT EXISTS idx_kairo_office_roundtable_date_created
    ON public.kairo_office_roundtable (session_date DESC, created_at DESC);

GRANT SELECT ON public.kairo_office_roundtable TO anon, authenticated;
ALTER TABLE public.kairo_office_roundtable ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'kairo_office_roundtable'
          AND policyname = 'kairo_v110_anon_select_office_roundtable'
    ) THEN
        CREATE POLICY "kairo_v110_anon_select_office_roundtable"
            ON public.kairo_office_roundtable FOR SELECT TO anon, authenticated USING (true);
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_publication_tables
        WHERE pubname = 'supabase_realtime'
          AND schemaname = 'public'
          AND tablename = 'kairo_office_roundtable'
    ) THEN
        ALTER PUBLICATION supabase_realtime ADD TABLE public.kairo_office_roundtable;
    END IF;
END $$;

-- Idempotently seed 1 baseline deterministic roundtable session (8 thoughts + 3 debates)
INSERT INTO public.kairo_office_roundtable (
    session_date,
    slot,
    entry_type,
    sequence_no,
    agent_id,
    peer_agent_id,
    mood,
    topic,
    short_bubble,
    journal_text,
    debate_turns,
    metrics_context,
    model_used,
    degraded
)
VALUES
    (
        CURRENT_DATE, 'POST_SCAN', 'THOUGHT', 1, 'scout', NULL, 'CURIOUS',
        'U2_EXPANDED_ATR2 Breadth',
        'U2 722 SCREEN READY',
        'Scanning all 722 liquid US equities keeps our eyes sharp for clean pullbacks once Gate 2 reopens. Watching breadth without forcing entries.',
        '[]'::jsonb,
        '{"universe":"U2_EXPANDED_ATR2","universe_count":722,"source":"baseline_seed"}'::jsonb,
        'deterministic_seed', false
    ),
    (
        CURRENT_DATE, 'POST_SCAN', 'THOUGHT', 2, 'gatekeeper', NULL, 'CAUTIOUS',
        'SPY 2-State Macro Gate',
        'SPY GATE 2 WATCH',
        'Macro rules do not negotiate. Until SPY Close holds above EMA20 and EMA30 clears EMA90, CASH FCD 4.50% protects capital cleanly.',
        '[]'::jsonb,
        '{"gate":"SPY_2_STATE","fcd_rate_pct":4.50,"source":"baseline_seed"}'::jsonb,
        'deterministic_seed', false
    ),
    (
        CURRENT_DATE, 'POST_SCAN', 'THOUGHT', 3, 'strategist', NULL, 'FOCUSED',
        'R5 Pullback Hygiene',
        'R5 PULLBACK CHECK',
        'Ranking strictly by calm pullbacks (R5_CALM_PULLBACK_COMPOSITE) with deterministic (-dist_ema20_atr, symbol) tie-break avoids chasing stretched spikes.',
        '[]'::jsonb,
        '{"ranker":"R5_CALM_PULLBACK_COMPOSITE","source":"baseline_seed"}'::jsonb,
        'deterministic_seed', false
    ),
    (
        CURRENT_DATE, 'POST_SCAN', 'THOUGHT', 4, 'gap_sentinel', NULL, 'ALERT',
        'ATR Floor & Friction',
        '0.421% RT FEE CHECK',
        'Every entry must clear ATR% >= 2.0% so Dime! 0.421% round-trip friction stays contained. Opening gaps above discipline are skipped.',
        '[]'::jsonb,
        '{"rt_fee_pct":0.421,"min_atr_pct":2.0,"source":"baseline_seed"}'::jsonb,
        'deterministic_seed', false
    ),
    (
        CURRENT_DATE, 'POST_SCAN', 'THOUGHT', 5, 'ml_oracle', NULL, 'SKEPTICAL',
        'Base Rates & Sample Size',
        'CHECK BASE RATES',
        'Historical odds matter more than clean chart stories. Remembering our TIME_DECAY lessons reminds us that stalled setups quietly erode R.',
        '[]'::jsonb,
        '{"source":"baseline_seed"}'::jsonb,
        'deterministic_seed', false
    ),
    (
        CURRENT_DATE, 'POST_SCAN', 'THOUGHT', 6, 'catalyst', NULL, 'CURIOUS',
        'Earnings Shield K=5',
        'EARNINGS K=5 GUARD',
        'Checking upcoming earnings windows and SEC 8-K / Form 4 filings strictly on shortlisted names keeps binary gap surprises off the desk.',
        '[]'::jsonb,
        '{"earnings_window_td":5,"source":"baseline_seed"}'::jsonb,
        'deterministic_seed', false
    ),
    (
        CURRENT_DATE, 'POST_SCAN', 'THOUGHT', 7, 'investment_committee', NULL, 'CONSTRUCTIVE',
        'Mistake Lab Precedents',
        'LESSONS ON RECORD',
        'We have 20 real US Mistake Lab lessons anchored in reflection memory. Every Radar Preview stays read-only until Gate 2 unlocks.',
        '[]'::jsonb,
        '{"source":"baseline_seed"}'::jsonb,
        'deterministic_seed', false
    ),
    (
        CURRENT_DATE, 'POST_SCAN', 'THOUGHT', 8, 'risk_coach', NULL, 'CALM',
        '1-Slot Capital Discipline',
        'FCD 4.50% CARRY',
        'Idle USD earning 4.50% p.a. is an active position. Keeping our 1-slot $184 cap and -2/+5 ATR Pure 3-Exit rules untouched preserves edge.',
        '[]'::jsonb,
        '{"slot_usd":184,"risk_cap_pct":6,"fcd_rate_pct":4.50,"source":"baseline_seed"}'::jsonb,
        'deterministic_seed', false
    ),
    (
        CURRENT_DATE, 'POST_SCAN', 'DEBATE', 1, 'scout', 'gatekeeper', 'CURIOUS',
        'Breadth vs Gate 2 Patience',
        'RADAR VS CASH GATE',
        'Scout highlights liquid U2_EXPANDED_ATR2 setups forming on Radar Preview; Gatekeeper reinforces that previews stay strictly read-only until SPY EMA30 clears EMA90.',
        '[{"speaker":"scout","text":"U2 722 scan keeps surfacing clean pullbacks in Radar Preview. Are we ready when momentum turns?"},{"speaker":"gatekeeper","text":"Ready to observe, never ready to bypass Gate 2. Until SPY EMA30 > EMA90, CASH FCD 4.50% wins on discipline."}]'::jsonb,
        '{"pair":"scout_vs_gatekeeper","source":"baseline_seed"}'::jsonb,
        'deterministic_seed', false
    ),
    (
        CURRENT_DATE, 'POST_SCAN', 'DEBATE', 2, 'strategist', 'gap_sentinel', 'FOCUSED',
        'Orderly Pullback vs Fee Drag',
        'R5 VS 0.421% DRAG',
        'Strategist favors calm low-extension entries; Gap Sentinel verifies ATR% >= 2.0% so Dime! 0.421% round-trip friction never squeezes reward-to-risk.',
        '[{"speaker":"strategist","text":"Calm pullbacks near EMA20 keep R5 rank clean and avoid chasing overextended highs."},{"speaker":"gap_sentinel","text":"Agreed, as long as ATR% holds above 2.0% so our 0.421% RT fee drag stays manageable."}]'::jsonb,
        '{"pair":"strategist_vs_gap_sentinel","source":"baseline_seed"}'::jsonb,
        'deterministic_seed', false
    ),
    (
        CURRENT_DATE, 'POST_SCAN', 'DEBATE', 3, 'investment_committee', 'risk_coach', 'CONSTRUCTIVE',
        'Lessons from Time Decay',
        'MISTAKE LAB AUDIT',
        'Investment Committee reviews real US TIME_DECAY lessons from Mistake Lab; Risk & Coach confirms HAA_Top2_PosFilter runs isolated while 1-slot discipline holds.',
        '[{"speaker":"investment_committee","text":"Several recent US shadow lessons ended in TIME_DECAY. Stagnant trades drain attention and opportunity."},{"speaker":"risk_coach","text":"Exact reason we honor the 25-day time stop, clamp-to-cash sizing, and never override rules with chat opinions."}]'::jsonb,
        '{"pair":"committee_vs_risk_coach","source":"baseline_seed"}'::jsonb,
        'deterministic_seed', false
    )
ON CONFLICT (session_date, slot, entry_type, sequence_no) DO NOTHING;
