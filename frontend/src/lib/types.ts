export type Market = "US" | "CRYPTO";

export type BotRunStatus = "running" | "completed" | "failed";

export type LogLevel = "INFO" | "WARN" | "ERROR";

export type PickStatus =
  | "pending"
  | "approved"
  | "alerted"
  | "skipped_gap"
  | "rejected";

export type NotificationStatus = "sent" | "failed" | "skipped_gap";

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
  regime?: MacroRegime | null;
  picks: TradePick[];
}
