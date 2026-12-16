export type Market = "US" | "CRYPTO";

export type MarketScope = "ALL" | "US" | "CRYPTO";

export type ShadowTier = "SHADOW_CORE" | "SHADOW_LAB";

export type EdgeAnalyticsTier = "OPERATOR" | "SHADOW_CORE" | "SHADOW_LAB";

export interface ScanFunnelNearMiss {
  symbol: string;
  strategy: string;
  failed_gate: string;
  actual: number | string | null;
  threshold: string;
  delta_pct: number;
}

export interface ScanFunnelRegimeDistribution {
  above_ema50: number;
  below_ema50: number;
  in_squeeze: number;
  median_rsi14: number | null;
}

export interface ScanFunnelTelemetry {
  regime: "BULL" | "BEAR" | string;
  benchmark: string;
  universe_screened: number;
  shortlist_size: number;
  candles_loaded: number;
  fetch_errors: number;
  regime_distribution: ScanFunnelRegimeDistribution;
  stage_counts: Record<string, number>;
  drop_off_reasons: Record<string, number>;
  top_near_misses: ScanFunnelNearMiss[];
}

export type BotRunStatus = "running" | "completed" | "failed";

export type LogLevel = "INFO" | "WARN" | "ERROR";

export type PickStatus =
  | "pending"
  | "approved"
  | "alerted"
  | "skipped_gap"
  | "rejected"
  | "invalidated"
  | "committee_rejected"
  | "cro_rejected"
  | "archived"
  | "expired";

export type LivePickStatus =
  | "INVALIDATED"
  | "IN_ZONE"
  | "ABOVE_ZONE"
  | "BELOW_ZONE"
  | "UNKNOWN";

export type NotificationStatus =
  | "sent"
  | "failed"
  | "dry_run"
  | "skipped_gap"
  | "skipped_invalidated_gap";

export type GapStatus =
  | "ACTIONABLE"
  | "WAIT_PULLBACK"
  | "INVALIDATED_GAP"
  | "UNKNOWN_PRICE";

export type CatalystStatus = "ok" | "fallback_no_key" | "fallback_error";

export type MetaTier = "HIGH" | "MEDIUM" | "LOW" | "UNAVAILABLE";

export interface FeatureContribution {
  feature: string;
  value: number;
  contribution: number;
}

export interface CatalystHeadline {
  headline: string;
  source: string;
  datetime_utc: string | null;
  url: string;
}

export interface CatalystContext {
  next_earnings_date: string | null;
  days_until_earnings: number | null;
  is_earnings_blackout: boolean;
  news_headlines: CatalystHeadline[];
  data_source: "finnhub" | "fallback";
}

export interface MarketCandle {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  ema20: number | null;
  ema50: number | null;
}

export interface MarketCandlesResponse {
  status: "ok";
  symbol: string;
  market: Market;
  timeframe: "1d" | "4h";
  cached: boolean;
  candles: MarketCandle[];
}

export interface CalculationTrace {
  regime?: MacroRegime | null;
  technical?: {
    strategy_name?: string;
    indicators?: Record<string, number | string | null>;
    planned_rr?: number;
    win_prob?: number;
  };
  gap?: {
    planned_entry?: number | null;
    live_price?: number | null;
    gap_pct?: number | null;
    effective_rr?: number | null;
    status?: GapStatus | null;
    max_chase_pct?: number;
    min_effective_rr?: number;
  };
  meta?: {
    meta_prob?: number | null;
    meta_tier?: MetaTier | null;
    threshold?: number;
    status?: string | null;
    feature_contributions?: FeatureContribution[];
    shap_base_value?: number | null;
  };
  catalyst?: Record<string, unknown> | null;
  investment_committee?: InvestmentCommitteeResult | null;
}

export interface AdvocateBrief {
  stance: "BULL" | "BEAR";
  thesis: string;
  key_points: string[];
  invalidation_risk: string;
  conviction_score: number;
}

export interface JudgeVerdict {
  verdict: "APPROVE" | "REDUCE_SIZE" | "REJECT";
  size_multiplier: number;
  confidence: number;
  key_deciding_factor: string;
  rationale: string;
  dissent_note: string;
}

export interface InvestmentCommitteeResult {
  symbol: string;
  verdict: "APPROVE" | "REDUCE_SIZE" | "REJECT";
  size_multiplier: number;
  bull_brief?: AdvocateBrief | null;
  bear_brief?: AdvocateBrief | null;
  judge_verdict?: JudgeVerdict | null;
  memory_lessons_used?: string[];
  degraded: boolean;
  degraded_reason?: string | null;
  telemetry?: {
    bull_model?: string | null;
    bear_model?: string | null;
    judge_model?: string | null;
    total_latency_ms?: number | null;
    fallback_triggered?: boolean;
  };
}

export interface CatalystReport {
  symbol: string;
  catalyst_summary: string;
  bull_case: string[];
  bear_case: string[];
  invalidation_trigger: string;
  conviction_score: number;
  risk_flags: string[];
  status: CatalystStatus;
  model_used: string;
  investment_committee?: InvestmentCommitteeResult | null;
  calculation_trace?: CalculationTrace | null;
}

export interface BotRun {
  id: string;
  market: Market;
  status: BotRunStatus;
  summary: Record<string, unknown>;
  started_at: string;
  finished_at: string | null;
}

export interface BotLog {
  id: number;
  run_id: string;
  level: LogLevel;
  stage: string;
  message: string;
  meta: Record<string, unknown>;
  created_at: string;
}

export interface TradePick {
  id: string;
  run_id: string | null;
  symbol: string;
  market: Market;
  strategy?: string | null;
  strategy_name: string;
  side?: "LONG" | "SHORT" | null;
  win_prob: number;
  entry_low: number;
  entry_high: number;
  stop_loss: number;
  target_price: number;
  rr_ratio: number;
  catalyst_summary: string;
  catalyst_report?: CatalystReport | null;
  gap_status?: GapStatus | null;
  gap_pct?: number | null;
  live_price_at_check?: number | null;
  effective_rr?: number | null;
  meta_prob?: number | null;
  meta_tier?: MetaTier | null;
  current_price?: number | null;
  live_status?: LivePickStatus | null;
  distance_to_entry_pct?: number | null;
  is_actionable?: boolean;
  last_watched_price?: number | null;
  last_watched_at?: string | null;
  entry_alert_sent_at?: string | null;
  invalidated_at?: string | null;
  calculation_trace?: CalculationTrace | null;
  catalyst_context?: CatalystContext | null;
  status: PickStatus;
  approved_at: string | null;
  created_at: string;
}

export interface NotificationLog {
  id: string;
  pick_id: string;
  channel: string;
  payload: Record<string, unknown>;
  status: NotificationStatus;
  error_message: string | null;
  sent_at: string;
}

export interface HealthResponse {
  status: string;
  service: string;
  version?: string;
  supabase_configured: boolean;
}

export interface ProximityRadarRow {
  id: string;
  patrol_run_id: string | null;
  symbol: string;
  market: Market;
  strategy: "EMA_PULLBACK" | "EMA_PULLBACK_SHORT" | "VOLATILITY_SQUEEZE";
  side?: "LONG" | "SHORT";
  current_price: number;
  entry_zone_low: number;
  entry_zone_high: number;
  trigger_price: number;
  distance_pct: number;
  distance_atr?: number | null;
  proximity_score: number;
  regime_aligned: boolean;
  status: "AT_ZONE" | "APPROACHING" | "WATCHING";
  miss_reason?: string | null;
  updated_at: string;
  created_at: string;
}

export interface MacroRegime {
  benchmark: string;
  regime: "BULL" | "BEAR";
  ema30: number | null;
  ema90: number | null;
  allow_longs: boolean;
}

export interface ScanResponse {
  status: string;
  run_id: string;
  supabase_persisted: boolean;
  market: Market;
  demo_mode: boolean;
  scanned: number;
  picks_created: number;
  risk_rejected: number;
  fetch_errors?: number;
  regime_blocked?: boolean;
  kill_switch_blocked?: boolean;
  kill_switch_reason?: string | null;
  regime?: MacroRegime | null;
  picks: TradePick[];
}

export type PaperLedgerEventType =
  | "OPEN"
  | "CLOSE_TP"
  | "CLOSE_SL"
  | "CLOSE_MANUAL"
  | "CLOSE_TIME_STOP";

export interface PaperLedgerEvent {
  id: string;
  trade_id: string;
  pick_id: string | null;
  symbol: string;
  asset_class: string;
  event_type: PaperLedgerEventType;
  side: "LONG" | "SHORT";
  quantity: number;
  price: number;
  realized_pnl: number | null;
  realized_r?: number | null;
  exit_reason?: string | null;
  entry_fee_usd?: number | null;
  exit_fee_usd?: number | null;
  slippage_usd?: number | null;
  initial_stop_loss?: number | null;
  breakeven_armed?: boolean | null;
  strategy_name?: string | null;
  ml_prob?: number | null;
  note: string | null;
  created_at: string;
}

export interface ShadowLedgerEvent {
  id: string;
  trade_id: string;
  run_id: string | null;
  pick_id: string | null;
  tier: ShadowTier;
  sleeve_code: string;
  symbol: string;
  asset_class: string;
  event_type: PaperLedgerEventType;
  side: "LONG" | "SHORT";
  quantity: number;
  price: number;
  stop_loss?: number | null;
  initial_stop_loss?: number | null;
  target_price?: number | null;
  breakeven_armed?: boolean | null;
  realized_pnl: number | null;
  realized_pnl_pct?: number | null;
  realized_r?: number | null;
  entry_fee_usd?: number | null;
  exit_fee_usd?: number | null;
  slippage_usd?: number | null;
  mfe_r?: number | null;
  mae_r?: number | null;
  hold_hours?: number | null;
  exit_reason?: string | null;
  entry_context?: Record<string, unknown> | null;
  note: string | null;
  closed_at?: string | null;
  created_at: string;
}

export interface AgentMemoryRow {
  id: string;
  created_at: string;
  trade_id: string | null;
  symbol: string;
  asset_class: string;
  strategy: string;
  regime: string | null;
  outcome: string;
  pnl_r: number | null;
  pnl_usd: number | null;
  mistake_category: string;
  lesson_summary: string;
  tags: string[];
  model_used: string | null;
  ledger_tier?: EdgeAnalyticsTier | null;
  sleeve_code?: string | null;
  rule_source?: "DETERMINISTIC" | "LLM_TIER1" | string | null;
  mfe_r?: number | null;
  mae_r?: number | null;
  hold_hours?: number | null;
  forensics?: Record<string, unknown> | null;
}

export interface StrategyEdgeMetrics {
  strategy_name: string;
  total_trades: number;
  winning_trades: number;
  losing_trades: number;
  win_rate: number;
  profit_factor: number;
  expectancy_usd: number;
  total_pnl_usd: number;
  total_fees_usd: number;
  total_slippage_usd: number;
  avg_r_multiple: number;
}

export interface EdgeMetricsResponse {
  status: "ok";
  generated_at: string;
  execution_mode: string;
  total_closed_trades: number;
  win_rate: number;
  profit_factor: number;
  expectancy_usd: number;
  total_pnl_usd: number;
  total_fees_usd: number;
  total_slippage_usd: number;
  avg_r_multiple: number;
  max_drawdown_pct: number;
  open_positions_count?: number;
  current_equity?: number;
  strategies: StrategyEdgeMetrics[];
}

export interface RiskState {
  id: number;
  starting_equity: number;
  max_drawdown_pct: number;
  max_consecutive_losses: number;
  kill_switch_active: boolean;
  kill_switch_reason: string | null;
  triggered_at: string | null;
  updated_at: string | null;
}

export interface PortfolioMetrics {
  starting_equity: number;
  current_equity: number;
  peak_equity: number;
  realized_pnl: number;
  drawdown_pct: number;
  consecutive_losses: number;
  total_closed_trades: number;
  open_positions_count: number;
  win_rate: number;
}

export interface LedgerSummaryResponse {
  status: string;
  risk_state: RiskState;
  metrics: PortfolioMetrics;
  open_trades: PaperLedgerEvent[];
  events: PaperLedgerEvent[];
}

export type AgentId =
  | "scout"
  | "gatekeeper"
  | "strategist"
  | "gap_sentinel"
  | "ml_oracle"
  | "catalyst"
  | "investment_committee"
  | "risk_coach";

export type AgentState =
  | "IDLE"
  | "ACTIVE"
  | "PASS"
  | "REJECT"
  | "ALERT"
  | "ERROR";

export type TelemetryMarket = "US" | "CRYPTO" | "MACRO";

export interface AgentLiveStatus {
  agent_id: AgentId;
  name: string;
  role: string;
  state: AgentState;
  last_active_at: string | null;
  last_ticker: string | null;
  last_market: TelemetryMarket | null;
  last_formula: string;
  last_metrics: Record<string, unknown>;
  last_summary: string;
  pass_count: number;
  reject_count: number;
  alert_count: number;
  error_count: number;
}

export interface MacroRegimeTelemetryEntry {
  benchmark: string;
  regime: "BULL" | "BEAR";
  allow_longs: boolean;
  close?: number | null;
  ema30?: number | null;
  ema90?: number | null;
}

export interface MacroRegimeTelemetry {
  us?: MacroRegimeTelemetryEntry | null;
  crypto?: MacroRegimeTelemetryEntry | null;
}

export interface QuoteSnapshotItem {
  symbol: string;
  market: Market;
  price: number | null;
  timestamp: string;
}

export interface AutoSettlementSnapshot {
  last_checked_at: string | null;
  settled_count: number;
  tp_hits: number;
  sl_hits: number;
}

export interface PaperLedgerTelemetry {
  open_positions_count: number;
  total_closed_trades: number;
  current_equity: number;
  realized_pnl: number;
  drawdown_pct: number;
  win_rate: number;
  kill_switch_active: boolean;
  auto_settlement: AutoSettlementSnapshot;
}

export interface NextPatrolMetadata {
  schedule_cron: string;
  description: string;
  next_run_utc: string;
  seconds_until_next: number;
}

export interface LatestRunTelemetry {
  run_id?: string;
  market?: Market;
  status?: string;
  started_at?: string | null;
  finished_at?: string | null;
  demo_mode?: boolean;
  picks_created?: number;
  active_pending_picks?: number;
  scanned?: number;
  funnel?: ScanFunnelTelemetry | null;
}

export interface LiveTelemetryResponse {
  status: "ok";
  generated_at: string;
  latest_run: LatestRunTelemetry | null;
  agents: AgentLiveStatus[];
  macro_regime: MacroRegimeTelemetry;
  quote_snapshot: QuoteSnapshotItem[];
  paper_ledger: PaperLedgerTelemetry;
  next_patrol: NextPatrolMetadata;
}

export type ReplaySource =
  | "database"
  | "deterministic_replay"
  | "local_fallback";

export interface AgentTelemetryEvent {
  run_id: string;
  agent_id: AgentId;
  state: AgentState;
  ticker: string | null;
  market: TelemetryMarket;
  formula: string;
  metrics: Record<string, unknown>;
  summary: string;
  timestamp: string;
}

export interface ReplayTelemetryResponse {
  status: "ok";
  source: ReplaySource;
  run_id: string;
  market: Market;
  started_at: string;
  total_events: number;
  events: AgentTelemetryEvent[];
}
