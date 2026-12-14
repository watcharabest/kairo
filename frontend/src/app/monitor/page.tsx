"use client";

import { useCallback, useEffect, useState } from "react";
import { Play, RefreshCw, Terminal } from "lucide-react";
import { AgentInspectorDrawer } from "@/components/AgentInspectorDrawer";
import { CommandBar } from "@/components/CommandBar";
import { LiveMarketTape } from "@/components/LiveMarketTape";
import { OperationsFloor } from "@/components/OperationsFloor";
import { useBinanceTicker } from "@/hooks/useBinanceTicker";
import { useLiveTelemetry } from "@/hooks/useLiveTelemetry";
import {
  getApiBaseUrl,
  getCronSecret,
  getSupabaseClient,
} from "@/lib/supabase";
import type {
  AgentId,
  AgentLiveStatus,
  BotLog,
  BotRun,
  Market,
  ScanResponse,
} from "@/lib/types";

type RealtimeStatus = "connected" | "connecting" | "standby";

const STAGE_INDEX: Record<AgentId, number> = {
  scout: 1,
  gatekeeper: 2,
  strategist: 3,
  gap_sentinel: 4,
  ml_oracle: 5,
  catalyst: 6,
};

function formatTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "--:--:--";
  return date.toLocaleTimeString("en-GB", {
    hour12: false,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function levelBadgeStyle(level: BotLog["level"]): string {
  if (level === "ERROR") return "text-[#F43F5E]";
  if (level === "WARN") return "text-[#F59E0B]";
  return "text-[#10B981]";
}

export default function MonitorPage() {
  const { tickers: cryptoTickers, connectionState: wsState } =
    useBinanceTicker();
  const {
    data: telemetry,
    agents,
    isRefreshing,
    isWakingEngine,
    refresh: refreshTelemetry,
  } = useLiveTelemetry();

  const [selectedAgentId, setSelectedAgentId] = useState<AgentId | null>(null);
  const [logs, setLogs] = useState<BotLog[]>([]);
  const [latestRun, setLatestRun] = useState<BotRun | null>(null);
  const [activePicksCount, setActivePicksCount] = useState<number>(0);
  const [rtStatus, setRtStatus] = useState<RealtimeStatus>("connecting");
  const [scanningKey, setScanningKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadInitialState = useCallback(async () => {
    const supabase = getSupabaseClient();
    if (!supabase) {
      setRtStatus("standby");
      return;
    }

    const [runsRes, logsRes, picksRes] = await Promise.all([
      supabase
        .from("kairo_bot_runs")
        .select("*")
        .order("started_at", { ascending: false })
        .limit(1),
      supabase
        .from("kairo_bot_logs")
        .select("*")
        .order("created_at", { ascending: false })
        .limit(60),
      supabase
        .from("kairo_trade_picks")
        .select("id", { count: "exact", head: true })
        .in("status", ["pending", "approved"]),
    ]);

    if (runsRes.data && runsRes.data.length > 0) {
      setLatestRun(runsRes.data[0] as BotRun);
    }
    if (logsRes.data) {
      setLogs((logsRes.data as BotLog[]).slice().reverse());
    }
    if (typeof picksRes.count === "number") {
      setActivePicksCount(picksRes.count);
    }
  }, []);

  useEffect(() => {
    void loadInitialState();

    const supabase = getSupabaseClient();
    if (!supabase) {
      setRtStatus("standby");
      return;
    }

    const channel = supabase
      .channel("kairo-logs")
      .on(
        "postgres_changes",
        { event: "INSERT", schema: "public", table: "kairo_bot_logs" },
        (payload) => {
          const incoming = payload.new as BotLog;
          setLogs((prev) => {
            if (prev.some((row) => row.id === incoming.id)) return prev;
            return [...prev.slice(-99), incoming];
          });
        }
      )
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_trade_picks" },
        () => {
          void loadInitialState();
        }
      )
      .subscribe((status) => {
        if (status === "SUBSCRIBED") {
          setRtStatus("connected");
        } else if (status === "CHANNEL_ERROR" || status === "TIMED_OUT") {
          setRtStatus("standby");
        }
      });

    return () => {
      void supabase.removeChannel(channel);
    };
  }, [loadInitialState]);

  async function triggerScan(market: Market, demoMode: boolean) {
    const key = `${demoMode ? "demo" : "live"}-${market}`;
    setScanningKey(key);
    setError(null);

    try {
      const headers: Record<string, string> = {
        "Content-Type": "application/json",
      };
      const cronSecret = getCronSecret();
      if (cronSecret) {
        headers["X-Cron-Secret"] = cronSecret;
      }

      const res = await fetch(`${getApiBaseUrl()}/jobs/scan`, {
        method: "POST",
        headers,
        body: JSON.stringify({ market, demo_mode: demoMode }),
      });

      if (!res.ok) {
        const detail = await res.text();
        throw new Error(`HTTP ${res.status}: ${detail || res.statusText}`);
      }

      const data = (await res.json()) as ScanResponse;
      setLatestRun({
        id: data.run_id,
        market: data.market,
        status: "completed",
        summary: {
          scanned: data.scanned,
          picks_created: data.picks_created,
          regime_blocked: data.regime_blocked ?? false,
          regime: data.regime ?? null,
        },
        started_at: new Date().toISOString(),
        finished_at: new Date().toISOString(),
      });

      if (!data.supabase_persisted) {
        setActivePicksCount((prev) => prev + data.picks_created);
        setLogs((prev) => [
          ...prev.slice(-98),
          {
            id: Date.now(),
            run_id: data.run_id,
            level: data.regime_blocked ? "WARN" : "INFO",
            stage: demoMode ? "demo_scan" : "live_scan",
            message: data.regime_blocked
              ? `${data.market} live scan paused by Macro Regime Gate (${data.regime?.benchmark ?? ""} BEAR).`
              : `${data.market} ${demoMode ? "demo" : "live"} scan completed (${data.scanned} scanned, ${data.picks_created} picks created).`,
            meta: { market: data.market, picks_created: data.picks_created },
            created_at: new Date().toISOString(),
          },
        ]);
      } else {
        void loadInitialState();
      }
      void refreshTelemetry();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to trigger scan";
      setError(msg);
      setLogs((prev) => [
        ...prev.slice(-98),
        {
          id: Date.now(),
          run_id: "local",
          level: "ERROR",
          stage: "scan_request",
          message: msg,
          meta: { market, demo_mode: demoMode },
          created_at: new Date().toISOString(),
        },
      ]);
    } finally {
      setScanningKey(null);
    }
  }

  const selectedAgent: AgentLiveStatus | null =
    selectedAgentId !== null
      ? agents.find((a) => a.agent_id === selectedAgentId) ?? null
      : null;

  const engineStatusLabel = scanningKey
    ? "SCANNING"
    : telemetry?.latest_run?.status
      ? telemetry.latest_run.status.toUpperCase()
      : latestRun
        ? latestRun.status.toUpperCase()
        : "STANDBY";

  const engineStatusColor = scanningKey
    ? "text-[#F59E0B]"
    : engineStatusLabel === "FAILED"
      ? "text-[#F43F5E]"
      : engineStatusLabel === "COMPLETED"
        ? "text-[#10B981]"
        : "text-[#FAFAFA]";

  return (
    <div className="space-y-4">
      {/* 1. Top Command Bar */}
      <CommandBar
        macroRegime={telemetry?.macro_regime}
        paperLedger={telemetry?.paper_ledger}
        nextPatrol={telemetry?.next_patrol}
        isWakingEngine={isWakingEngine}
        isRefreshing={isRefreshing}
        onRefresh={() => void refreshTelemetry()}
      />

      {/* 2. Live Market Tape (Binance WS Crypto + US Snapshot) */}
      <LiveMarketTape
        cryptoTickers={cryptoTickers}
        wsState={wsState}
        usQuotes={telemetry?.quote_snapshot ?? []}
      />

      {/* 3. Hero Section: 24/7 6-Agent Operations Floor */}
      <OperationsFloor
        agents={agents}
        latestRun={telemetry?.latest_run}
        selectedAgentId={selectedAgentId}
        onSelectAgent={(agent) => setSelectedAgentId(agent.agent_id)}
      />

      {/* 4. Manual Patrol Controls & Shift Summary Strip */}
      <section
        aria-label="Manual Patrol Dispatch"
        className="flex flex-col gap-3 rounded-lg border border-[#27272A] bg-[#111113] px-4 py-3.5 sm:flex-row sm:items-center sm:justify-between"
      >
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2 font-mono text-xs tabular-nums">
          <div>
            <span className="text-[10px] uppercase tracking-wider text-[#71717A]">
              Engine:{" "}
            </span>
            <span className={`font-semibold ${engineStatusColor}`}>
              {engineStatusLabel}
            </span>
          </div>
          <div>
            <span className="text-[10px] uppercase tracking-wider text-[#71717A]">
              Active Picks:{" "}
            </span>
            <span className="font-semibold text-[#FAFAFA]">
              {activePicksCount}
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            <span className="text-[10px] uppercase tracking-wider text-[#71717A]">
              Stream:
            </span>
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                rtStatus === "connected"
                  ? "bg-[#10B981]"
                  : rtStatus === "connecting"
                    ? "bg-[#F59E0B]"
                    : "bg-zinc-600"
              }`}
            />
            <span className="capitalize text-[#A1A1AA]">{rtStatus}</span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={scanningKey !== null}
            onClick={() => void triggerScan("US", false)}
            className="inline-flex items-center gap-1.5 rounded-md bg-zinc-100 px-3 py-1.5 text-xs font-semibold text-zinc-950 transition-colors duration-150 hover:bg-white active:translate-y-px disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            {scanningKey === "live-US" ? "Scanning Live US..." : "Scan Live US"}
          </button>
          <button
            type="button"
            disabled={scanningKey !== null}
            onClick={() => void triggerScan("CRYPTO", false)}
            className="inline-flex items-center gap-1.5 rounded-md border border-zinc-700 bg-[#18181B] px-3 py-1.5 text-xs font-semibold text-[#FAFAFA] transition-colors duration-150 hover:border-zinc-500 active:translate-y-px disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            {scanningKey === "live-CRYPTO"
              ? "Scanning Live Crypto..."
              : "Scan Live Crypto"}
          </button>
          <button
            type="button"
            disabled={scanningKey !== null}
            onClick={() => void triggerScan("US", true)}
            className="inline-flex items-center gap-1 rounded-md border border-[#27272A] bg-[#09090B] px-2.5 py-1.5 font-mono text-[11px] font-medium text-[#A1A1AA] transition-colors hover:border-zinc-700 hover:text-[#FAFAFA] active:translate-y-px disabled:cursor-not-allowed disabled:opacity-50"
          >
            {scanningKey === "demo-US" ? "Demo US..." : "Demo US"}
          </button>
          <button
            type="button"
            disabled={scanningKey !== null}
            onClick={() => void triggerScan("CRYPTO", true)}
            className="inline-flex items-center gap-1 rounded-md border border-[#27272A] bg-[#09090B] px-2.5 py-1.5 font-mono text-[11px] font-medium text-[#A1A1AA] transition-colors hover:border-zinc-700 hover:text-[#FAFAFA] active:translate-y-px disabled:cursor-not-allowed disabled:opacity-50"
          >
            {scanningKey === "demo-CRYPTO" ? "Demo Crypto..." : "Demo Crypto"}
          </button>
        </div>
      </section>

      {error && (
        <div
          role="alert"
          aria-live="polite"
          className="rounded-md border border-rose-500/30 bg-rose-950/30 px-3.5 py-2.5 font-mono text-xs text-[#F43F5E]"
        >
          {error}
        </div>
      )}

      {/* 5. Live Terminal Log Stream (Preserved for Task 6B.2 upgrade) */}
      <section className="overflow-hidden rounded-lg border border-[#27272A] bg-[#111113]">
        <div className="flex items-center justify-between border-b border-[#27272A] px-4 py-3">
          <div className="flex items-center gap-2">
            <Terminal className="h-4 w-4 text-[#A1A1AA]" />
            <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-[#FAFAFA]">
              Live Terminal Log Stream
            </h2>
            <span className="rounded bg-[#18181B] px-1.5 py-0.5 font-mono text-[10px] tabular-nums text-[#A1A1AA]">
              {logs.length}
            </span>
          </div>

          <button
            type="button"
            onClick={() => {
              void loadInitialState();
              void refreshTelemetry();
            }}
            className="inline-flex items-center gap-1 rounded-md border border-[#27272A] bg-[#18181B] px-2.5 py-1 font-mono text-[11px] text-[#A1A1AA] transition-colors hover:text-[#FAFAFA]"
          >
            <RefreshCw className="h-3 w-3" />
            Refresh
          </button>
        </div>

        <div className="max-h-[420px] divide-y divide-[#27272A]/70 overflow-y-auto bg-[#09090B]/60 font-mono text-xs">
          {logs.length === 0 ? (
            <div className="px-4 py-10 text-center text-xs text-[#71717A]">
              No log events yet. Trigger a US or Crypto patrol scan to stream
              live bot telemetry.
            </div>
          ) : (
            logs.map((entry) => (
              <div
                key={`${entry.id}-${entry.created_at}`}
                className="flex flex-col gap-1 px-4 py-2.5 sm:flex-row sm:items-baseline sm:gap-3"
              >
                <div className="flex shrink-0 items-center gap-2 tabular-nums">
                  <span className="text-[#71717A]">
                    {formatTime(entry.created_at)}
                  </span>
                  <span
                    className={`w-11 font-semibold ${levelBadgeStyle(entry.level)}`}
                  >
                    {entry.level}
                  </span>
                  <span className="rounded bg-[#18181B] px-1.5 py-0.5 text-[10px] text-[#A1A1AA]">
                    {entry.stage}
                  </span>
                </div>
                <p className="min-w-0 flex-1 break-words text-[#FAFAFA]">
                  {entry.message}
                </p>
              </div>
            ))
          )}
        </div>
      </section>

      {/* Glass-Box Agent Inspector Drawer */}
      <AgentInspectorDrawer
        agent={selectedAgent}
        stageNumber={
          selectedAgent ? STAGE_INDEX[selectedAgent.agent_id] : null
        }
        onClose={() => setSelectedAgentId(null)}
      />
    </div>
  );
}
