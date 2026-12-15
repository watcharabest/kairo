"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { DEFAULT_AGENTS } from "@/hooks/useLiveTelemetry";
import { getApiBaseUrl } from "@/lib/supabase";
import type {
  AgentId,
  AgentLiveStatus,
  AgentTelemetryEvent,
  LatestRunTelemetry,
  Market,
  ReplaySource,
  ReplayTelemetryResponse,
} from "@/lib/types";

export type ReplaySpeedMs = 1200 | 600;

function buildLocalFallbackReplay(market: Market): ReplayTelemetryResponse {
  const now = new Date();
  const ts = (offsetSec: number) =>
    new Date(now.getTime() + offsetSec * 1000).toISOString();
  const isCrypto = market === "CRYPTO";
  const primaryTicker = isCrypto ? "SOLUSDT" : "NVDA";
  const secondaryTicker = isCrypto ? "ETHUSDT" : "AAPL";
  const benchmark = isCrypto ? "BTCUSDT" : "SPY";
  const runId = `replay-patrol-${market.toLowerCase()}-fallback`;

  const events: AgentTelemetryEvent[] = [
    {
      run_id: runId,
      agent_id: "scout",
      state: "ACTIVE",
      ticker: primaryTicker,
      market,
      formula: isCrypto
        ? "binance_klines(1d, limit=180) -> watchlist[BTCUSDT, ETHUSDT, SOLUSDT, BNBUSDT]"
        : "yfinance_ohlcv(1d, period=180d) -> watchlist[NVDA, AAPL, MSFT, META, AMZN]",
      metrics: { watchlist_size: isCrypto ? 4 : 8, candles_loaded: 180 },
      summary: `Loaded 180-day daily candles for ${market} watchlist.`,
      timestamp: ts(0),
    },
    {
      run_id: runId,
      agent_id: "gatekeeper",
      state: "PASS",
      ticker: benchmark,
      market: "MACRO",
      formula: isCrypto
        ? "close(90420) > EMA30(88150) AND EMA30(88150) > EMA90(82400) => BULL"
        : "close(594.20) > EMA30(588.45) AND EMA30(588.45) > EMA90(574.10) => BULL",
      metrics: isCrypto
        ? { close: 90420, ema30: 88150, ema90: 82400, allow_longs: true }
        : { close: 594.2, ema30: 588.45, ema90: 574.1, allow_longs: true },
      summary: `${benchmark} Macro Regime BULL confirmed. Long entries permitted.`,
      timestamp: ts(2),
    },
    {
      run_id: runId,
      agent_id: "strategist",
      state: "REJECT",
      ticker: secondaryTicker,
      market,
      formula: "close > EMA20 AND RSI14(71.4) > 65.0 => OVEREXTENDED_SKIP",
      metrics: { rsi14: 71.4, rr_ratio: 1.42, min_rr: 2.0 },
      summary: `${secondaryTicker} rejected: RSI overextended and R:R below 2.0 floor.`,
      timestamp: ts(4),
    },
    {
      run_id: runId,
      agent_id: "strategist",
      state: "PASS",
      ticker: primaryTicker,
      market,
      formula: isCrypto
        ? "EMA20(182.4) > EMA50(169.1) AND pullback_dist(0.82%) <= 2.5% AND R:R(2.65) >= 2.0"
        : "EMA20(134.8) > EMA50(126.2) AND pullback_dist(0.64%) <= 2.5% AND R:R(2.74) >= 2.0",
      metrics: isCrypto
        ? { entry: 183.9, stop_loss: 174.2, target: 209.6, rr_ratio: 2.65 }
        : { entry: 135.6, stop_loss: 129.1, target: 153.4, rr_ratio: 2.74 },
      summary: `${primaryTicker} EMA pullback setup qualified with R:R > 2.6.`,
      timestamp: ts(6),
    },
    {
      run_id: runId,
      agent_id: "gap_sentinel",
      state: "PASS",
      ticker: primaryTicker,
      market,
      formula: "abs(live_price - planned_entry) / ATR14 = 0.28 <= 0.75 => ACTIONABLE",
      metrics: { gap_pct: 0.42, atr_ratio: 0.28, effective_rr: 2.61 },
      summary: `${primaryTicker} gap within ATR guardrail; effective R:R preserved.`,
      timestamp: ts(8),
    },
    {
      run_id: runId,
      agent_id: "ml_oracle",
      state: "PASS",
      ticker: primaryTicker,
      market,
      formula: "LightGBM_pooled(features=14) => p_win = 0.684 >= threshold(0.55) [HIGH]",
      metrics: { meta_prob: 0.684, threshold: 0.55, tier: "HIGH" },
      summary: `${primaryTicker} meta-label probability 68.4% cleared HIGH tier.`,
      timestamp: ts(10),
    },
    {
      run_id: runId,
      agent_id: "catalyst",
      state: "ALERT",
      ticker: primaryTicker,
      market,
      formula: "conviction(8.4/10) AND risk_flags(0) => EMIT_PICK + LINE_FLEX_ALERT",
      metrics: { conviction_score: 8.4, risk_flags: 0, picks_created: 1 },
      summary: `${primaryTicker} cleared catalyst review; trade pick logged and dispatched.`,
      timestamp: ts(12),
    },
    {
      run_id: runId,
      agent_id: "investment_committee",
      state: "PASS",
      ticker: primaryTicker,
      market,
      formula: "verdict in (APPROVE, REDUCE_SIZE)",
      metrics: { verdict: "APPROVE", size_multiplier: 1.0, confidence: 84 },
      summary: `${primaryTicker} approved by Investment Committee (1.0x size, confidence 84/100).`,
      timestamp: ts(14),
    },
    {
      run_id: runId,
      agent_id: "risk_coach",
      state: "PASS",
      ticker: primaryTicker,
      market,
      formula: "projected_heat_pct <= 3.50 AND correlated_positions < 2",
      metrics: {
        action: "APPROVE",
        current_heat_pct: 0.0,
        projected_heat_pct: 1.0,
        max_heat_pct: 3.5,
        recent_lessons_count: 1,
      },
      summary: `${primaryTicker} cleared CRO Portfolio Guard (heat 1.00% / 3.50%).`,
      timestamp: ts(16),
    },
  ];

  return {
    status: "ok",
    source: "local_fallback",
    run_id: runId,
    market,
    started_at: ts(0),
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

export function usePatrolReplay() {
  const [isReplayActive, setIsReplayActive] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [isPlaying, setIsPlaying] = useState(false);
  const [selectedMarket, setSelectedMarket] = useState<Market>("US");
  const [speedMs, setSpeedMs] = useState<ReplaySpeedMs>(1200);
  const [currentStepIndex, setCurrentStepIndex] = useState<number>(-1);
  const [events, setEvents] = useState<AgentTelemetryEvent[]>([]);
  const [source, setSource] = useState<ReplaySource | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const [startedAt, setStartedAt] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  const loadReplay = useCallback(async (market: Market) => {
    if (abortRef.current) {
      abortRef.current.abort();
    }
    const controller = new AbortController();
    abortRef.current = controller;

    setIsLoading(true);
    setIsPlaying(false);
    setCurrentStepIndex(-1);

    const timeoutId = setTimeout(() => controller.abort(), 15_000);

    try {
      const res = await fetch(
        `${getApiBaseUrl()}/api/telemetry/replay?market=${encodeURIComponent(market)}`,
        {
          method: "GET",
          headers: { Accept: "application/json" },
          cache: "no-store",
          signal: controller.signal,
        }
      );

      if (!res.ok) {
        throw new Error(`Replay HTTP ${res.status}`);
      }

      const payload = (await res.json()) as ReplayTelemetryResponse;
      if (controller.signal.aborted) return;

      const loadedEvents = Array.isArray(payload.events) ? payload.events : [];
      if (loadedEvents.length === 0) {
        const fallback = buildLocalFallbackReplay(market);
        setEvents(fallback.events);
        setSource(fallback.source);
        setRunId(fallback.run_id);
        setStartedAt(fallback.started_at);
        setCurrentStepIndex(0);
        setIsPlaying(true);
        return;
      }

      setEvents(loadedEvents);
      setSource(payload.source);
      setRunId(payload.run_id);
      setStartedAt(payload.started_at);
      setCurrentStepIndex(0);
      setIsPlaying(true);
    } catch {
      if (controller.signal.aborted) return;
      const fallback = buildLocalFallbackReplay(market);
      setEvents(fallback.events);
      setSource(fallback.source);
      setRunId(fallback.run_id);
      setStartedAt(fallback.started_at);
      setCurrentStepIndex(0);
      setIsPlaying(true);
    } finally {
      clearTimeout(timeoutId);
      if (!controller.signal.aborted) {
        setIsLoading(false);
      }
    }
  }, []);

  const enterReplay = useCallback(
    (market: Market = "US") => {
      setSelectedMarket(market);
      setIsReplayActive(true);
      void loadReplay(market);
    },
    [loadReplay]
  );

  const switchMarket = useCallback(
    (market: Market) => {
      setSelectedMarket(market);
      if (isReplayActive) {
        void loadReplay(market);
      }
    },
    [isReplayActive, loadReplay]
  );

  const exitReplay = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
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

  useEffect(() => {
    return () => {
      if (abortRef.current) {
        abortRef.current.abort();
      }
    };
  }, []);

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
