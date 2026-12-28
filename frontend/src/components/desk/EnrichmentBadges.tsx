"use client";

import {
  FCD_25TD_HURDLE_PCT,
  type EnrichmentSnapshotRow,
} from "@/lib/usDeskMath";

interface EnrichmentBadgesProps {
  enrichment: EnrichmentSnapshotRow | null | undefined;
  compact?: boolean;
}

export function EnrichmentBadges({
  enrichment,
  compact = false,
}: EnrichmentBadgesProps) {
  const mc = enrichment?.time_machine_mc ?? null;
  const edgar = enrichment?.edgar_catalysts ?? null;
  const mcOk = mc !== null && mc.status === "ok" && typeof mc.tp_hit_prob === "number";

  if (!enrichment || (!mcOk && !edgar)) {
    return (
      <div
        data-testid="enrichment-standby"
        className="flex flex-wrap items-center gap-1.5 font-mono text-[10px] tabular-nums text-kairo-ink-muted"
      >
        <span className="rounded border border-kairo-border bg-kairo-elevated/60 px-1.5 py-0.5 uppercase tracking-wider">
          GHA Enrichment Standby
        </span>
        <span className="rounded border border-kairo-border bg-kairo-elevated/40 px-1.5 py-0.5">
          FCD Hurdle +{FCD_25TD_HURDLE_PCT.toFixed(2)}% (25td)
        </span>
      </div>
    );
  }

  const tpPct = mcOk ? Math.round((mc.tp_hit_prob ?? 0) * 100) : null;
  const slPct = mcOk ? Math.round((mc.sl_hit_prob ?? 0) * 100) : null;
  const beatsFcdPct = mcOk && typeof mc.beats_fcd_prob === "number"
    ? Math.round(mc.beats_fcd_prob * 100)
    : null;
  const expNet = mcOk && typeof mc.expected_net_return_pct === "number"
    ? mc.expected_net_return_pct
    : null;
  const fcdHurdle = mcOk && typeof mc.fcd_hurdle_pct === "number"
    ? mc.fcd_hurdle_pct
    : FCD_25TD_HURDLE_PCT;
  const excessVsFcd = expNet !== null ? expNet - fcdHurdle : null;
  const rtFeeLabel = mcOk && typeof mc.fee_rt_pct === "number"
    ? `${mc.fee_rt_pct.toFixed(3)}%`
    : "0.421%";

  const clusterBuy = edgar?.cluster_buy_signal === true;
  const form4Count = Number(edgar?.recent_form4_count ?? 0);
  const eightKCount = Number(edgar?.recent_8k_count ?? 0);
  const edgarInsiders = Number(edgar?.discretionary_buy_insiders_count ?? 0);
  const edgarOk = edgar?.status === "ok";

  return (
    <div
      data-testid={`enrichment-badges-${enrichment.symbol}`}
      className={`flex flex-wrap items-center gap-1.5 font-mono text-[10px] tabular-nums ${
        compact ? "" : "pt-0.5"
      }`}
    >
      {mcOk && tpPct !== null && slPct !== null && (
        <span
          title={`Time Machine MC (${(mc.n_replays ?? 10000).toLocaleString("en-US")} replays, ${mc.horizon_td ?? 25}td, net of ${rtFeeLabel} RT fee)`}
          className="inline-flex items-center gap-1 rounded border border-kairo-border bg-kairo-elevated/80 px-1.5 py-0.5 text-kairo-ink"
        >
          <span className="text-kairo-ink-muted">MC</span>
          <span className="text-kairo-positive">TP {tpPct}%</span>
          <span className="text-kairo-ink-muted">/</span>
          <span className="text-kairo-negative">SL {slPct}%</span>
          {expNet !== null && (
            <>
              <span className="text-kairo-ink-muted">|</span>
              <span className={expNet >= 0 ? "text-kairo-positive" : "text-kairo-negative"}>
                E[Net] {expNet >= 0 ? "+" : ""}{expNet.toFixed(2)}%
              </span>
            </>
          )}
          {beatsFcdPct !== null && (
            <>
              <span className="text-kairo-ink-muted">|</span>
              <span className="text-kairo-ink-secondary">
                &gt;FCD {beatsFcdPct}%
              </span>
            </>
          )}
        </span>
      )}

      {excessVsFcd !== null && (
        <span
          title={`Expected net return minus native KKP Dime! USD FCD 4.50% carry over 25 trading days (+${fcdHurdle.toFixed(2)}%)`}
          className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-semibold ${
            excessVsFcd >= 0 ? "kairo-tone-positive" : "kairo-tone-caution"
          }`}
        >
          vs FCD 4.50% ({excessVsFcd >= 0 ? "+" : ""}{excessVsFcd.toFixed(2)}%)
        </span>
      )}

      {clusterBuy && (
        <span className="kairo-tone-positive inline-flex items-center rounded border px-1.5 py-0.5 font-semibold uppercase tracking-wider">
          Form 4 Cluster ({edgarInsiders} Insiders)
        </span>
      )}

      {!clusterBuy && form4Count > 0 && (
        <span className="kairo-tone-info inline-flex items-center rounded border px-1.5 py-0.5 font-semibold uppercase tracking-wider">
          Form 4 ({form4Count})
        </span>
      )}

      {eightKCount > 0 && (
        <span className="kairo-tone-caution inline-flex items-center rounded border px-1.5 py-0.5 font-semibold uppercase tracking-wider">
          8-K ({eightKCount})
        </span>
      )}

      {edgarOk && !clusterBuy && form4Count === 0 && eightKCount === 0 && (
        <span className="rounded border border-kairo-border bg-kairo-elevated/60 px-1.5 py-0.5 uppercase tracking-wider text-kairo-ink-muted">
          EDGAR Clear
        </span>
      )}
    </div>
  );
}
