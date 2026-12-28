"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getSupabaseClient } from "@/lib/supabase";
import type {
  AgentId,
  AgentLiveStatus,
  AgentState,
  AutoSettlementSnapshot,
  LatestRunTelemetry,
  LiveTelemetryResponse,
  MacroRegimeTelemetry,
  MacroRegimeTelemetryEntry,
  MarketScope,
  PaperLedgerTelemetry,
  QuoteSnapshotItem,
  ScanFunnelNearMiss,
  ScanFunnelTelemetry,
  TelemetryMarket,
} from "@/lib/types";

const POLL_INTERVAL_MS = 30_000;
const WAKE_THRESHOLD_MS = 1_800;

export type TelemetrySource = "none" | "supabase" | "railway";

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
  {
    agent_id: "investment_committee",
    name: "Investment Committee",
    role: "Bull/Bear Debate & Portfolio Judge Verdict",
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
    agent_id: "risk_coach",
    name: "Risk & Coach",
    role: "Portfolio Heat Guard & Reflective Memory Coach",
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

const STAGE_TO_AGENT: Record<string, AgentId> = {
  scan_start: "scout",
  fetch_candles: "scout",
  regime_gate: "gatekeeper",
  kill_switch: "gatekeeper",
  evaluate_rule: "strategist",
  risk_gate: "strategist",
  gap_guardrail: "gap_sentinel",
  meta_labeling: "ml_oracle",
  catalyst_agent: "catalyst",
  investment_committee: "investment_committee",
  cro_guard: "risk_coach",
  reflective_memory: "risk_coach",
  pick_created: "catalyst",
  line_notify: "catalyst",
  auto_settlement: "catalyst",
  breakeven_armed: "catalyst",
  paper_order_opened: "catalyst",
  sniper_watch_heartbeat: "catalyst",
  scan_complete: "catalyst",
};

const VALID_AGENTS = new Set<AgentId>([
  "scout",
  "gatekeeper",
  "strategist",
  "gap_sentinel",
  "ml_oracle",
  "catalyst",
  "investment_committee",
  "risk_coach",
]);

const VALID_STATES = new Set<AgentState>([
  "IDLE",
  "ACTIVE",
  "PASS",
  "REJECT",
  "ALERT",
  "ERROR",
]);

function computeClientNextPatrol() {
  const now = new Date();
  // Next Mon-Fri 14:47 UTC US Daily Scan
  const target = new Date(
    Date.UTC(
      now.getUTCFullYear(),
      now.getUTCMonth(),
      now.getUTCDate(),
      14,
      47,
      0,
      0
    )
  );
  if (target.getTime() <= now.getTime()) {
    target.setUTCDate(target.getUTCDate() + 1);
  }
  while (target.getUTCDay() === 0 || target.getUTCDay() === 6) {
    target.setUTCDate(target.getUTCDate() + 1);
  }
  return {
    schedule_cron: "47 14 * * 1-5",
    description: "Automated US Equities Daily Scan (Mon-Fri 14:47 UTC)",
    next_run_utc: target.toISOString(),
    seconds_until_next: Math.max(
      0,
      Math.floor((target.getTime() - now.getTime()) / 1000)
    ),
  };
}

function asRecord(value: unknown): Record<string, unknown> {
  if (value && typeof value === "object" && !Array.isArray(value)) {
    return value as Record<string, unknown>;
  }
  return {};
}

function sanitizeMetrics(
  raw: Record<string, unknown>
): Record<string, number | boolean | string | null> {
  const out: Record<string, number | boolean | string | null> = {};
  for (const [k, v] of Object.entries(raw)) {
    if (
      v === null ||
      typeof v === "number" ||
      typeof v === "boolean" ||
      typeof v === "string"
    ) {
      out[k] = v;
    }
  }
  return out;
}

function extractRegimeEntry(raw: unknown): MacroRegimeTelemetryEntry | null {
  const obj = asRecord(raw);
  if (obj.regime !== "BULL" && obj.regime !== "BEAR") return null;
  if (typeof obj.benchmark !== "string") return null;
  return {
    benchmark: obj.benchmark,
    regime: obj.regime,
    allow_longs: Boolean(obj.allow_longs),
    close: typeof obj.close === "number" ? obj.close : null,
    ema30: typeof obj.ema30 === "number" ? obj.ema30 : null,
    ema90: typeof obj.ema90 === "number" ? obj.ema90 : null,
  };
}

function parseFunnelTelemetry(raw: unknown): ScanFunnelTelemetry | null {
  const obj = asRecord(raw);
  if (typeof obj.regime !== "string" || typeof obj.benchmark !== "string") {
    return null;
  }
  const dist = asRecord(obj.regime_distribution);
  const rawStages = asRecord(obj.stage_counts);
  const stageCounts: Record<string, number> = {};
  for (const [k, v] of Object.entries(rawStages)) {
    const n = Number(v);
    if (Number.isFinite(n)) stageCounts[k] = n;
  }
  const rawDrops = asRecord(obj.drop_off_reasons);
  const dropOffReasons: Record<string, number> = {};
  for (const [k, v] of Object.entries(rawDrops)) {
    const n = Number(v);
    if (Number.isFinite(n) && n > 0) dropOffReasons[k] = n;
  }
  const rawMisses = Array.isArray(obj.top_near_misses) ? obj.top_near_misses : [];
  const topNearMisses: ScanFunnelNearMiss[] = rawMisses
    .map((item) => {
      const m = asRecord(item);
      const sym = typeof m.symbol === "string" ? m.symbol : "";
      if (!sym) return null;
      return {
        symbol: sym,
        strategy: typeof m.strategy === "string" ? m.strategy : "RULE",
        failed_gate: typeof m.failed_gate === "string" ? m.failed_gate : "FILTER",
        actual:
          typeof m.actual === "number" || typeof m.actual === "string"
            ? m.actual
            : null,
        threshold: typeof m.threshold === "string" ? m.threshold : "--",
        delta_pct: Number(m.delta_pct ?? 0) || 0,
      };
    })
    .filter((x): x is ScanFunnelNearMiss => x !== null);

  return {
    regime: obj.regime,
    benchmark: obj.benchmark,
    universe_screened: Number(obj.universe_screened ?? 0) || 0,
    shortlist_size: Number(obj.shortlist_size ?? 0) || 0,
    candles_loaded: Number(obj.candles_loaded ?? 0) || 0,
    fetch_errors: Number(obj.fetch_errors ?? 0) || 0,
    regime_distribution: {
      above_ema50: Number(dist.above_ema50 ?? 0) || 0,
      below_ema50: Number(dist.below_ema50 ?? 0) || 0,
      in_squeeze: Number(dist.in_squeeze ?? 0) || 0,
      median_rsi14:
        typeof dist.median_rsi14 === "number" && Number.isFinite(dist.median_rsi14)
          ? dist.median_rsi14
          : null,
    },
    stage_counts: stageCounts,
    drop_off_reasons: dropOffReasons,
    top_near_misses: topNearMisses,
  };
}

function buildLatestRunTelemetry(
  row: Record<string, unknown> | null,
  pendingCount: number
): LatestRunTelemetry | null {
  if (!row) return null;
  const summary = asRecord(row.summary);
  return {
    run_id: String(row.id ?? ""),
    market:
      String(row.market ?? "US").toUpperCase() === "CRYPTO" ? "CRYPTO" : "US",
    status: String(row.status ?? "completed"),
    started_at: typeof row.started_at === "string" ? row.started_at : null,
    finished_at: typeof row.finished_at === "string" ? row.finished_at : null,
    demo_mode: Boolean(summary.demo_mode),
    picks_created:
      Number(summary.picks_created ?? 0) ||
      Number(summary.bear_short_picks ?? 0) ||
      0,
    active_pending_picks: pendingCount,
    scanned: Number(summary.scanned ?? 0) || 0,
    funnel: parseFunnelTelemetry(summary.funnel),
  };
}

function aggregateAgentsForRun(
  rawLogs: Array<Record<string, unknown>>,
  targetRun: LatestRunTelemetry | null,
  fallbackToAllLogs: boolean
): AgentLiveStatus[] {
  const runId = targetRun?.run_id ?? "";
  const runScopedLogs = runId
    ? rawLogs.filter((r) => String(r.run_id ?? "") === runId)
    : [];
  const logsToProcess = (
    runScopedLogs.length > 0
      ? runScopedLogs
      : fallbackToAllLogs
        ? rawLogs
        : []
  )
    .slice()
    .reverse();

  const agentMap = new Map<AgentId, AgentLiveStatus>();
  for (const base of DEFAULT_AGENTS) {
    agentMap.set(base.agent_id, { ...base, last_metrics: {} });
  }

  for (const row of logsToProcess) {
    const meta = asRecord(row.meta);
    const tel = asRecord(meta.telemetry);
    const stage = String(row.stage ?? "");
    const isLegacyBearBlock =
      stage === "scan_complete" &&
      meta.regime_blocked === true &&
      typeof tel.agent_id !== "string";
    const rawAgentId = isLegacyBearBlock
      ? "gatekeeper"
      : typeof tel.agent_id === "string"
        ? (tel.agent_id as AgentId)
        : STAGE_TO_AGENT[stage];

    if (!rawAgentId || !VALID_AGENTS.has(rawAgentId)) continue;
    const current = agentMap.get(rawAgentId);
    if (!current) continue;

    let state: AgentState = "ACTIVE";
    if (isLegacyBearBlock) {
      state = "REJECT";
    } else if (
      typeof tel.state === "string" &&
      VALID_STATES.has(tel.state as AgentState)
    ) {
      state = tel.state as AgentState;
    } else {
      const lvl = String(row.level ?? "INFO").toUpperCase();
      if (lvl === "ERROR") state = "ERROR";
      else if (lvl === "WARN") state = "REJECT";
      else if (stage === "pick_created") state = "ALERT";
      else state = "PASS";
    }

    const ticker =
      typeof tel.ticker === "string"
        ? tel.ticker
        : typeof meta.symbol === "string"
          ? meta.symbol
          : current.last_ticker;

    const marketRaw = String(
      tel.market ?? meta.market ?? targetRun?.market ?? ""
    ).toUpperCase();
    const lastMarket: TelemetryMarket | null =
      marketRaw === "US" || marketRaw === "CRYPTO" || marketRaw === "MACRO"
        ? (marketRaw as TelemetryMarket)
        : current.last_market;

    const formula =
      typeof tel.formula === "string" && tel.formula.length > 0
        ? tel.formula
        : current.last_formula;

    const metricsObj =
      Object.keys(asRecord(tel.metrics)).length > 0
        ? sanitizeMetrics(asRecord(tel.metrics))
        : current.last_metrics;

    const summaryText =
      typeof tel.summary === "string" && tel.summary.length > 0
        ? tel.summary
        : typeof row.message === "string"
          ? row.message
          : current.last_summary;

    const ts =
      typeof tel.timestamp === "string"
        ? tel.timestamp
        : typeof row.created_at === "string"
          ? row.created_at
          : current.last_active_at;

    agentMap.set(rawAgentId, {
      ...current,
      state,
      last_active_at: ts,
      last_ticker: ticker,
      last_market: lastMarket,
      last_formula: formula,
      last_metrics: metricsObj,
      last_summary: summaryText,
      pass_count: current.pass_count + (state === "PASS" ? 1 : 0),
      reject_count: current.reject_count + (state === "REJECT" ? 1 : 0),
      alert_count: current.alert_count + (state === "ALERT" ? 1 : 0),
      error_count: current.error_count + (state === "ERROR" ? 1 : 0),
    });
  }

  return DEFAULT_AGENTS.map((a) => {
    const resolved = agentMap.get(a.agent_id)!;
    return resolved.agent_id === "risk_coach"
      ? { ...resolved, name: "Risk & Coach" }
      : resolved;
  });
}

interface HydratedTelemetryBundle {
  base: LiveTelemetryResponse;
  latestRunsByMarket: {
    US: LatestRunTelemetry | null;
    CRYPTO: LatestRunTelemetry | null;
  };
  latestRunByScope: Record<MarketScope, LatestRunTelemetry | null>;
  agentsByScope: Record<MarketScope, AgentLiveStatus[]>;
}

async function hydrateFromSupabase(): Promise<HydratedTelemetryBundle | null> {
  const supabase = getSupabaseClient();
  if (!supabase) return null;

  try {
    const [runsRes, logsRes, ledgerRes, riskRes, pendingPicksRes, deskScanRes, radarQuotesRes] =
      await Promise.all([
        supabase
          .from("kairo_bot_runs")
          .select("*")
          .eq("market", "US")
          .order("started_at", { ascending: false })
          .limit(20),
        supabase
          .from("kairo_bot_logs")
          .select("*")
          .order("created_at", { ascending: false })
          .limit(250),
        supabase
          .from("kairo_paper_ledger")
          .select("*")
          .order("created_at", { ascending: true })
          .limit(1000),
        supabase.from("kairo_risk_state").select("*").limit(1),
        supabase
          .from("kairo_trade_picks")
          .select("id", { count: "exact", head: true })
          .eq("market", "US")
          .eq("status", "pending"),
        supabase
          .from("kairo_us_desk_scans")
          .select("spy_close, created_at")
          .order("created_at", { ascending: false })
          .limit(1),
        supabase
          .from("kairo_proximity_radar")
          .select("symbol, market, current_price, updated_at")
          .eq("market", "US")
          .order("proximity_score", { ascending: false })
          .limit(5),
      ]);

    const runs = (runsRes.data ?? []) as Array<Record<string, unknown>>;
    const rawLogs = (logsRes.data ?? []) as Array<Record<string, unknown>>;
    const ledgerRows = (ledgerRes.data ?? []) as Array<Record<string, unknown>>;
    const pendingCount = Number(pendingPicksRes.count ?? 0) || 0;
    const deskScanRow =
      deskScanRes.data && deskScanRes.data.length > 0
        ? asRecord(deskScanRes.data[0])
        : null;
    const radarRows = (radarQuotesRes.data ?? []) as Array<Record<string, unknown>>;
    const riskRow =
      riskRes.data && riskRes.data.length > 0
        ? asRecord(riskRes.data[0])
        : {};

    if (runs.length === 0 && rawLogs.length === 0 && ledgerRows.length === 0) {
      return null;
    }

    // 1. Latest Run (US-only)
    const latestUsRow =
      runs.find((r) => String(r.market ?? "").toUpperCase() === "US") ?? null;
    const latestUsRun = buildLatestRunTelemetry(latestUsRow, pendingCount);
    const latestRun = latestUsRun;
    const latestCryptoRun: LatestRunTelemetry | null = null;

    const macroRegime: MacroRegimeTelemetry = { us: null, crypto: null };
    let autoSettlement: AutoSettlementSnapshot = {
      last_checked_at: null,
      settled_count: 0,
      tp_hits: 0,
      sl_hits: 0,
    };

    for (const run of runs) {
      const summary = asRecord(run.summary);
      const mkt = String(run.market ?? "").toUpperCase();
      const regimeEntry = extractRegimeEntry(summary.regime);
      if (mkt === "US" && !macroRegime.us && regimeEntry) {
        macroRegime.us = regimeEntry;
      } else if (mkt === "CRYPTO" && !macroRegime.crypto && regimeEntry) {
        macroRegime.crypto = regimeEntry;
      }

      if (!autoSettlement.last_checked_at && summary.settlement) {
        const st = asRecord(summary.settlement);
        autoSettlement = {
          last_checked_at:
            typeof st.checked_at === "string"
              ? st.checked_at
              : typeof run.finished_at === "string"
                ? run.finished_at
                : null,
          settled_count: Number(st.settled_count ?? 0) || 0,
          tp_hits: Number(st.tp_hits ?? 0) || 0,
          sl_hits: Number(st.sl_hits ?? 0) || 0,
        };
      }
    }

    // 2. Aggregate 8-agent statuses per market scope (ALL, US, CRYPTO)
    const agentsAll = aggregateAgentsForRun(rawLogs, latestRun, true);
    const agentsUs = aggregateAgentsForRun(rawLogs, latestUsRun, false);
    const agentsCrypto = aggregateAgentsForRun(rawLogs, latestCryptoRun, false);

    // 3. Paper Ledger & Kill Switch metrics
    const startingEquity = Number(riskRow.starting_equity ?? 10000) || 10000;
    const openTradeIds = new Set<string>();
    let realizedPnl = 0;
    let totalClosed = 0;
    let wins = 0;
    let equity = startingEquity;
    let peakEquity = startingEquity;

    for (const ev of ledgerRows) {
      const tradeId = String(ev.trade_id ?? "");
      const evType = String(ev.event_type ?? "");
      if (evType === "OPEN") {
        if (tradeId) openTradeIds.add(tradeId);
      } else if (
        evType === "CLOSE_TP" ||
        evType === "CLOSE_SL" ||
        evType === "CLOSE_MANUAL" ||
        evType === "CLOSE_TIME_STOP"
      ) {
        if (tradeId) openTradeIds.delete(tradeId);
        const pnl = Number(ev.realized_pnl ?? 0) || 0;
        realizedPnl += pnl;
        totalClosed += 1;
        if (pnl > 0) wins += 1;
        equity += pnl;
        if (equity > peakEquity) peakEquity = equity;
      }
    }

    const drawdownPct =
      peakEquity > 0 ? Math.max(0, (peakEquity - equity) / peakEquity) : 0;

    const paperLedger: PaperLedgerTelemetry = {
      open_positions_count: openTradeIds.size,
      total_closed_trades: totalClosed,
      current_equity: equity,
      realized_pnl: realizedPnl,
      drawdown_pct: drawdownPct,
      win_rate: totalClosed > 0 ? wins / totalClosed : 0,
      kill_switch_active: Boolean(riskRow.kill_switch_active),
      auto_settlement: autoSettlement,
    };

    const quoteSnapshot: QuoteSnapshotItem[] = [];
    const seenSymbols = new Set<string>();
    const spyPriceCandidate =
      typeof deskScanRow?.spy_close === "number"
        ? deskScanRow.spy_close
        : macroRegime.us?.close ?? null;
    if (typeof spyPriceCandidate === "number" && Number.isFinite(spyPriceCandidate) && spyPriceCandidate > 0) {
      seenSymbols.add("SPY");
      quoteSnapshot.push({
        symbol: "SPY",
        market: "US",
        price: spyPriceCandidate,
        timestamp:
          typeof deskScanRow?.created_at === "string"
            ? deskScanRow.created_at
            : new Date().toISOString(),
      });
    }
    for (const r of radarRows) {
      const sym = String(r.symbol ?? "").toUpperCase().trim();
      const price = Number(r.current_price);
      if (!sym || seenSymbols.has(sym) || !Number.isFinite(price) || price <= 0) {
        continue;
      }
      seenSymbols.add(sym);
      quoteSnapshot.push({
        symbol: sym,
        market: "US",
        price,
        timestamp: typeof r.updated_at === "string" ? r.updated_at : new Date().toISOString(),
      });
    }

    const base: LiveTelemetryResponse = {
      status: "ok",
      generated_at: new Date().toISOString(),
      latest_run: latestRun,
      agents: agentsAll,
      macro_regime: macroRegime,
      quote_snapshot: quoteSnapshot,
      paper_ledger: paperLedger,
      next_patrol: computeClientNextPatrol(),
    };

    return {
      base,
      latestRunsByMarket: { US: latestUsRun, CRYPTO: latestCryptoRun },
      latestRunByScope: {
        ALL: latestRun,
        US: latestUsRun,
        CRYPTO: latestCryptoRun,
      },
      agentsByScope: {
        ALL: agentsAll,
        US: agentsUs,
        CRYPTO: agentsCrypto,
      },
    };
  } catch {
    return null;
  }
}

export function useLiveTelemetry(marketScope: MarketScope = "ALL") {
  const [bundle, setBundle] = useState<HydratedTelemetryBundle | null>(null);
  const [dataSource, setDataSource] = useState<TelemetrySource>("none");
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [isRefreshing, setIsRefreshing] = useState<boolean>(false);
  const [isSyncingEngine, setIsSyncingEngine] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [lastUpdatedAt, setLastUpdatedAt] = useState<string | null>(null);

  const hasDataRef = useRef(false);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;

    const syncFromSupabase = async () => {
      const hydrated = await hydrateFromSupabase();
      if (!mountedRef.current) return;
      if (hydrated) {
        hasDataRef.current = true;
        setBundle(hydrated);
        setDataSource("supabase");
        setError(null);
        setIsSyncingEngine(false);
        setLastUpdatedAt(hydrated.base.generated_at);
      }
      setIsLoading(false);
    };

    // Zero-Wakeup Railway Rule: hydrate strictly from Supabase on mount & interval.
    void syncFromSupabase();

    const interval = setInterval(() => {
      void syncFromSupabase();
    }, POLL_INTERVAL_MS);

    return () => {
      mountedRef.current = false;
      clearInterval(interval);
    };
  }, []);

  const refreshFromSupabase = useCallback(async () => {
    if (!mountedRef.current) return;
    setIsRefreshing(true);
    try {
      const hydrated = await hydrateFromSupabase();
      if (!mountedRef.current) return;
      if (hydrated) {
        hasDataRef.current = true;
        setBundle(hydrated);
        setDataSource("supabase");
        setError(null);
        setLastUpdatedAt(hydrated.base.generated_at);
      }
    } finally {
      if (mountedRef.current) {
        setIsRefreshing(false);
      }
    }
  }, []);

  const scopedData: LiveTelemetryResponse | null = useMemo(() => {
    if (!bundle) return null;
    return {
      ...bundle.base,
      latest_run: bundle.latestRunByScope[marketScope] ?? bundle.base.latest_run,
      agents: bundle.agentsByScope[marketScope] ?? bundle.base.agents,
    };
  }, [bundle, marketScope]);

  const scopedAgents =
    scopedData?.agents && scopedData.agents.length > 0
      ? scopedData.agents
      : DEFAULT_AGENTS;

  return {
    data: scopedData,
    dataSource,
    agents: scopedAgents,
    latestRunsByMarket: bundle?.latestRunsByMarket ?? { US: null, CRYPTO: null },
    activeFunnel: scopedData?.latest_run?.funnel ?? null,
    isLoading,
    isRefreshing,
    isSyncingEngine,
    error,
    lastUpdatedAt,
    refresh: refreshFromSupabase,
  };
}
