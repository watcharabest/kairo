import type { BinanceTickerItem } from "@/hooks/useBinanceTicker";
import type {
  EdgeMetricsResponse,
  LivePickStatus,
  LiveTelemetryResponse,
  MacroRegime,
  MacroRegimeTelemetry,
  TradePick,
} from "@/lib/types";

function fmtPrice(val: number | null | undefined): string {
  if (val === null || val === undefined) return "N/A";
  const num = Number(val);
  if (!Number.isFinite(num)) return "N/A";
  const decimals = num < 10 ? 4 : 2;
  return num.toLocaleString("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

function fmtPct(val: number | null | undefined, alreadyPercent = true): string {
  if (val === null || val === undefined) return "N/A";
  const raw = Number(val);
  if (!Number.isFinite(raw)) return "N/A";
  const pct = alreadyPercent ? raw : raw * 100;
  const sign = pct > 0 ? "+" : "";
  return `${sign}${pct.toFixed(2)}%`;
}

function fmtUsd(val: number | null | undefined): string {
  if (val === null || val === undefined) return "N/A";
  const num = Number(val);
  if (!Number.isFinite(num)) return "N/A";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(num);
}

function fmtSignedUsd(val: number | null | undefined): string {
  if (val === null || val === undefined) return "N/A";
  const num = Number(val);
  if (!Number.isFinite(num)) return "N/A";
  const sign = num > 0 ? "+" : "";
  return `${sign}${fmtUsd(num)}`;
}

function formatLiveStatusLine(
  liveStatus: LivePickStatus | null | undefined,
  distancePct: number | null | undefined
): string {
  switch (liveStatus) {
    case "IN_ZONE":
      return "IN_ZONE (In Entry Zone, 0.00%)";
    case "ABOVE_ZONE":
      return `ABOVE_ZONE (${fmtPct(distancePct, true)} above entry high)`;
    case "BELOW_ZONE":
      return `BELOW_ZONE (${fmtPct(distancePct, true)} below entry low)`;
    case "INVALIDATED":
      return `INVALIDATED - SL BROKEN (${fmtPct(distancePct, true)} vs entry)`;
    default:
      return "UNKNOWN (Live price unavailable)";
  }
}

function isMacroRegimeTelemetry(
  value: MacroRegimeTelemetry | MacroRegime
): value is MacroRegimeTelemetry {
  return "us" in value || "crypto" in value;
}

export async function copyTextToClipboard(text: string): Promise<boolean> {
  if (
    typeof navigator !== "undefined" &&
    navigator.clipboard &&
    typeof navigator.clipboard.writeText === "function"
  ) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Fall through to legacy textarea fallback
    }
  }

  if (typeof document === "undefined") return false;

  try {
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.setAttribute("readonly", "");
    textarea.style.position = "fixed";
    textarea.style.top = "-9999px";
    textarea.style.left = "-9999px";
    textarea.style.opacity = "0";
    document.body.appendChild(textarea);
    textarea.focus();
    textarea.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(textarea);
    return ok;
  } catch {
    return false;
  }
}

export function formatPickBriefForKen(
  pick: TradePick,
  macroRegime?: MacroRegimeTelemetry | MacroRegime | null
): string {
  const report = pick.catalyst_report ?? null;
  const trace = pick.calculation_trace ?? report?.calculation_trace ?? null;
  const livePrice = pick.current_price ?? pick.live_price_at_check ?? null;
  const plannedRR = Number(pick.rr_ratio);
  const netRR =
    pick.effective_rr != null ? Number(pick.effective_rr) : plannedRR;

  const strategyTag =
    (pick.strategy ?? "").toUpperCase() === "VOLATILITY_SQUEEZE" ||
    (pick.strategy_name ?? "").toLowerCase().includes("squeeze")
      ? "VOL SQUEEZE"
      : "EMA PULLBACK";

  const lines: string[] = [
    "เคน ช่วยพิจารณาแผนนี้หน่อย (Kairo Live Brief)",
    "--------------------------------------------------",
    `Ticker: ${pick.symbol} | Market: ${pick.market} | Strategy: ${strategyTag} (${pick.strategy_name})`,
    "Execution Mode: PAPER (Cost-Adjusted)",
    `Pick Status: ${pick.status.toUpperCase()}`,
    `Current Live Price: ${fmtPrice(livePrice)}`,
    `Live Status: ${formatLiveStatusLine(pick.live_status, pick.distance_to_entry_pct)}`,
    "",
    "[Trade Plan]",
    `- Entry Zone: ${fmtPrice(pick.entry_low)} - ${fmtPrice(pick.entry_high)}`,
    `- Stop-Loss: ${fmtPrice(pick.stop_loss)}`,
    `- Take-Profit: ${fmtPrice(pick.target_price)}`,
    `- R:R Ratio: Plan 1:${Number.isFinite(plannedRR) ? plannedRR.toFixed(2) : "N/A"}${
      pick.effective_rr != null && Number.isFinite(netRR)
        ? ` | Net Eff. R:R 1:${netRR.toFixed(2)}`
        : ""
    }`,
  ];

  // Gap Guardrail & ML Oracle / Calculation Trace highlights
  const quantLines: string[] = [];
  if (pick.gap_status || pick.gap_pct != null) {
    quantLines.push(
      `- Gap Guardrail: ${pick.gap_status ?? "N/A"} (Gap ${fmtPct(pick.gap_pct, false)})`
    );
  }
  if (pick.meta_prob != null) {
    const metaPct = Math.round(Number(pick.meta_prob) * 100);
    const thresholdPct = Math.round((trace?.meta?.threshold ?? 0.55) * 100);
    quantLines.push(
      `- ML Oracle Meta-Prob: ${metaPct}% [${pick.meta_tier ?? "SCORED"}] (Threshold ${thresholdPct}%, Rule Win Prob ${Number(pick.win_prob).toFixed(1)}%)`
    );
  } else if (Number.isFinite(Number(pick.win_prob))) {
    quantLines.push(`- Rule Win Prob: ${Number(pick.win_prob).toFixed(1)}%`);
  }

  const indicators = trace?.technical?.indicators ?? null;
  if (indicators && Object.keys(indicators).length > 0) {
    const indPairs = Object.entries(indicators)
      .slice(0, 6)
      .map(([k, v]) => `${k}=${typeof v === "number" ? fmtPrice(v) : String(v ?? "N/A")}`);
    quantLines.push(`- Technical Trace: ${indPairs.join(", ")}`);
  }

  if (report?.status === "ok" && report.catalyst_summary) {
    quantLines.push(
      `- AI Catalyst (Conviction ${report.conviction_score}/5): ${report.catalyst_summary}`
    );
    if (report.invalidation_trigger) {
      quantLines.push(`- Invalidation Trigger: ${report.invalidation_trigger}`);
    }
  } else if (pick.catalyst_summary) {
    quantLines.push(`- Summary: ${pick.catalyst_summary}`);
  }

  if (quantLines.length > 0) {
    lines.push("", "[Quant & Guardrail Highlights]", ...quantLines);
  }

  // Catalyst & Earnings (Finnhub)
  const catalystCtx = pick.catalyst_context ?? null;
  if (catalystCtx) {
    const catLines: string[] = [];
    if (catalystCtx.is_earnings_blackout) {
      catLines.push(
        `- Earnings: BLACKOUT ACTIVE (${catalystCtx.days_until_earnings ?? 0}d until ${catalystCtx.next_earnings_date ?? "N/A"})`
      );
    } else if (
      catalystCtx.next_earnings_date &&
      catalystCtx.days_until_earnings != null
    ) {
      catLines.push(
        `- Earnings: CLEAR (${catalystCtx.days_until_earnings}d until ${catalystCtx.next_earnings_date})`
      );
    } else if (pick.market === "US") {
      catLines.push("- Earnings: No scheduled earnings within lookahead");
    }

    const headlines = (catalystCtx.news_headlines ?? []).slice(0, 3);
    for (const h of headlines) {
      if (h.headline) {
        catLines.push(`- News [${h.source || "Finnhub"}]: ${h.headline}`);
      }
    }

    if (catLines.length > 0) {
      lines.push("", "[Catalyst & Earnings]", ...catLines);
    }
  }

  // ML Oracle SHAP Drivers
  const shapDrivers = trace?.meta?.feature_contributions ?? [];
  if (Array.isArray(shapDrivers) && shapDrivers.length > 0) {
    const shapLines = shapDrivers.slice(0, 5).map((d) => {
      const sign = d.contribution > 0 ? "+" : "";
      const valStr = Number.isFinite(d.value)
        ? Number(d.value).toFixed(3).replace(/\.?0+$/, "")
        : "N/A";
      return `- ${sign}${d.contribution.toFixed(3)} ${d.feature} (${valStr})`;
    });
    if (
      trace?.meta?.shap_base_value != null &&
      Number.isFinite(trace.meta.shap_base_value)
    ) {
      const baseSign = trace.meta.shap_base_value > 0 ? "+" : "";
      shapLines.unshift(
        `- Base Log-Odds: ${baseSign}${trace.meta.shap_base_value.toFixed(3)}`
      );
    }
    lines.push("", "[ML Oracle SHAP Drivers]", ...shapLines);
  }

  // Macro Regime
  const macroLines: string[] = [];
  if (macroRegime) {
    if (isMacroRegimeTelemetry(macroRegime)) {
      if (macroRegime.us) {
        macroLines.push(
          `- US (${macroRegime.us.benchmark}): ${macroRegime.us.regime}${
            macroRegime.us.ema30 != null && macroRegime.us.ema90 != null
              ? ` (EMA30 ${fmtPrice(macroRegime.us.ema30)} / EMA90 ${fmtPrice(macroRegime.us.ema90)})`
              : ""
          }`
        );
      }
      if (macroRegime.crypto) {
        macroLines.push(
          `- CRYPTO (${macroRegime.crypto.benchmark}): ${macroRegime.crypto.regime}${
            macroRegime.crypto.ema30 != null && macroRegime.crypto.ema90 != null
              ? ` (EMA30 ${fmtPrice(macroRegime.crypto.ema30)} / EMA90 ${fmtPrice(macroRegime.crypto.ema90)})`
              : ""
          }`
        );
      }
    } else {
      macroLines.push(
        `- ${macroRegime.benchmark}: ${macroRegime.regime}${
          macroRegime.ema30 != null && macroRegime.ema90 != null
            ? ` (EMA30 ${fmtPrice(macroRegime.ema30)} / EMA90 ${fmtPrice(macroRegime.ema90)})`
            : ""
        }`
      );
    }
  } else if (trace?.regime) {
    macroLines.push(
      `- ${trace.regime.benchmark}: ${trace.regime.regime}${
        trace.regime.ema30 != null && trace.regime.ema90 != null
          ? ` (EMA30 ${fmtPrice(trace.regime.ema30)} / EMA90 ${fmtPrice(trace.regime.ema90)})`
          : ""
      }`
    );
  }

  if (macroLines.length > 0) {
    lines.push("", "[Macro Regime]", ...macroLines);
  }

  lines.push(
    "",
    "สรุปให้หน่อยว่าควร Approve ให้ Sniper Watch เฝ้าไหม หรือควรข้าม และควรวางขนาดไม้กี่ % ของพอร์ต"
  );

  return lines.join("\n");
}

export function formatMonitorBriefForKen(
  telemetry: LiveTelemetryResponse | null | undefined,
  cryptoTickers?: BinanceTickerItem[],
  edgeMetrics?: EdgeMetricsResponse | null
): string {
  const now = new Date();
  const bkkTime = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Bangkok",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(now);

  const usRegime = telemetry?.macro_regime?.us ?? null;
  const cryptoRegime = telemetry?.macro_regime?.crypto ?? null;
  const ledger = telemetry?.paper_ledger ?? null;
  const agents = telemetry?.agents ?? [];

  const lines: string[] = [
    "เคน ช่วยเช็กภาพรวมพอร์ตและระบบตอนนี้หน่อย (Kairo War Room Brief)",
    "--------------------------------------------------",
    `Timestamp: ${bkkTime} BKK (UTC ${now.toISOString().slice(11, 16)})`,
    "Execution Mode: PAPER (Cost-Adjusted)",
    "",
    "[Macro Regime]",
    `- US (${usRegime?.benchmark ?? "SPY"}): ${usRegime?.regime ?? "UNKNOWN"}${
      usRegime?.ema30 != null && usRegime?.ema90 != null
        ? ` (EMA30 ${fmtPrice(usRegime.ema30)} / EMA90 ${fmtPrice(usRegime.ema90)})`
        : ""
    }`,
    `- CRYPTO (${cryptoRegime?.benchmark ?? "BTCUSDT"}): ${cryptoRegime?.regime ?? "UNKNOWN"}${
      cryptoRegime?.ema30 != null && cryptoRegime?.ema90 != null
        ? ` (EMA30 ${fmtPrice(cryptoRegime.ema30)} / EMA90 ${fmtPrice(cryptoRegime.ema90)})`
        : ""
    }`,
  ];

  const liveTickers = (cryptoTickers ?? []).filter((t) => t.price !== null);
  if (liveTickers.length > 0) {
    const tickerSummary = liveTickers
      .map(
        (t) =>
          `${t.symbol} ${fmtPrice(t.price)} (${
            t.changePct != null ? fmtPct(t.changePct, true) : "N/A"
          })`
      )
      .join(" | ");
    lines.push(`- Crypto Live Spot: ${tickerSummary}`);
  }

  lines.push("", "[Paper Ledger & Risk]");
  if (ledger) {
    lines.push(
      `- Equity: ${fmtUsd(ledger.current_equity)} | Realized PnL: ${fmtSignedUsd(ledger.realized_pnl)}`,
      `- Drawdown: ${(ledger.drawdown_pct * 100).toFixed(2)}% | Win Rate: ${(ledger.win_rate * 100).toFixed(1)}% (${ledger.total_closed_trades} closed)`,
      `- Open Positions: ${ledger.open_positions_count} | Auto-Settle: ${ledger.auto_settlement.tp_hits} TP / ${ledger.auto_settlement.sl_hits} SL`,
      `- Kill Switch: ${ledger.kill_switch_active ? "HALTED (ACTIVE)" : "OK (INACTIVE)"}`
    );
  } else {
    lines.push("- Ledger telemetry not loaded yet.");
  }

  if (edgeMetrics) {
    lines.push(
      "",
      "[Strategy Edge Summary]",
      `- Profit Factor: ${edgeMetrics.profit_factor.toFixed(2)} | Expectancy: ${fmtSignedUsd(edgeMetrics.expectancy_usd)} | Total Fees: ${fmtUsd(edgeMetrics.total_fees_usd)} | Max DD: ${(edgeMetrics.max_drawdown_pct * 100).toFixed(2)}%`
    );
    for (const strat of edgeMetrics.strategies ?? []) {
      lines.push(
        `- ${strat.strategy_name}: ${strat.total_trades} trades | WR ${(strat.win_rate * 100).toFixed(1)}% | PF ${strat.profit_factor.toFixed(2)} | Exp ${fmtSignedUsd(strat.expectancy_usd)}`
      );
    }
  }

  if (agents.length > 0) {
    lines.push("", "[6+2 Agent Pipeline Status]");
    for (const agent of agents) {
      const tickerTag = agent.last_ticker ? ` [${agent.last_ticker}]` : "";
      const summary = agent.last_summary
        ? ` - ${agent.last_summary.slice(0, 110)}`
        : "";
      lines.push(`- ${agent.name}: ${agent.state}${tickerTag}${summary}`);
    }
  }

  lines.push(
    "",
    "สรุปภาพรวมความเสี่ยงตอนนี้ให้หน่อยว่าควรเปิดรับไม้ใหม่เพิ่มไหม หรือควรลดความเสี่ยงรอจังหวะ"
  );

  return lines.join("\n");
}
