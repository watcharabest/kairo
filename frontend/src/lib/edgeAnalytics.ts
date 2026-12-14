import type {
  EdgeMetricsResponse,
  PaperLedgerEvent,
  StrategyEdgeMetrics,
} from "@/lib/types";

const CLOSE_EVENTS = new Set([
  "CLOSE_TP",
  "CLOSE_SL",
  "CLOSE_MANUAL",
  "CLOSE_TIME_STOP",
]);

function normalizeStrategyName(raw: string | null | undefined): string {
  const upper = (raw ?? "").toUpperCase().trim();
  if (upper.includes("SQUEEZE")) return "VOLATILITY_SQUEEZE";
  return "EMA_PULLBACK";
}

function computeProfitFactor(grossProfit: number, grossLoss: number): number {
  if (grossLoss > 0) return Number((grossProfit / grossLoss).toFixed(4));
  if (grossProfit > 0) return 99.99;
  return 0;
}

export function computeEdgeMetricsFromLedger(
  events: PaperLedgerEvent[],
  startingEquity = 10000,
  executionMode = "PAPER"
): EdgeMetricsResponse {
  const ordered = [...events].sort((a, b) =>
    String(a.created_at ?? "").localeCompare(String(b.created_at ?? ""))
  );

  const openById = new Map<string, PaperLedgerEvent>();
  const buckets = new Map<
    string,
    Array<{ pnl: number; fees: number; slippage: number; r: number }>
  >([
    ["EMA_PULLBACK", []],
    ["VOLATILITY_SQUEEZE", []],
  ]);

  let equity = startingEquity;
  let peakEquity = equity;
  let maxDrawdownPct = 0;

  for (const ev of ordered) {
    const tradeId = String(ev.trade_id ?? "").trim();
    const evType = String(ev.event_type ?? "").toUpperCase().trim();
    if (evType === "OPEN") {
      if (tradeId) openById.set(tradeId, ev);
      continue;
    }
    if (!CLOSE_EVENTS.has(evType)) continue;

    const openEv = tradeId ? openById.get(tradeId) : undefined;
    if (tradeId) openById.delete(tradeId);

    const strat = normalizeStrategyName(
      ev.strategy_name ?? openEv?.strategy_name
    );
    const list = buckets.get(strat) ?? [];
    const pnl = Number(ev.realized_pnl ?? 0) || 0;
    const entryFee = Number(ev.entry_fee_usd ?? openEv?.entry_fee_usd ?? 0) || 0;
    const exitFee = Number(ev.exit_fee_usd ?? 0) || 0;
    const fees = Math.max(0, entryFee + exitFee);
    const closeSlip = Number(ev.slippage_usd ?? 0) || 0;
    const openSlip = Number(openEv?.slippage_usd ?? 0) || 0;
    const slippage = Math.max(0, closeSlip > 0 ? closeSlip : openSlip);

    let rVal = 0;
    if (ev.realized_r != null && Number.isFinite(Number(ev.realized_r))) {
      rVal = Number(ev.realized_r);
    } else if (openEv) {
      const entryP = Number(openEv.price ?? 0) || 0;
      const initSl = Number(ev.initial_stop_loss ?? openEv.initial_stop_loss ?? 0) || 0;
      const qty = Number(ev.quantity ?? openEv.quantity ?? 0) || 0;
      const riskUsd = (entryP - initSl) * qty;
      rVal = riskUsd > 0 ? pnl / riskUsd : 0;
    }

    list.push({ pnl, fees, slippage, r: rVal });
    buckets.set(strat, list);

    equity += pnl;
    if (equity > peakEquity) peakEquity = equity;
    if (peakEquity > 0) {
      const dd = Math.max(0, (peakEquity - equity) / peakEquity);
      if (dd > maxDrawdownPct) maxDrawdownPct = dd;
    }
  }

  const strategies: StrategyEdgeMetrics[] = [];
  const allTrades: Array<{ pnl: number; fees: number; slippage: number; r: number }> = [];

  for (const stratName of ["EMA_PULLBACK", "VOLATILITY_SQUEEZE"]) {
    const trades = buckets.get(stratName) ?? [];
    allTrades.push(...trades);
    const n = trades.length;
    if (n === 0) {
      strategies.push({
        strategy_name: stratName,
        total_trades: 0,
        winning_trades: 0,
        losing_trades: 0,
        win_rate: 0,
        profit_factor: 0,
        expectancy_usd: 0,
        total_pnl_usd: 0,
        total_fees_usd: 0,
        total_slippage_usd: 0,
        avg_r_multiple: 0,
      });
      continue;
    }

    const wins = trades.filter((t) => t.pnl > 0).length;
    const losses = trades.filter((t) => t.pnl < 0).length;
    const gp = trades.filter((t) => t.pnl > 0).reduce((s, t) => s + t.pnl, 0);
    const gl = Math.abs(
      trades.filter((t) => t.pnl < 0).reduce((s, t) => s + t.pnl, 0)
    );
    const totalPnl = trades.reduce((s, t) => s + t.pnl, 0);
    const totalFees = trades.reduce((s, t) => s + t.fees, 0);
    const totalSlip = trades.reduce((s, t) => s + t.slippage, 0);
    const avgR = trades.reduce((s, t) => s + t.r, 0) / n;

    strategies.push({
      strategy_name: stratName,
      total_trades: n,
      winning_trades: wins,
      losing_trades: losses,
      win_rate: Number((wins / n).toFixed(4)),
      profit_factor: computeProfitFactor(gp, gl),
      expectancy_usd: Number((totalPnl / n).toFixed(4)),
      total_pnl_usd: Number(totalPnl.toFixed(4)),
      total_fees_usd: Number(totalFees.toFixed(4)),
      total_slippage_usd: Number(totalSlip.toFixed(4)),
      avg_r_multiple: Number(avgR.toFixed(4)),
    });
  }

  const totalN = allTrades.length;
  if (totalN === 0) {
    return {
      status: "ok",
      generated_at: new Date().toISOString(),
      execution_mode: executionMode,
      total_closed_trades: 0,
      win_rate: 0,
      profit_factor: 0,
      expectancy_usd: 0,
      total_pnl_usd: 0,
      total_fees_usd: 0,
      total_slippage_usd: 0,
      avg_r_multiple: 0,
      max_drawdown_pct: 0,
      strategies,
    };
  }

  const totalWins = allTrades.filter((t) => t.pnl > 0).length;
  const totalGp = allTrades
    .filter((t) => t.pnl > 0)
    .reduce((s, t) => s + t.pnl, 0);
  const totalGl = Math.abs(
    allTrades.filter((t) => t.pnl < 0).reduce((s, t) => s + t.pnl, 0)
  );
  const overallPnl = allTrades.reduce((s, t) => s + t.pnl, 0);
  const overallFees = allTrades.reduce((s, t) => s + t.fees, 0);
  const overallSlip = allTrades.reduce((s, t) => s + t.slippage, 0);
  const overallR = allTrades.reduce((s, t) => s + t.r, 0) / totalN;

  return {
    status: "ok",
    generated_at: new Date().toISOString(),
    execution_mode: executionMode,
    total_closed_trades: totalN,
    win_rate: Number((totalWins / totalN).toFixed(4)),
    profit_factor: computeProfitFactor(totalGp, totalGl),
    expectancy_usd: Number((overallPnl / totalN).toFixed(4)),
    total_pnl_usd: Number(overallPnl.toFixed(4)),
    total_fees_usd: Number(overallFees.toFixed(4)),
    total_slippage_usd: Number(overallSlip.toFixed(4)),
    avg_r_multiple: Number(overallR.toFixed(4)),
    max_drawdown_pct: Number(maxDrawdownPct.toFixed(6)),
    strategies,
  };
}
