"use client";

import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { ArrowRightLeft, Coffee, Play, RefreshCw, ShieldCheck } from "lucide-react";
import { AgentInspectorDrawer } from "@/components/AgentInspectorDrawer";
import { ReplayControlStrip } from "@/components/ReplayControlStrip";
import { LivingOfficeCanvas } from "@/components/office/LivingOfficeCanvas";
import { OfficeTelemetryDeck } from "@/components/office/OfficeTelemetryDeck";
import { deriveOfficeContext } from "@/components/office/officeEngine";
import { AGENT_SPRITE_META } from "@/components/office/sprites";
import {
  PIPELINE_ORDER,
  type OfficeAgentHudSummary,
  type OfficeModeOverride,
  type OfficeTelemetrySnapshot,
} from "@/components/office/types";
import type { RealtimeStatus } from "@/components/RawTerminalAccordion";
import { useLiveMarketQuotes } from "@/hooks/useLiveMarketQuotes";
import { useLiveTelemetry } from "@/hooks/useLiveTelemetry";
import { usePatrolReplay } from "@/hooks/usePatrolReplay";
import { computeMultiTierEdgeMetrics } from "@/lib/edgeAnalytics";
import {
  DEFAULT_AGENT_PERSONAS,
  buildFallbackRoundtable,
  moodToneClass,
  type AgentPersonaRow,
  type AgentReflectionRow,
  type HaaSleeveSnapshotRow,
  type OfficeRoundtableRow,
} from "@/lib/livingMinds";
import {
  applyLivePricesToRadarItems,
  deriveProximityFromSignals,
  mapRadarRowToItem,
  type ProximityRadarItem,
} from "@/lib/proximityRadar";
import { getSupabaseClient } from "@/lib/supabase";
import type {
  AgentId,
  AgentLiveStatus,
  AgentMemoryRow,
  BotLog,
  BotRun,
  Market,
  PaperLedgerEvent,
  ProximityRadarRow,
  ScanResponse,
  ShadowLedgerEvent,
  TradePick,
} from "@/lib/types";
import type {
  USDeskCandidateRow,
  USDeskPositionRow,
  USDeskScanRow,
} from "@/lib/usDeskMath";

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

function activityLabel(activity: string | undefined): string {
  switch (activity) {
    case "COFFEE_SIP":
      return "COFFEE";
    case "IDLE_LOUNGE":
      return "LOUNGE";
    case "WALKING_TO_DESK":
      return "TO DESK";
    case "TYPING_AT_DESK":
      return "WORKING";
    case "WALKING_HANDOFF":
    case "DELIVERING_HANDOFF":
      return "HANDOFF";
    case "WALKING_TO_LOUNGE":
      return "TO LOUNGE";
    default:
      return "STANDBY";
  }
}

function OfficePageInner() {
  const searchParams = useSearchParams();
  const demoParam = searchParams.get("demo");
  const initialOverride: OfficeModeOverride =
    demoParam === "active" ? "active" : demoParam === "cash" ? "cash" : "live";

  const {
    data: telemetry,
    agents: liveAgents,
    activeFunnel,
    isRefreshing,
    refresh: refreshTelemetry,
  } = useLiveTelemetry("US");

  const [modeOverride, setModeOverride] = useState<OfficeModeOverride>(initialOverride);
  const [selectedAgentId, setSelectedAgentId] = useState<AgentId | null>(null);
  const [handoffSignal, setHandoffSignal] = useState(0);
  const [hudSummaries, setHudSummaries] = useState<OfficeAgentHudSummary[]>([]);
  const [usDeskScan, setUsDeskScan] = useState<USDeskScanRow | null>(null);
  const [cashRadarCandidates, setCashRadarCandidates] = useState<USDeskCandidateRow[]>([]);
  const [openDeskPosition, setOpenDeskPosition] = useState<USDeskPositionRow | null>(null);
  const [dbRadarItems, setDbRadarItems] = useState<ProximityRadarItem[]>([]);
  const [memoryRows, setMemoryRows] = useState<AgentMemoryRow[]>([]);
  const [personas, setPersonas] = useState<Partial<Record<AgentId, AgentPersonaRow>>>(
    DEFAULT_AGENT_PERSONAS
  );
  const [reflections, setReflections] = useState<AgentReflectionRow[]>([]);
  const [roundtableRows, setRoundtableRows] = useState<OfficeRoundtableRow[]>([]);
  const [haaSnapshot, setHaaSnapshot] = useState<HaaSleeveSnapshotRow | null>(null);
  const [logs, setLogs] = useState<BotLog[]>([]);
  const [latestRun, setLatestRun] = useState<BotRun | null>(null);
  const [activePicks, setActivePicks] = useState<Partial<TradePick>[]>([]);
  const [activePicksCount, setActivePicksCount] = useState<number>(0);
  const [ledgerEvents, setLedgerEvents] = useState<PaperLedgerEvent[]>([]);
  const [shadowEvents, setShadowEvents] = useState<ShadowLedgerEvent[]>([]);
  const [startingEquity, setStartingEquity] = useState<number>(10000);
  const [rtStatus, setRtStatus] = useState<RealtimeStatus>("connecting");
  const [scanningKey, setScanningKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (demoParam === "active") setModeOverride("active");
    else if (demoParam === "cash") setModeOverride("cash");
  }, [demoParam]);

  const watchSymbols = useMemo(() => {
    const syms: string[] = ["SPY"];
    if (openDeskPosition?.symbol) {
      const s = openDeskPosition.symbol.toUpperCase();
      if (!syms.includes(s)) syms.push(s);
    }
    for (const c of cashRadarCandidates.slice(0, 4)) {
      const s = c.symbol?.toUpperCase();
      if (s && !syms.includes(s)) syms.push(s);
    }
    return syms;
  }, [openDeskPosition?.symbol, cashRadarCandidates]);

  const liveFeed = useLiveMarketQuotes({
    symbols: watchSymbols,
    includeSeries: false,
    enabled: true,
  });

  const livePricesBySymbol = useMemo(() => {
    const out: Record<string, number> = {};
    for (const q of telemetry?.quote_snapshot ?? []) {
      if (q?.symbol && typeof q.price === "number" && Number.isFinite(q.price)) {
        out[q.symbol.toUpperCase()] = q.price;
      }
    }
    for (const [sym, lq] of Object.entries(liveFeed.quotes)) {
      if (Number.isFinite(lq.price) && lq.price > 0) {
        out[sym.toUpperCase()] = lq.price;
      }
    }
    return out;
  }, [telemetry?.quote_snapshot, liveFeed.quotes]);

  const loadOfficeData = useCallback(async () => {
    const supabase = getSupabaseClient();
    if (!supabase) {
      setRtStatus("standby");
      return;
    }

    const [
      scanRes,
      posRes,
      radarRes,
      memRes,
      runsRes,
      logsRes,
      picksRes,
      ledgerRes,
      shadowRes,
      riskRes,
      personasRes,
      reflectionsRes,
      roundtableRes,
      haaRes,
    ] = await Promise.all([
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
      supabase
        .from("kairo_proximity_radar")
        .select("*")
        .eq("market", "US")
        .order("regime_aligned", { ascending: false })
        .order("proximity_score", { ascending: false })
        .limit(5),
      supabase
        .from("kairo_agent_memory")
        .select("*")
        .neq("asset_class", "CRYPTO")
        .order("created_at", { ascending: false })
        .limit(200),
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
      supabase.from("kairo_risk_state").select("starting_equity").limit(1),
      supabase.from("kairo_agent_personas").select("*").order("stage", { ascending: true }),
      supabase
        .from("kairo_agent_reflections")
        .select("*")
        .order("importance_score", { ascending: false })
        .order("created_at", { ascending: false })
        .limit(120),
      supabase
        .from("kairo_office_roundtable")
        .select("*")
        .order("session_date", { ascending: false })
        .order("sequence_no", { ascending: true })
        .limit(33),
      supabase
        .from("kairo_haa_sleeve_snapshots")
        .select("*")
        .order("as_of_date", { ascending: false })
        .limit(1),
    ]);

    if (scanRes.data && scanRes.data.length > 0) {
      const scan = scanRes.data[0] as USDeskScanRow;
      setUsDeskScan(scan);
      const candRes = await supabase
        .from("kairo_us_desk_candidates")
        .select("*")
        .eq("scan_id", scan.id)
        .order("rank", { ascending: true })
        .limit(5);
      if (candRes.data) {
        setCashRadarCandidates(candRes.data as USDeskCandidateRow[]);
      }
    } else {
      setUsDeskScan(null);
      setCashRadarCandidates([]);
    }

    if (posRes.data && posRes.data.length > 0) {
      setOpenDeskPosition(posRes.data[0] as USDeskPositionRow);
    } else {
      setOpenDeskPosition(null);
    }

    if (radarRes.data) {
      setDbRadarItems(
        (radarRes.data as ProximityRadarRow[]).map((row) => mapRadarRowToItem(row))
      );
    }

    if (memRes.data) {
      setMemoryRows(memRes.data as AgentMemoryRow[]);
    }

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
    if (ledgerRes.data) {
      setLedgerEvents(ledgerRes.data as PaperLedgerEvent[]);
    }
    if (shadowRes.data) {
      setShadowEvents((shadowRes.data as ShadowLedgerEvent[]).slice().reverse());
    }
    if (riskRes.data && riskRes.data.length > 0) {
      const eq = Number(
        (riskRes.data[0] as { starting_equity?: number }).starting_equity ?? 10000
      );
      if (Number.isFinite(eq) && eq > 0) setStartingEquity(eq);
    }
    if (!personasRes.error && personasRes.data && personasRes.data.length > 0) {
      const map: Partial<Record<AgentId, AgentPersonaRow>> = { ...DEFAULT_AGENT_PERSONAS };
      for (const row of personasRes.data as AgentPersonaRow[]) {
        map[row.agent_id] = row;
      }
      setPersonas(map);
    }
    if (!reflectionsRes.error && reflectionsRes.data) {
      setReflections(reflectionsRes.data as AgentReflectionRow[]);
    }
    if (!roundtableRes.error && roundtableRes.data) {
      setRoundtableRows(roundtableRes.data as OfficeRoundtableRow[]);
    }
    if (!haaRes.error && haaRes.data && haaRes.data.length > 0) {
      setHaaSnapshot(haaRes.data[0] as HaaSleeveSnapshotRow);
    }
  }, []);

  useEffect(() => {
    void loadOfficeData();
    const supabase = getSupabaseClient();
    if (!supabase) {
      setRtStatus("standby");
      return;
    }

    const channel = supabase
      .channel("kairo-office-live")
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_us_desk_scans" },
        () => void loadOfficeData()
      )
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_us_desk_positions" },
        () => void loadOfficeData()
      )
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_us_desk_candidates" },
        () => void loadOfficeData()
      )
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
        () => void loadOfficeData()
      )
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_proximity_radar" },
        () => void loadOfficeData()
      )
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_paper_ledger" },
        () => void loadOfficeData()
      )
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_shadow_ledger" },
        () => void loadOfficeData()
      )
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_agent_memory" },
        () => void loadOfficeData()
      )
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_office_roundtable" },
        () => void loadOfficeData()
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
  }, [loadOfficeData]);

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
      } else {
        void loadOfficeData();
      }
      void refreshTelemetry();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to trigger scan";
      setError(msg);
    } finally {
      setScanningKey(null);
    }
  }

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

  const radarItems = useMemo(() => {
    const usDbRadar = dbRadarItems.filter((i) => i.market !== "CRYPTO");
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
  }, [dbRadarItems, activePicks, livePricesBySymbol, telemetry?.macro_regime]);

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

  const displayedAgents = replay.isReplayActive ? replay.replayAgents : liveAgents;

  const snapshot: OfficeTelemetrySnapshot = useMemo(
    () => ({
      agents: displayedAgents,
      usDeskScan,
      cashRadarCandidates,
      openDeskPosition,
      macroRegime: telemetry?.macro_regime ?? null,
      funnel: activeFunnel,
      latestRun: telemetry?.latest_run ?? null,
      memoryRows,
      marketSession: liveFeed.session,
      livePricesBySymbol,
      modeOverride,
      isReplayMode: replay.isReplayActive,
      activeEvent: replay.activeEvent,
      scanningKey: null,
      personas,
      reflections,
      roundtableRows:
        roundtableRows.length > 0
          ? roundtableRows
          : buildFallbackRoundtable(
              usDeskScan?.desk_status ?? "CASH",
              usDeskScan?.universe_count ?? 722,
              {
                close: usDeskScan?.spy_close ?? telemetry?.macro_regime?.us?.close ?? null,
                ema20: usDeskScan?.spy_ema20 ?? null,
                ema30: usDeskScan?.spy_ema30 ?? telemetry?.macro_regime?.us?.ema30 ?? null,
                ema90: usDeskScan?.spy_ema90 ?? telemetry?.macro_regime?.us?.ema90 ?? null,
              }
            ),
      haaSnapshot,
    }),
    [
      displayedAgents,
      usDeskScan,
      cashRadarCandidates,
      openDeskPosition,
      telemetry?.macro_regime,
      telemetry?.latest_run,
      activeFunnel,
      memoryRows,
      liveFeed.session,
      livePricesBySymbol,
      modeOverride,
      replay.isReplayActive,
      replay.activeEvent,
      personas,
      reflections,
      roundtableRows,
      haaSnapshot,
    ]
  );

  const derived = useMemo(() => deriveOfficeContext(snapshot), [snapshot]);

  const hudMap = useMemo(
    () => new Map<AgentId, OfficeAgentHudSummary>(hudSummaries.map((h) => [h.id, h])),
    [hudSummaries]
  );

  const selectedAgent: AgentLiveStatus | null =
    selectedAgentId !== null
      ? displayedAgents.find((a) => a.agent_id === selectedAgentId) ?? null
      : null;

  const effectiveRoundtable =
    roundtableRows.length > 0
      ? roundtableRows
      : buildFallbackRoundtable(
          usDeskScan?.desk_status ?? "CASH",
          usDeskScan?.universe_count ?? 722,
          {
            close: usDeskScan?.spy_close ?? telemetry?.macro_regime?.us?.close ?? null,
            ema20: usDeskScan?.spy_ema20 ?? null,
            ema30: usDeskScan?.spy_ema30 ?? telemetry?.macro_regime?.us?.ema30 ?? null,
            ema90: usDeskScan?.spy_ema90 ?? telemetry?.macro_regime?.us?.ema90 ?? null,
          }
        );
  const latestDebates = effectiveRoundtable.filter((r) => r.entry_type === "DEBATE").slice(0, 3);
  const latestThoughtByAgent = useMemo(() => {
    const map = new Map<AgentId, OfficeRoundtableRow>();
    for (const row of effectiveRoundtable) {
      if (row.entry_type === "THOUGHT" && !map.has(row.agent_id)) {
        map.set(row.agent_id, row);
      }
    }
    return map;
  }, [effectiveRoundtable]);
  const cashRadarSymbols = useMemo(
    () => cashRadarCandidates.map((c) => c.symbol).filter(Boolean),
    [cashRadarCandidates]
  );

  const modeToneClass =
    derived.mode === "ACTIVE_SCAN"
      ? "kairo-tone-info"
      : derived.mode === "POSITION_GUARD"
        ? "kairo-tone-positive"
        : "kairo-tone-caution";

  return (
    <div className="space-y-4 overflow-x-hidden">
      {/* Header & Mode Controls */}
      <section className="kairo-bento-card rounded-xl p-4 sm:p-5">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span
                className={`inline-flex items-center gap-1.5 rounded border px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-[0.12em] ${modeToneClass}`}
              >
                {derived.mode === "CASH_STANDBY" || derived.mode === "MARKET_CLOSED" ? (
                  <Coffee className="h-3 w-3" aria-hidden="true" />
                ) : (
                  <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                )}
                {derived.modeBadge}
              </span>
              <span
                translate="no"
                className="rounded border border-kairo-border bg-kairo-elevated px-2 py-0.5 font-mono text-[10px] font-medium text-kairo-ink-secondary tabular-nums"
              >
                U2_EXPANDED_ATR2 | {derived.universeCount}
              </span>
              {derived.spyClose !== null && derived.spyEma90 !== null && (
                <span className="rounded border border-kairo-border bg-kairo-elevated px-2 py-0.5 font-mono text-[10px] text-kairo-ink-secondary tabular-nums">
                  SPY ${derived.spyClose.toFixed(2)} | EMA90 ${derived.spyEma90.toFixed(2)}
                </span>
              )}
            </div>
            <h1 className="mt-1.5 text-xl font-semibold tracking-tight text-kairo-ink">
              Kairo Pixel Office
            </h1>
            <p className="mt-0.5 text-xs text-kairo-ink-secondary">
              Living top-down Studio and Lounge floorplan driven by live US Conviction Desk telemetry. Click any agent or desk to inspect logs and metrics.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Mode Preview Switch */}
            <div
              role="group"
              aria-label="Office behavior mode"
              className="inline-flex rounded-lg border border-kairo-border bg-kairo-elevated p-0.5 font-mono text-[10px]"
            >
              {(
                [
                  { id: "live", label: "LIVE" },
                  { id: "active", label: "SCAN" },
                  { id: "cash", label: "LOUNGE" },
                ] as const
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  aria-pressed={modeOverride === opt.id}
                  onClick={() => setModeOverride(opt.id)}
                  className={`rounded-md px-2.5 py-1.5 font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold ${
                    modeOverride === opt.id
                      ? "bg-kairo-card text-kairo-ink shadow-xs"
                      : "text-kairo-ink-secondary hover:text-kairo-ink"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <button
              type="button"
              onClick={() => {
                if (modeOverride === "cash") setModeOverride("active");
                setHandoffSignal((n) => n + 1);
              }}
              className="inline-flex min-h-[34px] items-center gap-1.5 rounded-lg border border-kairo-border bg-kairo-elevated px-3 py-1.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-kairo-ink transition-colors hover:border-kairo-gold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold"
            >
              <ArrowRightLeft className="h-3.5 w-3.5 text-kairo-gold" aria-hidden="true" />
              Handoff
            </button>

            <button
              type="button"
              onClick={() => replay.enterReplay("US")}
              className="inline-flex min-h-[34px] items-center gap-1.5 rounded-lg border border-kairo-border bg-kairo-elevated px-3 py-1.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-kairo-info transition-colors hover:border-kairo-info focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold"
            >
              <Play className="h-3 w-3" aria-hidden="true" />
              Replay
            </button>

            <button
              type="button"
              onClick={() => {
                void loadOfficeData();
                void refreshTelemetry();
              }}
              aria-label="Refresh office telemetry"
              className="inline-flex min-h-[34px] min-w-[34px] items-center justify-center rounded-lg border border-kairo-border bg-kairo-elevated p-1.5 text-kairo-ink-secondary transition-colors hover:border-kairo-gold hover:text-kairo-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${isRefreshing ? "animate-spin" : ""}`}
                aria-hidden="true"
              />
            </button>
          </div>
        </div>
      </section>

      {/* Replay Controls */}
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

      {/* Living 2D Pixel Office Canvas */}
      <LivingOfficeCanvas
        snapshot={snapshot}
        selectedAgentId={selectedAgentId}
        handoffSignal={handoffSignal}
        onSelectAgent={(id) => setSelectedAgentId(id)}
        onHudUpdate={setHudSummaries}
      />

      {/* Compact 8-Agent Roster Grid */}
      <section aria-label="Kairo 8-Agent Roster" className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
        {PIPELINE_ORDER.map((agentId) => {
          const agent = displayedAgents.find((a) => a.agent_id === agentId);
          const meta = AGENT_SPRITE_META[agentId];
          const hud = hudMap.get(agentId);
          const selected = selectedAgentId === agentId;
          const zone = hud?.zone ?? (derived.mode === "ACTIVE_SCAN" ? "STUDIO" : "LOUNGE");

          return (
            <button
              key={agentId}
              type="button"
              onClick={() => setSelectedAgentId(agentId)}
              aria-pressed={selected}
              className={`kairo-bento-card flex flex-col justify-between rounded-lg p-3 text-left transition-[border-color,transform] duration-150 active:scale-[0.98] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold ${
                selected ? "border-kairo-gold" : ""
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <div className="flex min-w-0 items-center gap-2">
                  <span
                    className="h-2.5 w-2.5 shrink-0 rounded-full"
                    style={{ backgroundColor: meta.accent }}
                    aria-hidden="true"
                  />
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono text-[9px] font-semibold text-kairo-ink-muted tabular-nums">
                        {meta.code}
                      </span>
                      <span className="truncate text-xs font-semibold text-kairo-ink">
                        {agent?.name ?? meta.name}
                      </span>
                    </div>
                    <p className="truncate text-[10px] text-kairo-ink-muted">
                      {meta.roleShort}
                    </p>
                  </div>
                </div>
                <span className="shrink-0 rounded border border-kairo-border bg-kairo-elevated px-1.5 py-0.5 font-mono text-[9px] font-semibold text-kairo-ink-secondary">
                  {zone}
                </span>
              </div>

              <div className="mt-2.5 flex items-center justify-between gap-2 border-t border-kairo-border/70 pt-2 font-mono text-[10px]">
                <span className="truncate text-kairo-ink-secondary">
                  {agent?.last_ticker ?? activityLabel(hud?.activity)}
                </span>
                <span
                  className={`shrink-0 rounded border px-1 py-0.5 text-[9px] font-semibold uppercase ${moodToneClass(
                    latestThoughtByAgent.get(agentId)?.mood ?? personas[agentId]?.default_mood
                  )}`}
                >
                  {latestThoughtByAgent.get(agentId)?.mood ?? personas[agentId]?.default_mood ?? "CALM"}
                </span>
              </div>
            </button>
          );
        })}
      </section>

      {/* Persisted Daily Roundtable & Debates (0 Live API Calls) */}
      <section
        aria-label="Daily Roundtable and Debates"
        data-testid="office-roundtable-section"
        className="kairo-bento-card rounded-xl p-4 sm:p-5"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-kairo-border pb-2.5">
          <div>
            <h2 className="font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-gold">
              Daily Roundtable &amp; Debates
            </h2>
            <p className="mt-0.5 text-xs text-kairo-ink-muted">
              Replaying persisted Flash Lite thoughts and peer debates with zero live API calls on page load.
            </p>
          </div>
          <span className="rounded border border-kairo-border bg-kairo-elevated px-2 py-0.5 font-mono text-[9px] font-semibold uppercase tracking-wider text-kairo-ink-secondary">
            PERSISTED · 0 LIVE CALLS
          </span>
        </div>

        <div className="mt-3 grid grid-cols-1 gap-2.5 md:grid-cols-3">
          {(latestDebates.length > 0 ? latestDebates : effectiveRoundtable.slice(0, 3)).map((entry) => {
            const speakerA = personas[entry.agent_id]?.display_name ?? AGENT_SPRITE_META[entry.agent_id].name;
            const speakerB = entry.peer_agent_id
              ? (personas[entry.peer_agent_id]?.display_name ?? AGENT_SPRITE_META[entry.peer_agent_id].name)
              : null;
            return (
              <button
                key={entry.id}
                type="button"
                onClick={() => setSelectedAgentId(entry.agent_id)}
                className="flex flex-col justify-between rounded-lg border border-kairo-border bg-kairo-canvas p-3 text-left transition-colors hover:border-kairo-gold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold"
              >
                <div>
                  <div className="flex items-center justify-between gap-2 font-mono text-[9px]">
                    <span className="font-semibold uppercase text-kairo-info">
                      {speakerB ? `${speakerA} vs ${speakerB}` : speakerA}
                    </span>
                    <span className="text-kairo-ink-muted">{entry.session_date}</span>
                  </div>
                  <p className="mt-1 text-xs font-semibold text-kairo-ink">
                    {entry.topic}
                  </p>
                  <p className="mt-1 text-[11px] leading-relaxed text-kairo-ink-secondary">
                    {entry.journal_text}
                  </p>
                </div>
                <div className="mt-2.5 flex items-center justify-between border-t border-kairo-border/60 pt-1.5 font-mono text-[9px] text-kairo-ink-muted">
                  <span>{entry.short_bubble}</span>
                  <span>{entry.model_used}</span>
                </div>
              </button>
            );
          })}
        </div>
      </section>

      {error && (
        <div
          role="alert"
          aria-live="polite"
          className="rounded-md border border-kairo-negative/35 bg-kairo-negative/10 px-3.5 py-2.5 font-mono text-xs text-kairo-negative"
        >
          {error}
        </div>
      )}

      {/* Collapsible Operational Telemetry Deck (Legacy /monitor modules) */}
      <OfficeTelemetryDeck
        funnel={activeFunnel}
        radarItems={radarItems}
        edgeMetrics={edgeMetrics}
        metricsByTier={metricsByTier}
        logs={logs}
        rtStatus={rtStatus}
        engineStatusLabel={engineStatusLabel}
        engineStatusColor={engineStatusColor}
        activePicksCount={activePicksCount}
        scanningKey={scanningKey}
        memoryRows={memoryRows}
        onTriggerScan={(market, demoMode) => void triggerScan(market, demoMode)}
        onEnterReplay={(market) => replay.enterReplay(market)}
        onRefresh={() => {
          void loadOfficeData();
          void refreshTelemetry();
        }}
      />

      {/* Glass-Box Agent Inspector Drawer */}
      <AgentInspectorDrawer
        agent={selectedAgent}
        stageNumber={selectedAgent ? STAGE_INDEX[selectedAgent.agent_id] : null}
        macroRegime={telemetry?.macro_regime}
        usDeskScan={usDeskScan}
        openDeskPosition={openDeskPosition}
        livePricesBySymbol={livePricesBySymbol}
        memoryRows={memoryRows}
        funnel={activeFunnel}
        radarItems={radarItems}
        persona={selectedAgent ? (personas[selectedAgent.agent_id] ?? DEFAULT_AGENT_PERSONAS[selectedAgent.agent_id]) : null}
        reflections={reflections}
        latestThought={selectedAgent ? (latestThoughtByAgent.get(selectedAgent.agent_id) ?? null) : null}
        haaSnapshot={haaSnapshot}
        cashRadarSymbols={cashRadarSymbols}
        onClose={() => setSelectedAgentId(null)}
      />
    </div>
  );
}

export default function OfficePage() {
  return (
    <Suspense
      fallback={
        <div className="kairo-bento-card rounded-xl p-6 font-mono text-xs text-kairo-ink-muted">
          Loading Kairo Pixel Office...
        </div>
      }
    >
      <OfficePageInner />
    </Suspense>
  );
}
