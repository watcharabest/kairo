"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { getApiBaseUrl } from "@/lib/supabase";
import type { AgentLiveStatus, LiveTelemetryResponse } from "@/lib/types";

const POLL_INTERVAL_MS = 30_000;
const WAKE_THRESHOLD_MS = 2_200;

export const DEFAULT_AGENTS: AgentLiveStatus[] = [
  {
    agent_id: "scout",
    name: "Scout",
    role: "Market Data & Watchlist Scanner",
    state: "IDLE",
    last_active_at: null,
    last_ticker: null,
    last_market: null,
    last_formula: "",
    last_metrics: {},
    last_summary: "Standing by for next scheduled patrol.",
    pass_count: 0,
    reject_count: 0,
    alert_count: 0,
    error_count: 0,
  },
  {
    agent_id: "gatekeeper",
    name: "Gatekeeper",
    role: "Macro Regime & Breadth Filter",
    state: "IDLE",
    last_active_at: null,
    last_ticker: null,
    last_market: null,
    last_formula: "",
    last_metrics: {},
    last_summary: "Standing by for next scheduled patrol.",
    pass_count: 0,
    reject_count: 0,
    alert_count: 0,
    error_count: 0,
  },
  {
    agent_id: "strategist",
    name: "Strategist",
    role: "EMA Pullback & Entry/SL/TP Setup",
    state: "IDLE",
    last_active_at: null,
    last_ticker: null,
    last_market: null,
    last_formula: "",
    last_metrics: {},
    last_summary: "Standing by for next scheduled patrol.",
    pass_count: 0,
    reject_count: 0,
    alert_count: 0,
    error_count: 0,
  },
  {
    agent_id: "gap_sentinel",
    name: "Gap Sentinel",
    role: "ATR-Normalized Gap Guardrail",
    state: "IDLE",
    last_active_at: null,
    last_ticker: null,
    last_market: null,
    last_formula: "",
    last_metrics: {},
    last_summary: "Standing by for next scheduled patrol.",
    pass_count: 0,
    reject_count: 0,
    alert_count: 0,
    error_count: 0,
  },
  {
    agent_id: "ml_oracle",
    name: "ML Oracle",
    role: "Per-Market Pooled LightGBM Meta-Labeling",
    state: "IDLE",
    last_active_at: null,
    last_ticker: null,
    last_market: null,
    last_formula: "",
    last_metrics: {},
    last_summary: "Standing by for next scheduled patrol.",
    pass_count: 0,
    reject_count: 0,
    alert_count: 0,
    error_count: 0,
  },
  {
    agent_id: "catalyst",
    name: "Catalyst",
    role: "News/Catalyst & Final Execution / Alerting",
    state: "IDLE",
    last_active_at: null,
    last_ticker: null,
    last_market: null,
    last_formula: "",
    last_metrics: {},
    last_summary: "Standing by for next scheduled patrol.",
    pass_count: 0,
    reject_count: 0,
    alert_count: 0,
    error_count: 0,
  },
];

export function useLiveTelemetry() {
  const [data, setData] = useState<LiveTelemetryResponse | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [isRefreshing, setIsRefreshing] = useState<boolean>(false);
  const [isWakingEngine, setIsWakingEngine] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [lastUpdatedAt, setLastUpdatedAt] = useState<string | null>(null);

  const hasDataRef = useRef(false);
  const mountedRef = useRef(true);

  const fetchTelemetry = useCallback(async (manual = false) => {
    if (!mountedRef.current) return;

    if (manual || hasDataRef.current) {
      setIsRefreshing(true);
    } else {
      setIsLoading(true);
    }

    let wakeTimer: ReturnType<typeof setTimeout> | null = null;
    if (!hasDataRef.current) {
      wakeTimer = setTimeout(() => {
        if (mountedRef.current && !hasDataRef.current) {
          setIsWakingEngine(true);
        }
      }, WAKE_THRESHOLD_MS);
    }

    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 20_000);

    try {
      const res = await fetch(`${getApiBaseUrl()}/api/telemetry/live`, {
        method: "GET",
        headers: { Accept: "application/json" },
        cache: "no-store",
        signal: controller.signal,
      });

      if (!res.ok) {
        if (res.status === 502 || res.status === 503 || res.status === 504) {
          setIsWakingEngine(true);
        }
        throw new Error(`Telemetry HTTP ${res.status}`);
      }

      const payload = (await res.json()) as LiveTelemetryResponse;
      if (!mountedRef.current) return;

      hasDataRef.current = true;
      setData(payload);
      setError(null);
      setIsWakingEngine(false);
      setLastUpdatedAt(payload.generated_at || new Date().toISOString());
    } catch (err) {
      if (!mountedRef.current) return;
      const msg =
        err instanceof Error ? err.message : "Telemetry unreachable";
      // Keep previous data intact; show subtle waking state if cold-starting
      if (!hasDataRef.current) {
        setIsWakingEngine(true);
      }
      setError(msg);
    } finally {
      if (wakeTimer !== null) clearTimeout(wakeTimer);
      clearTimeout(timeoutId);
      if (mountedRef.current) {
        setIsLoading(false);
        setIsRefreshing(false);
      }
    }
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    void fetchTelemetry(false);

    const interval = setInterval(() => {
      void fetchTelemetry(false);
    }, POLL_INTERVAL_MS);

    return () => {
      mountedRef.current = false;
      clearInterval(interval);
    };
  }, [fetchTelemetry]);

  return {
    data,
    agents: data?.agents && data.agents.length > 0 ? data.agents : DEFAULT_AGENTS,
    isLoading,
    isRefreshing,
    isWakingEngine,
    error,
    lastUpdatedAt,
    refresh: () => fetchTelemetry(true),
  };
}
