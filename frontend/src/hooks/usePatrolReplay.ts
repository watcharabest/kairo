"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { DEFAULT_AGENTS } from "@/hooks/useLiveTelemetry";
import type { ProximityRadarItem } from "@/lib/proximityRadar";
import type {
  AgentId,
  AgentLiveStatus,
  AgentMemoryRow,
  AgentTelemetryEvent,
  LatestRunTelemetry,
  MacroRegimeTelemetry,
  Market,
  ReplaySource,
  ReplayTelemetryResponse,
  ScanFunnelTelemetry,
} from "@/lib/types";
import type { USDeskPositionRow, USDeskScanRow } from "@/lib/usDeskMath";

export type ReplaySpeedMs = 850 | 450;

export interface PatrolReplayContext {
  agents: AgentLiveStatus[];
  latestRun?: LatestRunTelemetry | null;
  funnel?: ScanFunnelTelemetry | null;
  usDeskScan?: USDeskScanRow | null;
  openDeskPosition?: USDeskPositionRow | null;
  macroRegime?: MacroRegimeTelemetry | null;
  radarItems?: ProximityRadarItem[];
  memoryRows?: AgentMemoryRow[];
}

function buildRealFunnelReplay(context: PatrolReplayContext): ReplayTelemetryResponse {
  const now = new Date();
  const ts = (offsetSec: number) =>
    new Date(now.getTime() + offsetSec * 1000).toISOString();

  const {
    agents,
    latestRun,
    funnel,
    usDeskScan,
    openDeskPosition,
    macroRegime,
    radarItems = [],
    memoryRows = [],
  } = context;

  const hasRealData = Boolean(
    funnel || usDeskScan || latestRun?.run_id || radarItems.length > 0 || memoryRows.length > 0
  );
  const byId = new Map<AgentId, AgentLiveStatus>(agents.map((a) => [a.agent_id, a]));
  const sc = funnel?.stage_counts ?? {};

  const screened = funnel?.universe_screened ?? usDeskScan?.universe_count ?? latestRun?.scanned ?? 0;
  const loaded = funnel?.candles_loaded ?? usDeskScan?.eligible_count ?? Math.max(0, screened);
  const strategistEval = sc.strategist_evaluated ?? loaded;
  const qualified = sc.strategist_qualified ?? usDeskScan?.candidates_count ?? 0;

  const spyClose = usDeskScan?.spy_close ?? macroRegime?.us?.close ?? null;
  const spyEma20 = usDeskScan?.spy_ema20 ?? null;
  const spyEma30 = usDeskScan?.spy_ema30 ?? macroRegime?.us?.ema30 ?? null;
  const spyEma90 = usDeskScan?.spy_ema90 ?? macroRegime?.us?.ema90 ?? null;
  const isCashLocked =
    usDeskScan?.desk_status === "CASH" ||
    String(macroRegime?.us?.regime ?? "").toUpperCase() === "BEAR" ||
    (spyEma30 !== null && spyEma90 !== null && spyEma30 <= spyEma90);

  const topRadar = radarItems[0] ?? null;
  const nearMiss = funnel?.top_near_misses?.[0] ?? null;
  const focusTicker =
    openDeskPosition?.symbol ??
    topRadar?.symbol ??
    nearMiss?.symbol ??
    byId.get("strategist")?.last_ticker ??
    "SPY";

  const mlAgent = byId.get("ml_oracle");
  const mlProbRaw = mlAgent?.last_metrics?.meta_prob ?? mlAgent?.last_metrics?.win_prob;
  const mlProb =
    typeof mlProbRaw === "number" && Number.isFinite(mlProbRaw)
      ? mlProbRaw
      : typeof mlProbRaw === "string" && Number.isFinite(Number(mlProbRaw))
        ? Number(mlProbRaw)
        : null;

  const dropEntries = Object.entries(funnel?.drop_off_reasons ?? {})
    .filter(([, count]) => count > 0)
    .sort((a, b) => b[1] - a[1]);

  const committeeAgent = byId.get("investment_committee");
  const committeeVerdictRaw = String(committeeAgent?.last_metrics?.verdict ?? (isCashLocked ? "HOLD_CASH" : "APPROVE"));
  const runId = latestRun?.run_id
    ? `replay-${latestRun.run_id}`
    : `replay-client-${usDeskScan?.scan_date ?? now.toISOString().slice(0, 10)}`;

  const events: AgentTelemetryEvent[] = [
    {
      run_id: runId,
      agent_id: "scout",
      state: "ACTIVE",
      ticker: focusTicker,
      market: "US",
      formula: `universe_screen(US) -> screened=${screened}, liquid_loaded=${loaded}`,
      metrics: {
        universe_screened: screened,
        candles_loaded: loaded,
        fetch_errors: funnel?.fetch_errors ?? 0,
      },
      summary:
        screened > 0
          ? `Screened ${screened} US symbols; loaded ${loaded} liquid daily series.`
          : "US universe scan loaded from local telemetry snapshot.",
      timestamp: ts(0),
    },
    {
      run_id: runId,
      agent_id: "gatekeeper",
      state: isCashLocked ? "REJECT" : "PASS",
      ticker: "SPY",
      market: "MACRO",
      formula:
        spyClose !== null && spyEma30 !== null && spyEma90 !== null
          ? `Gate1: close(${spyClose.toFixed(2)}) > EMA20(${spyEma20?.toFixed(2) ?? "n/a"}) | Gate2: EMA30(${spyEma30.toFixed(2)}) > EMA90(${spyEma90.toFixed(2)})`
          : `macro_regime(SPY) => ${isCashLocked ? "BEAR / CASH" : "BULL / ACTIVE"}`,
      metrics: {
        spy_close: spyClose,
        spy_ema20: spyEma20,
        spy_ema30: spyEma30,
        spy_ema90: spyEma90,
        desk_status: usDeskScan?.desk_status ?? (isCashLocked ? "CASH" : "ACTIVE"),
        macro_regime_score: usDeskScan?.macro_regime_score ?? null,
      },
      summary: isCashLocked
        ? "SPY Gate 2 locked (EMA30 <= EMA90). Desk holding capital in USD; shadow research continues."
        : "SPY macro gates aligned. Long setups permitted to advance.",
      timestamp: ts(1),
    },
    {
      run_id: runId,
      agent_id: "strategist",
      state: qualified > 0 ? "PASS" : "ALERT",
      ticker: topRadar?.symbol ?? focusTicker,
      market: "US",
      formula: `US_TREND_CONT: evaluated=${strategistEval} -> qualified=${qualified}`,
      metrics: {
        evaluated: strategistEval,
        qualified,
        top_radar: topRadar?.symbol ?? null,
        distance_atr: topRadar?.distanceAtr ?? null,
      },
      summary:
        qualified > 0
          ? `${qualified} setup${qualified === 1 ? "" : "s"} qualified out of ${strategistEval} evaluated.`
          : topRadar
            ? `0 setups qualified from ${strategistEval}. Radar lead: ${topRadar.symbol} (${topRadar.distancePct >= 0 ? "+" : ""}${topRadar.distancePct.toFixed(2)}%).`
            : `Evaluated ${strategistEval} symbols; awaiting pullback alignment.`,
      timestamp: ts(2),
    },
    {
      run_id: runId,
      agent_id: "gap_sentinel",
      state: openDeskPosition?.chase_warning ? "ALERT" : "PASS",
      ticker: focusTicker,
      market: "US",
      formula: "abs(live_price - planned_entry) / ATR14 <= 0.75 => ACTIONABLE",
      metrics: {
        max_atr_gap: 0.75,
        chase_warning: Boolean(openDeskPosition?.chase_warning),
        open_symbol: openDeskPosition?.symbol ?? null,
      },
      summary: openDeskPosition
        ? `Guarding ${openDeskPosition.symbol} entry gap (${openDeskPosition.entry_gap_pct >= 0 ? "+" : ""}${openDeskPosition.entry_gap_pct.toFixed(2)}%).`
        : "No chase warnings across active US watchlist. SL -2.0 / TP +5.0 ATR armed.",
      timestamp: ts(3),
    },
    {
      run_id: runId,
      agent_id: "ml_oracle",
      state: mlProb !== null ? (mlProb >= 0.55 ? "PASS" : "ALERT") : "IDLE",
      ticker: focusTicker,
      market: "US",
      formula:
        mlProb !== null
          ? `LightGBM_meta(p_win=${mlProb.toFixed(3)}) vs threshold(0.55)`
          : "LightGBM meta-filter ready (standby when 0 active triggers).",
      metrics: {
        meta_prob: mlProb,
        top_drop_reason: dropEntries[0]?.[0] ?? "none",
        top_drop_count: dropEntries[0]?.[1] ?? 0,
      },
      summary:
        mlProb !== null
          ? `Latest meta-label win probability ${(mlProb <= 1 ? mlProb * 100 : mlProb).toFixed(1)}%.`
          : dropEntries.length > 0
            ? `Top funnel drop-off: ${dropEntries[0][0].replace(/_/g, " ")} (${dropEntries[0][1]}).`
            : "Meta-labeling gate calibrated and standing by.",
      timestamp: ts(4),
    },
    {
      run_id: runId,
      agent_id: "catalyst",
      state: nearMiss ? "ALERT" : "PASS",
      ticker: nearMiss?.symbol ?? focusTicker,
      market: "US",
      formula: nearMiss
        ? `near_miss(${nearMiss.symbol}): gate=${nearMiss.failed_gate}, delta=${nearMiss.delta_pct.toFixed(2)}%`
        : "earnings_blackout_guard == false => CLEAR",
      metrics: {
        picks_created: latestRun?.picks_created ?? 0,
        near_miss_symbol: nearMiss?.symbol ?? null,
        near_miss_gate: nearMiss?.failed_gate ?? null,
      },
      summary: nearMiss
        ? `Closest near-miss ${nearMiss.symbol} missed ${nearMiss.failed_gate} (${nearMiss.delta_pct >= 0 ? "+" : ""}${nearMiss.delta_pct.toFixed(2)}%).`
        : `Earnings guard active. ${latestRun?.picks_created ?? 0} live signals emitted in latest run.`,
      timestamp: ts(5),
    },
    {
      run_id: runId,
      agent_id: "investment_committee",
      state:
        committeeVerdictRaw === "REJECT"
          ? "REJECT"
          : committeeVerdictRaw === "HOLD_CASH"
            ? "ALERT"
            : "PASS",
      ticker: focusTicker,
      market: "US",
      formula: "Bull_Advocate vs Bear_Advocate -> Chair_Judge(verdict, size_mult)",
      metrics: {
        verdict: committeeVerdictRaw,
        memory_lessons_count: memoryRows.length,
        size_multiplier:
          typeof committeeAgent?.last_metrics?.size_multiplier === "number"
            ? committeeAgent.last_metrics.size_multiplier
            : isCashLocked
              ? 0
              : 1,
      },
      summary: `Bull/Bear debate resolved to ${committeeVerdictRaw} with ${memoryRows.length} memory lessons indexed.`,
      timestamp: ts(6),
    },
    {
      run_id: runId,
      agent_id: "risk_coach",
      state: openDeskPosition ? "ACTIVE" : "PASS",
      ticker: openDeskPosition?.symbol ?? "USD",
      market: "US",
      formula: "1_slot_max AND risk_cap_pct <= 6.0% AND slot_usd = 184",
      metrics: {
        action: openDeskPosition ? "GUARD_OPEN" : isCashLocked ? "HOLD_USD" : "READY",
        slot_mode: openDeskPosition ? "OPEN" : "FLAT",
        open_symbol: openDeskPosition?.symbol ?? null,
        recent_lessons_count: memoryRows.length,
        max_risk_cap_pct: 6.0,
      },
      summary: openDeskPosition
        ? `Active 1-slot guard on ${openDeskPosition.symbol} (SL $${openDeskPosition.stop_loss.toFixed(2)} -> TP $${openDeskPosition.target_price.toFixed(2)}).`
        : isCashLocked
          ? "1-slot flat in USD FCD. Capital preserved while macro Gate 2 remains locked."
          : "1-slot flat and armed ($184 FCD budget, 6% max risk cap).",
      timestamp: ts(7),
    },
  ];

  return {
    status: "ok",
    source: hasRealData ? "database" : "local_fallback",
    run_id: runId,
    market: "US",
    started_at: usDeskScan?.created_at ?? latestRun?.started_at ?? ts(0),
    total_events: events.length,
    events,
  };
}

function deriveAgentsSnapshot(
  events: AgentTelemetryEvent[],
  stepIndex: number
): AgentLiveStatus[] {
  const map = new Map<AgentId, AgentLiveStatus>();
  for (const base of DEFAULT_AGENTS) {
    map.set(base.agent_id, {
      ...base,
      state: "IDLE",
      last_active_at: null,
      last_ticker: null,
      last_market: null,
      last_formula: "",
      last_metrics: {},
      last_summary: "Awaiting replay step.",
      pass_count: 0,
      reject_count: 0,
      alert_count: 0,
      error_count: 0,
    });
  }

  if (stepIndex < 0 || events.length === 0) {
    return DEFAULT_AGENTS.map((a) => map.get(a.agent_id)!);
  }

  const end = Math.min(stepIndex, events.length - 1);
  for (let i = 0; i <= end; i += 1) {
    const ev = events[i];
    const current = map.get(ev.agent_id);
    if (!current) continue;

    map.set(ev.agent_id, {
      ...current,
      state: ev.state,
      last_active_at: ev.timestamp,
      last_ticker: ev.ticker,
      last_market: ev.market,
      last_formula: ev.formula,
      last_metrics: ev.metrics ?? {},
      last_summary: ev.summary,
      pass_count: current.pass_count + (ev.state === "PASS" ? 1 : 0),
      reject_count: current.reject_count + (ev.state === "REJECT" ? 1 : 0),
      alert_count: current.alert_count + (ev.state === "ALERT" ? 1 : 0),
      error_count: current.error_count + (ev.state === "ERROR" ? 1 : 0),
    });
  }

  return DEFAULT_AGENTS.map((a) => map.get(a.agent_id)!);
}

export function usePatrolReplay(context?: PatrolReplayContext) {
  const [isReplayActive, setIsReplayActive] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [isPlaying, setIsPlaying] = useState(false);
  const [selectedMarket, setSelectedMarket] = useState<Market>("US");
  const [speedMs, setSpeedMs] = useState<ReplaySpeedMs>(850);
  const [currentStepIndex, setCurrentStepIndex] = useState<number>(-1);
  const [events, setEvents] = useState<AgentTelemetryEvent[]>([]);
  const [source, setSource] = useState<ReplaySource | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const [startedAt, setStartedAt] = useState<string | null>(null);

  const contextRef = useRef<PatrolReplayContext>(
    context ?? { agents: DEFAULT_AGENTS }
  );
  contextRef.current = context ?? { agents: DEFAULT_AGENTS };

  const startClientReplay = useCallback(() => {
    const built = buildRealFunnelReplay(contextRef.current);
    setEvents(built.events);
    setSource(built.source);
    setRunId(built.run_id);
    setStartedAt(built.started_at);
    setCurrentStepIndex(0);
    setIsLoading(false);
    setIsPlaying(true);
  }, []);

  const enterReplay = useCallback(
    (market: Market = "US") => {
      setSelectedMarket(market);
      setIsReplayActive(true);
      startClientReplay();
    },
    [startClientReplay]
  );

  const switchMarket = useCallback(
    (market: Market) => {
      setSelectedMarket(market);
      if (isReplayActive) {
        startClientReplay();
      }
    },
    [isReplayActive, startClientReplay]
  );

  const exitReplay = useCallback(() => {
    setIsPlaying(false);
    setIsReplayActive(false);
    setIsLoading(false);
    setCurrentStepIndex(-1);
  }, []);

  const togglePlay = useCallback(() => {
    if (events.length === 0) return;
    setIsPlaying((prev) => {
      if (prev) return false;
      if (currentStepIndex >= events.length - 1 || currentStepIndex < 0) {
        setCurrentStepIndex(0);
      }
      return true;
    });
  }, [currentStepIndex, events.length]);

  const stepNext = useCallback(() => {
    if (events.length === 0) return;
    setIsPlaying(false);
    setCurrentStepIndex((prev) => Math.min(events.length - 1, prev + 1));
  }, [events.length]);

  const stepPrev = useCallback(() => {
    if (events.length === 0) return;
    setIsPlaying(false);
    setCurrentStepIndex((prev) => Math.max(0, prev - 1));
  }, [events.length]);

  const resetReplay = useCallback(() => {
    setIsPlaying(false);
    setCurrentStepIndex(events.length > 0 ? 0 : -1);
  }, [events.length]);

  const setSpeed = useCallback((ms: ReplaySpeedMs) => {
    setSpeedMs(ms);
  }, []);

  useEffect(() => {
    if (!isReplayActive || !isPlaying || events.length === 0) return;

    if (currentStepIndex >= events.length - 1) {
      setIsPlaying(false);
      return;
    }

    const timer = setTimeout(() => {
      setCurrentStepIndex((prev) => {
        const next = prev + 1;
        if (next >= events.length - 1) {
          setIsPlaying(false);
        }
        return Math.min(events.length - 1, next);
      });
    }, speedMs);

    return () => clearTimeout(timer);
  }, [isReplayActive, isPlaying, currentStepIndex, events.length, speedMs]);

  const totalSteps = events.length;

  const activeEvent: AgentTelemetryEvent | null =
    currentStepIndex >= 0 && currentStepIndex < events.length
      ? events[currentStepIndex]
      : null;

  const replayAgents = useMemo(
    () => deriveAgentsSnapshot(events, currentStepIndex),
    [events, currentStepIndex]
  );

  const replayLatestRun: LatestRunTelemetry | null = useMemo(() => {
    if (!isReplayActive) return null;
    const alertsCount = replayAgents.reduce(
      (sum, agent) => sum + agent.alert_count,
      0
    );
    const uniqueTickers = new Set(
      events
        .slice(0, Math.max(0, currentStepIndex + 1))
        .map((e) => e.ticker)
        .filter((t): t is string => Boolean(t))
    );
    return {
      run_id: runId ?? undefined,
      market: selectedMarket,
      status:
        currentStepIndex >= totalSteps - 1 && totalSteps > 0
          ? "completed"
          : "replaying",
      started_at: startedAt,
      demo_mode: true,
      scanned: uniqueTickers.size,
      picks_created: alertsCount,
    };
  }, [
    isReplayActive,
    replayAgents,
    events,
    currentStepIndex,
    runId,
    selectedMarket,
    totalSteps,
    startedAt,
  ]);

  return {
    isReplayActive,
    isLoading,
    isPlaying,
    currentStepIndex,
    totalSteps,
    speedMs,
    selectedMarket,
    source,
    runId,
    events,
    activeEvent,
    replayAgents,
    replayLatestRun,
    enterReplay,
    exitReplay,
    togglePlay,
    stepNext,
    stepPrev,
    resetReplay,
    setSpeed,
    switchMarket,
  };
}
