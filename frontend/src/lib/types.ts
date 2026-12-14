export type Market = "US" | "CRYPTO";

export type BotRunStatus = "running" | "completed" | "failed";

export type LogLevel = "INFO" | "WARN" | "ERROR";

export type PickStatus =
  | "pending"
  | "approved"
  | "alerted"
  | "skipped_gap"
  | "rejected";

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
  strategy_name: string;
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
  supabase_configured: boolean;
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
  | "CLOSE_MANUAL";

export interface PaperLedgerEvent {
  id: string;
  trade_id: string;
  pick_id: string | null;
  symbol: string;
  asset_class: string;
  event_type: PaperLedgerEventType;
  side: "LONG";
  quantity: number;
  price: number;
  realized_pnl: number | null;
  note: string | null;
  created_at: string;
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
