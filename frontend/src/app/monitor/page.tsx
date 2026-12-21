"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AgentInspectorDrawer } from "@/components/AgentInspectorDrawer";
import { CommandBar } from "@/components/CommandBar";
import { EdgeAnalyticsPanel } from "@/components/EdgeAnalyticsPanel";
import { LiveMarketTape } from "@/components/LiveMarketTape";
import { PixelWarRoom } from "@/components/PixelWarRoom";
import { ProximityRadarPanel } from "@/components/ProximityRadarPanel";
import { FunnelTelemetryStrip } from "@/components/monitor/FunnelTelemetryStrip";
import { MistakeLabPanel } from "@/components/monitor/MistakeLabPanel";
import {
  RawTerminalAccordion,
  type RealtimeStatus,
} from "@/components/RawTerminalAccordion";
import { ReplayControlStrip } from "@/components/ReplayControlStrip";
import { useLiveMarketQuotes } from "@/hooks/useLiveMarketQuotes";
import { useLiveTelemetry } from "@/hooks/useLiveTelemetry";
import { usePatrolReplay } from "@/hooks/usePatrolReplay";
import { computeMultiTierEdgeMetrics } from "@/lib/edgeAnalytics";
import { copyTextToClipboard, formatMonitorBriefForKen } from "@/lib/kenBrief";
import {
  applyLivePricesToRadarItems,
  deriveProximityFromSignals,
  mapRadarRowToItem,
  type ProximityRadarItem,
} from "@/lib/proximityRadar";
import { getSupabaseClient } from "@/lib/supabase";
import type {
  USDeskPositionRow,
  USDeskScanRow,
} from "@/lib/usDeskMath";
import type {
  AgentId,
  AgentLiveStatus,
  AgentMemoryRow,
  BotLog,
  BotRun,
  Market,
  MarketScope,
  PaperLedgerEvent,
  ProximityRadarRow,
  ScanResponse,
  ShadowLedgerEvent,
  TradePick,
} from "@/lib/types";

const CRYPTO_RESIDUE_RE = /\b(CRYPTO|BTCUSDT|ETHUSDT|SOLUSDT|XRPUSDT|BNBUSDT|TRXUSDT)\b/i;

function isUsOnlyLog(log: BotLog): boolean {
  const meta = (log.meta ?? {}) as Record<string, unknown>;
  const metaMarket = String(meta.market ?? "").toUpperCase();
  if (metaMarket === "CRYPTO") return false;
  const tel =
    meta.telemetry && typeof meta.telemetry === "object"
      ? (meta.telemetry as Record<string, unknown>)
      : null;
  if (tel && String(tel.market ?? "").toUpperCase() === "CRYPTO") return false;
  if (CRYPTO_RESIDUE_RE.test(String(log.message ?? ""))) return false;
  return true;
}

const STAGE_INDEX: Record<AgentId, number> = {
  scout: 1,
  gatekeeper: 2,
  strategist: 3,
  gap_sentinel: 4,
  ml_oracle: 5,
  catalyst: 6,
  investment_committee: 7,
  risk_coach: 8,
};

export default function MonitorPage() {
  const [marketScope, setMarketScope] = useState<MarketScope>("US");
  const [dbRadarItems, setDbRadarItems] = useState<ProximityRadarItem[]>([]);
  const {
    data: telemetry,
    agents: liveAgents,
    latestRunsByMarket,
    activeFunnel,
    isRefreshing,
    isSyncingEngine,
    refresh: refreshTelemetry,
  } = useLiveTelemetry(marketScope);

  const [selectedAgentId, setSelectedAgentId] = useState<AgentId | null>(null);
  const [logs, setLogs] = useState<BotLog[]>([]);
  const [latestRun, setLatestRun] = useState<BotRun | null>(null);
  const [activePicksCount, setActivePicksCount] = useState<number>(0);
  const [activePicks, setActivePicks] = useState<Partial<TradePick>[]>([]);
  const [ledgerEvents, setLedgerEvents] = useState<PaperLedgerEvent[]>([]);
  const [shadowEvents, setShadowEvents] = useState<ShadowLedgerEvent[]>([]);
  const [memoryRows, setMemoryRows] = useState<AgentMemoryRow[]>([]);
  const [usDeskScan, setUsDeskScan] = useState<USDeskScanRow | null>(null);
  const [openDeskPosition, setOpenDeskPosition] = useState<USDeskPositionRow | null>(null);
  const [startingEquity, setStartingEquity] = useState<number>(10000);
  const [rtStatus, setRtStatus] = useState<RealtimeStatus>("connecting");
  const [scanningKey, setScanningKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [briefCopied, setBriefCopied] = useState<boolean>(false);
  const briefCopyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const watchSymbols = useMemo(() => {
    const syms: string[] = ["SPY"];
    if (openDeskPosition?.symbol) {
      const sym = openDeskPosition.symbol.toUpperCase();
      if (!syms.includes(sym)) syms.push(sym);
    }
    for (const q of telemetry?.quote_snapshot ?? []) {
      const sym = q.symbol?.toUpperCase();
      if (sym && !syms.includes(sym)) {
        syms.push(sym);
      }
      if (syms.length >= 6) break;
    }
    return syms;
  }, [openDeskPosition?.symbol, telemetry?.quote_snapshot]);

  const liveFeed = useLiveMarketQuotes({
    symbols: watchSymbols,
    includeSeries: false,
    enabled: true,
  });

  const livePricesBySymbol = useMemo(() => {
    const out: Record<string, number> = {};
    for (const quote of telemetry?.quote_snapshot ?? []) {
      if (
        quote?.symbol &&
        typeof quote.price === "number" &&
        Number.isFinite(quote.price)
      ) {
        out[quote.symbol.toUpperCase()] = quote.price;
      }
    }
    for (const [sym, lq] of Object.entries(liveFeed.quotes)) {
      if (Number.isFinite(lq.price) && lq.price > 0) {
        out[sym.toUpperCase()] = lq.price;
      }
    }
    return out;
  }, [telemetry?.quote_snapshot, liveFeed.quotes]);

  useEffect(() => {
    return () => {
      if (briefCopyTimerRef.current !== null) {
        clearTimeout(briefCopyTimerRef.current);
      }
    };
  }, []);

  const metricsByTier = useMemo(
    () =>
      computeMultiTierEdgeMetrics({
        operatorEvents: ledgerEvents,
        shadowEvents,
        operatorStartingEquity: startingEquity,
        shadowStartingEquity: 10000,
      }),
    [ledgerEvents, shadowEvents, startingEquity]
  );
  const edgeMetrics = metricsByTier.OPERATOR;

  const handleCopyMonitorBrief = useCallback(async () => {
    const brief = formatMonitorBriefForKen(telemetry, [], edgeMetrics);
    const ok = await copyTextToClipboard(brief);
    if (!ok) {
      setError("Clipboard access denied by browser.");
      return;
    }
    setBriefCopied(true);
    if (briefCopyTimerRef.current !== null) {
      clearTimeout(briefCopyTimerRef.current);
    }
    briefCopyTimerRef.current = setTimeout(() => {
      setBriefCopied(false);
    }, 2000);
  }, [telemetry, edgeMetrics]);

  const loadInitialState = useCallback(async () => {
    const supabase = getSupabaseClient();
    if (!supabase) {
      setRtStatus("standby");
      return;
    }

    const [
      runsRes,
      logsRes,
      picksRes,
      radarRes,
      ledgerRes,
      shadowRes,
      memoryRes,
      riskRes,
      deskScanRes,
      deskPosRes,
    ] = await Promise.all([
      supabase
        .from("kairo_bot_runs")
        .select("*")
        .eq("market", "US")
        .order("started_at", { ascending: false })
        .limit(1),
      supabase
        .from("kairo_bot_logs")
        .select("*")
        .order("created_at", { ascending: false })
        .limit(60),
      supabase
        .from("kairo_trade_picks")
        .select(
          "id, symbol, market, strategy, strategy_name, entry_low, entry_high, stop_loss, target_price, last_watched_price, live_price_at_check, status, created_at, last_watched_at",
          { count: "exact" }
        )
        .eq("market", "US")
        .in("status", ["pending", "approved"])
        .order("created_at", { ascending: false })
        .limit(20),
      supabase
        .from("kairo_proximity_radar")
        .select("*")
        .eq("market", "US")
        .order("regime_aligned", { ascending: false })
        .order("proximity_score", { ascending: false })
        .limit(5),
      supabase
        .from("kairo_paper_ledger")
        .select("*")
        .order("created_at", { ascending: true })
        .limit(1000),
      supabase
        .from("kairo_shadow_ledger")
        .select("*")
        .neq("asset_class", "CRYPTO")
        .order("created_at", { ascending: false })
        .limit(1000),
      supabase
        .from("kairo_agent_memory")
        .select("*")
        .neq("asset_class", "CRYPTO")
        .order("created_at", { ascending: false })
        .limit(200),
      supabase.from("kairo_risk_state").select("starting_equity").limit(1),
      supabase
        .from("kairo_us_desk_scans")
        .select("*")
        .order("created_at", { ascending: false })
        .limit(1),
      supabase
        .from("kairo_us_desk_positions")
        .select("*")
        .in("status", ["OPEN", "EXIT_SIGNALED"])
        .order("opened_at", { ascending: false })
        .limit(1),
    ]);

    if (runsRes.data && runsRes.data.length > 0) {
      setLatestRun(runsRes.data[0] as BotRun);
    }
    if (logsRes.data) {
      setLogs((logsRes.data as BotLog[]).filter(isUsOnlyLog).slice().reverse());
    }
    if (picksRes.data) {
      setActivePicks(picksRes.data as Partial<TradePick>[]);
    }
    if (typeof picksRes.count === "number") {
      setActivePicksCount(picksRes.count);
    }
    if (radarRes.data) {
      setDbRadarItems(
        (radarRes.data as ProximityRadarRow[]).map((row) =>
          mapRadarRowToItem(row)
        )
      );
    }
    if (ledgerRes.data) {
      setLedgerEvents(ledgerRes.data as PaperLedgerEvent[]);
    }
    if (shadowRes.data) {
      setShadowEvents((shadowRes.data as ShadowLedgerEvent[]).slice().reverse());
    }
    if (memoryRes.data) {
      setMemoryRows(memoryRes.data as AgentMemoryRow[]);
    }
    if (riskRes.data && riskRes.data.length > 0) {
      const eq = Number(
        (riskRes.data[0] as { starting_equity?: number }).starting_equity ?? 10000
      );
      if (Number.isFinite(eq) && eq > 0) setStartingEquity(eq);
    }
    if (deskScanRes.data && deskScanRes.data.length > 0) {
      setUsDeskScan(deskScanRes.data[0] as USDeskScanRow);
    } else {
      setUsDeskScan(null);
    }
    if (deskPosRes.data && deskPosRes.data.length > 0) {
      setOpenDeskPosition(deskPosRes.data[0] as USDeskPositionRow);
    } else {
      setOpenDeskPosition(null);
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
          if (!isUsOnlyLog(incoming)) return;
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
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_proximity_radar" },
        () => {
          void loadInitialState();
        }
      )
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_paper_ledger" },
        () => {
          void loadInitialState();
        }
      )
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_shadow_ledger" },
        () => {
          void loadInitialState();
        }
      )
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_agent_memory" },
        () => {
          void loadInitialState();
        }
      )
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_us_desk_scans" },
        () => {
          void loadInitialState();
        }
      )
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_us_desk_positions" },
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
      const res = await fetch("/api/dispatch-patrol", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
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

  const radarItems = useMemo(() => {
    const usDbRadar = dbRadarItems.filter((item) => item.market !== "CRYPTO");
    if (usDbRadar.length > 0) {
      return applyLivePricesToRadarItems(
        usDbRadar,
        livePricesBySymbol,
        5,
        telemetry?.macro_regime
      );
    }
    return deriveProximityFromSignals({
      picks: activePicks.filter((p) => p.market !== "CRYPTO"),
      livePricesBySymbol,
      macroRegime: telemetry?.macro_regime,
      limit: 5,
    });
  }, [
    dbRadarItems,
    activePicks,
    livePricesBySymbol,
    telemetry?.macro_regime,
  ]);

  const replay = usePatrolReplay({
    agents: liveAgents,
    latestRun: telemetry?.latest_run,
    funnel: activeFunnel,
    usDeskScan,
    openDeskPosition,
    macroRegime: telemetry?.macro_regime,
    radarItems,
    memoryRows,
  });

  const displayedAgents = replay.isReplayActive
    ? replay.replayAgents
    : liveAgents;

  const displayedLatestRun = replay.isReplayActive
    ? replay.replayLatestRun
    : telemetry?.latest_run;

  const selectedAgent: AgentLiveStatus | null =
    selectedAgentId !== null
      ? displayedAgents.find((a) => a.agent_id === selectedAgentId) ?? null
      : null;

  const engineStatusLabel = scanningKey
    ? "SCANNING"
    : telemetry?.latest_run?.status
      ? telemetry.latest_run.status.toUpperCase()
      : latestRun
        ? latestRun.status.toUpperCase()
        : "STANDBY";

  const engineStatusColor = scanningKey
    ? "text-kairo-caution"
    : engineStatusLabel === "FAILED"
      ? "text-kairo-negative"
      : engineStatusLabel === "COMPLETED"
        ? "text-kairo-positive"
        : "text-kairo-ink";

  return (
    <div className="space-y-4 overflow-x-hidden">
      {/* 1. Top Command Bar */}
      <CommandBar
        macroRegime={telemetry?.macro_regime}
        paperLedger={telemetry?.paper_ledger}
        nextPatrol={telemetry?.next_patrol}
        isSyncingEngine={isSyncingEngine}
        isRefreshing={isRefreshing}
        onRefresh={() => {
          void loadInitialState();
          void refreshTelemetry();
        }}
        onCopyBrief={() => void handleCopyMonitorBrief()}
        briefCopied={briefCopied}
      />

      {/* 2. US Equities Snapshot Tape (Single shared liveFeed) */}
      <LiveMarketTape
        usQuotes={telemetry?.quote_snapshot ?? []}
        liveFeedOverride={{
          quotes: liveFeed.quotes,
          session: liveFeed.session,
          lastFetchedAt: liveFeed.lastFetchedAt,
        }}
      />

      {/* 3. Step-by-Step Replay Control Strip (Active Only in Replay Mode) */}
      {replay.isReplayActive && (
        <ReplayControlStrip
          selectedMarket={replay.selectedMarket}
          source={replay.source}
          isLoading={replay.isLoading}
          isPlaying={replay.isPlaying}
          currentStepIndex={replay.currentStepIndex}
          totalSteps={replay.totalSteps}
          speedMs={replay.speedMs}
          activeEvent={replay.activeEvent}
          onSwitchMarket={replay.switchMarket}
          onTogglePlay={replay.togglePlay}
          onStepPrev={replay.stepPrev}
          onStepNext={replay.stepNext}
          onReset={replay.resetReplay}
          onSetSpeed={replay.setSpeed}
          onExit={replay.exitReplay}
        />
      )}

      {/* 4. Hero Section: 24/7 Living Pixel-Art War Room + Compact Unit Strip */}
      <PixelWarRoom
        agents={displayedAgents}
        latestRun={displayedLatestRun}
        latestRunsByMarket={latestRunsByMarket}
        marketScope={marketScope}
        onChangeMarketScope={setMarketScope}
        macroRegime={telemetry?.macro_regime}
        cryptoTickers={[]}
        wsState="offline"
        radarItems={radarItems}
        activePicks={activePicks.filter((p) => p.market !== "CRYPTO")}
        livePricesBySymbol={livePricesBySymbol}
        killSwitchActive={telemetry?.paper_ledger?.kill_switch_active ?? false}
        openPositionsCount={telemetry?.paper_ledger?.open_positions_count ?? 0}
        selectedAgentId={selectedAgentId}
        isReplayMode={replay.isReplayActive}
        replayStepIndex={replay.currentStepIndex}
        activeEvent={replay.activeEvent}
        scanningKey={scanningKey}
        funnel={activeFunnel}
        usDeskScan={usDeskScan}
        openDeskPosition={openDeskPosition}
        memoryRows={memoryRows}
        marketSession={liveFeed.session}
        onSelectAgent={(agent) => setSelectedAgentId(agent.agent_id)}
        onDispatchPatrol={(market) => void triggerScan(market, false)}
        onEnterReplay={(market) => replay.enterReplay(market)}
      />

      {/* 4.25. Full-Funnel Scan Telemetry Strip & Near-Miss Diagnostics */}
      <FunnelTelemetryStrip funnel={activeFunnel} marketScope={marketScope} />

      {error && (
        <div
          role="alert"
          aria-live="polite"
          className="rounded-md border border-kairo-negative/35 bg-kairo-negative/10 px-3.5 py-2.5 font-mono text-xs text-kairo-negative"
        >
          {error}
        </div>
      )}

      {/* 4.5 & 5. Lower Desktop Split Deck */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12 xl:items-start">
        <div className="min-w-0 space-y-4 xl:col-span-7">
          <ProximityRadarPanel items={radarItems} />
          <MistakeLabPanel memoryRows={memoryRows} />
        </div>
        <div className="min-w-0 space-y-4 xl:col-span-5">
          <EdgeAnalyticsPanel
            metrics={edgeMetrics}
            metricsByTier={metricsByTier}
          />
          <RawTerminalAccordion
            logs={logs}
            rtStatus={rtStatus}
            engineStatusLabel={engineStatusLabel}
            engineStatusColor={engineStatusColor}
            activePicksCount={activePicksCount}
            scanningKey={scanningKey}
            onTriggerScan={(market, demoMode) => void triggerScan(market, demoMode)}
            onEnterReplay={(market) => replay.enterReplay(market)}
            onRefresh={() => {
              void loadInitialState();
              void refreshTelemetry();
            }}
          />
        </div>
      </div>

      {/* Glass-Box Agent Inspector Drawer (Works in Both Live & Replay Mode) */}
      <AgentInspectorDrawer
        agent={selectedAgent}
        stageNumber={
          selectedAgent ? STAGE_INDEX[selectedAgent.agent_id] : null
        }
        macroRegime={telemetry?.macro_regime}
        usDeskScan={usDeskScan}
        openDeskPosition={openDeskPosition}
        livePricesBySymbol={livePricesBySymbol}
        memoryRows={memoryRows}
        funnel={activeFunnel}
        radarItems={radarItems}
        onClose={() => setSelectedAgentId(null)}
      />
    </div>
  );
}
