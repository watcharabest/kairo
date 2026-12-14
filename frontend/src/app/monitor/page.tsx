"use client";

import { useCallback, useEffect, useState } from "react";
import { Play, RefreshCw, Terminal } from "lucide-react";
import {
  getApiBaseUrl,
  getCronSecret,
  getSupabaseClient,
} from "@/lib/supabase";
import type { BotLog, BotRun, Market, ScanResponse } from "@/lib/types";

type RealtimeStatus = "connected" | "connecting" | "standby";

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
  const [logs, setLogs] = useState<BotLog[]>([]);
  const [latestRun, setLatestRun] = useState<BotRun | null>(null);
  const [activePicksCount, setActivePicksCount] = useState<number>(0);
  const [rtStatus, setRtStatus] = useState<RealtimeStatus>("connecting");
  const [scanningMarket, setScanningMarket] = useState<Market | null>(null);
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

  async function triggerDemoScan(market: Market) {
    setScanningMarket(market);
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
        body: JSON.stringify({ market, demo_mode: true }),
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
            level: "INFO",
            stage: "demo_scan",
            message: `${data.market} demo scan completed (${data.scanned} scanned, ${data.picks_created} picks created; local preview mode).`,
            meta: { market: data.market, picks_created: data.picks_created },
            created_at: new Date().toISOString(),
          },
        ]);
      } else {
        void loadInitialState();
      }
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
          meta: { market },
          created_at: new Date().toISOString(),
        },
      ]);
    } finally {
      setScanningMarket(null);
    }
  }

  const engineStatusLabel = scanningMarket
    ? `Scanning ${scanningMarket}`
    : latestRun
      ? latestRun.status.toUpperCase()
      : "IDLE";

  const engineStatusColor = scanningMarket
    ? "text-[#F59E0B]"
    : latestRun?.status === "failed"
      ? "text-[#F43F5E]"
      : latestRun?.status === "completed"
        ? "text-[#10B981]"
        : "text-[#FAFAFA]";

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-[#FAFAFA]">
            Real-time Monitor
          </h1>
          <p className="mt-0.5 text-xs text-[#A1A1AA]">
            Rule-based EMA20/50 scan telemetry streamed via Supabase Realtime.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={scanningMarket !== null}
            onClick={() => void triggerDemoScan("US")}
            className="inline-flex items-center gap-1.5 rounded-lg bg-zinc-100 px-3 py-2 text-xs font-semibold text-zinc-950 transition-colors duration-150 hover:bg-white disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            {scanningMarket === "US" ? "Scanning US..." : "Run US Demo Scan"}
          </button>
          <button
            type="button"
            disabled={scanningMarket !== null}
            onClick={() => void triggerDemoScan("CRYPTO")}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#27272A] bg-[#18181B] px-3 py-2 text-xs font-semibold text-[#FAFAFA] transition-colors duration-150 hover:border-zinc-600 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            {scanningMarket === "CRYPTO"
              ? "Scanning Crypto..."
              : "Run Crypto Demo Scan"}
          </button>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          aria-live="polite"
          className="rounded-lg border border-rose-500/30 bg-rose-950/30 px-3.5 py-2.5 text-xs text-[#F43F5E]"
        >
          {error}
        </div>
      )}

      <section
        aria-label="Monitor KPIs"
        className="grid grid-cols-2 gap-3 lg:grid-cols-4"
      >
        <div className="rounded-xl border border-[#27272A] bg-[#111113] p-4">
          <p className="text-[11px] font-medium uppercase tracking-wider text-[#71717A]">
            Engine Status
          </p>
          <p
            className={`mt-1.5 font-mono text-base font-semibold tabular-nums ${engineStatusColor}`}
          >
            {engineStatusLabel}
          </p>
        </div>

        <div className="rounded-xl border border-[#27272A] bg-[#111113] p-4">
          <p className="text-[11px] font-medium uppercase tracking-wider text-[#71717A]">
            Last Scan Market
          </p>
          <p className="mt-1.5 font-mono text-base font-semibold tabular-nums text-[#FAFAFA]">
            {latestRun?.market ?? "—"}
          </p>
        </div>

        <div className="rounded-xl border border-[#27272A] bg-[#111113] p-4">
          <p className="text-[11px] font-medium uppercase tracking-wider text-[#71717A]">
            Active Picks
          </p>
          <p className="mt-1.5 font-mono text-base font-semibold tabular-nums text-[#FAFAFA]">
            {activePicksCount}
          </p>
        </div>

        <div className="rounded-xl border border-[#27272A] bg-[#111113] p-4">
          <p className="text-[11px] font-medium uppercase tracking-wider text-[#71717A]">
            Realtime Connection
          </p>
          <p className="mt-1.5 flex items-center gap-2 font-mono text-base font-semibold text-[#FAFAFA]">
            <span
              className={`h-2 w-2 rounded-full ${
                rtStatus === "connected"
                  ? "bg-[#10B981]"
                  : rtStatus === "connecting"
                    ? "bg-[#F59E0B]"
                    : "bg-zinc-600"
              }`}
            />
            <span className="capitalize">{rtStatus}</span>
          </p>
        </div>
      </section>

      <section className="overflow-hidden rounded-xl border border-[#27272A] bg-[#111113]">
        <div className="flex items-center justify-between border-b border-[#27272A] px-4 py-3">
          <div className="flex items-center gap-2">
            <Terminal className="h-4 w-4 text-[#A1A1AA]" />
            <h2 className="text-xs font-semibold uppercase tracking-wider text-[#FAFAFA]">
              Live Terminal Log Stream
            </h2>
            <span className="rounded bg-[#18181B] px-1.5 py-0.5 font-mono text-[10px] tabular-nums text-[#A1A1AA]">
              {logs.length}
            </span>
          </div>

          <button
            type="button"
            onClick={() => void loadInitialState()}
            className="inline-flex items-center gap-1 rounded-md border border-[#27272A] bg-[#18181B] px-2.5 py-1 text-[11px] text-[#A1A1AA] transition-colors hover:text-[#FAFAFA]"
          >
            <RefreshCw className="h-3 w-3" />
            Refresh
          </button>
        </div>

        <div className="max-h-[460px] divide-y divide-[#27272A]/70 overflow-y-auto bg-[#09090B]/60 font-mono text-xs">
          {logs.length === 0 ? (
            <div className="px-4 py-10 text-center text-xs text-[#71717A]">
              No log events yet. Trigger a US or Crypto demo scan to stream live
              bot telemetry.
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
    </div>
  );
}
