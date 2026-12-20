"use client";

import type { InvestmentCommitteeResult } from "@/lib/types";

interface InvestmentCommitteePanelProps {
  committee?: InvestmentCommitteeResult | null;
}

function verdictBadgeClass(
  verdict: InvestmentCommitteeResult["verdict"],
  degraded: boolean
): string {
  if (degraded) {
    return "border-kairo-caution/35 bg-kairo-caution/10 text-kairo-caution";
  }
  switch (verdict) {
    case "APPROVE":
      return "border-kairo-positive/35 bg-kairo-positive/10 text-kairo-positive";
    case "REDUCE_SIZE":
      return "border-kairo-caution/35 bg-kairo-caution/10 text-kairo-caution";
    case "REJECT":
      return "border-kairo-negative/35 bg-kairo-negative/10 text-kairo-negative";
  }
}

function verdictLabel(committee: InvestmentCommitteeResult): string {
  if (committee.degraded) {
    return "DEGRADED (1.0x)";
  }
  if (committee.verdict === "REDUCE_SIZE") {
    return `REDUCE_SIZE (${committee.size_multiplier.toFixed(2)}x)`;
  }
  if (committee.verdict === "REJECT") {
    return "REJECT (0.00x)";
  }
  return "APPROVE (1.00x)";
}

export function InvestmentCommitteePanel({
  committee,
}: InvestmentCommitteePanelProps) {
  if (!committee) {
    return null;
  }

  const judge = committee.judge_verdict ?? null;
  const bull = committee.bull_brief ?? null;
  const bear = committee.bear_brief ?? null;
  const telemetry = committee.telemetry ?? {};
  const tier1Model =
    telemetry.bull_model || telemetry.bear_model || "n/a";
  const tier2Model = telemetry.judge_model || "n/a";
  const latencySec =
    typeof telemetry.total_latency_ms === "number"
      ? `${(telemetry.total_latency_ms / 1000).toFixed(2)}s`
      : "n/a";

  return (
    <div className="rounded-lg border border-kairo-border bg-kairo-canvas p-3.5 font-mono text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-kairo-border pb-2.5">
        <div>
          <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-ink-muted">
            07 Investment Committee
          </p>
          <p className="mt-0.5 text-[11px] text-kairo-ink-secondary">
            Bull/Bear Debate &amp; Portfolio Judge Verdict
          </p>
        </div>
        <span
          className={`rounded border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider tabular-nums ${verdictBadgeClass(
            committee.verdict,
            committee.degraded
          )}`}
        >
          {verdictLabel(committee)}
        </span>
      </div>

      {committee.degraded && committee.degraded_reason && (
        <div className="mt-2.5 rounded border border-kairo-caution/35 bg-kairo-caution/10 px-2.5 py-2 text-[11px] text-kairo-caution">
          Degraded fallback: {committee.degraded_reason}
        </div>
      )}

      {judge && (
        <div className="mt-3 rounded-md border border-kairo-border bg-kairo-card p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[10px] font-semibold uppercase tracking-wider text-kairo-ink">
              Portfolio Judge Synthesis
            </span>
            <span className="text-[10px] tabular-nums text-kairo-ink-secondary">
              Confidence: {judge.confidence}/100
            </span>
          </div>
          <p className="mt-1.5 text-[11px] font-semibold text-kairo-ink">
            Key Factor: {judge.key_deciding_factor}
          </p>
          <p className="mt-1 break-words leading-relaxed text-[#D4D4D8]">
            {judge.rationale}
          </p>
          {judge.dissent_note && (
            <p className="mt-1.5 border-t border-kairo-border pt-1.5 text-[11px] text-kairo-ink-secondary">
              Dissent Note: {judge.dissent_note}
            </p>
          )}
        </div>
      )}

      {(bull || bear) && (
        <div className="mt-3 grid grid-cols-1 gap-2.5 md:grid-cols-2">
          {bull && (
            <div className="rounded-md border border-kairo-positive/35 bg-kairo-card p-3">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-kairo-positive">
                  07-A Bull Advocate
                </span>
                <span className="text-[10px] tabular-nums text-kairo-positive">
                  {bull.conviction_score}/100
                </span>
              </div>
              <p className="mt-1.5 break-words leading-relaxed text-[#D4D4D8]">
                {bull.thesis}
              </p>
              {bull.key_points.length > 0 && (
                <ul className="mt-2 space-y-1 text-[11px] text-kairo-ink-secondary">
                  {bull.key_points.map((pt, idx) => (
                    <li key={idx} className="flex items-start gap-1.5">
                      <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-kairo-positive" />
                      <span className="min-w-0 break-words">{pt}</span>
                    </li>
                  ))}
                </ul>
              )}
              <p className="mt-2 border-t border-kairo-border pt-1.5 text-[10px] text-kairo-ink-muted">
                Invalidation: {bull.invalidation_risk}
              </p>
            </div>
          )}

          {bear && (
            <div className="rounded-md border border-kairo-negative/35 bg-kairo-card p-3">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-kairo-negative">
                  07-B Bear Devil&apos;s Advocate
                </span>
                <span className="text-[10px] tabular-nums text-kairo-negative">
                  {bear.conviction_score}/100
                </span>
              </div>
              <p className="mt-1.5 break-words leading-relaxed text-[#D4D4D8]">
                {bear.thesis}
              </p>
              {bear.key_points.length > 0 && (
                <ul className="mt-2 space-y-1 text-[11px] text-kairo-ink-secondary">
                  {bear.key_points.map((pt, idx) => (
                    <li key={idx} className="flex items-start gap-1.5">
                      <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-kairo-negative" />
                      <span className="min-w-0 break-words">{pt}</span>
                    </li>
                  ))}
                </ul>
              )}
              <p className="mt-2 border-t border-kairo-border pt-1.5 text-[10px] text-kairo-ink-muted">
                Invalidation: {bear.invalidation_risk}
              </p>
            </div>
          )}
        </div>
      )}

      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-kairo-border pt-2 text-[10px] tabular-nums text-kairo-ink-muted">
        <span>
          Tier 1: {tier1Model} | Tier 2: {tier2Model}
        </span>
        <span>Latency: {latencySec}</span>
      </div>
    </div>
  );
}
