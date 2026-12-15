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
    return "border-amber-500/40 bg-amber-950/30 text-[#F59E0B]";
  }
  switch (verdict) {
    case "APPROVE":
      return "border-emerald-500/40 bg-emerald-950/30 text-[#10B981]";
    case "REDUCE_SIZE":
      return "border-amber-500/40 bg-amber-950/30 text-[#F59E0B]";
    case "REJECT":
      return "border-rose-500/40 bg-rose-950/30 text-[#F43F5E]";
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
    <div className="rounded-lg border border-[#27272A] bg-[#09090B] p-3.5 font-mono text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#27272A] pb-2.5">
        <div>
          <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-[#71717A]">
            07 Investment Committee
          </p>
          <p className="mt-0.5 text-[11px] text-[#A1A1AA]">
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
        <div className="mt-2.5 rounded border border-amber-500/30 bg-amber-950/20 px-2.5 py-2 text-[11px] text-[#F59E0B]">
          Degraded fallback: {committee.degraded_reason}
        </div>
      )}

      {judge && (
        <div className="mt-3 rounded-md border border-[#27272A] bg-[#111113] p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[10px] font-semibold uppercase tracking-wider text-[#FAFAFA]">
              Portfolio Judge Synthesis
            </span>
            <span className="text-[10px] tabular-nums text-[#A1A1AA]">
              Confidence: {judge.confidence}/100
            </span>
          </div>
          <p className="mt-1.5 text-[11px] font-semibold text-[#FAFAFA]">
            Key Factor: {judge.key_deciding_factor}
          </p>
          <p className="mt-1 break-words leading-relaxed text-[#D4D4D8]">
            {judge.rationale}
          </p>
          {judge.dissent_note && (
            <p className="mt-1.5 border-t border-[#27272A] pt-1.5 text-[11px] text-[#A1A1AA]">
              Dissent Note: {judge.dissent_note}
            </p>
          )}
        </div>
      )}

      {(bull || bear) && (
        <div className="mt-3 grid grid-cols-1 gap-2.5 md:grid-cols-2">
          {bull && (
            <div className="rounded-md border border-emerald-500/25 bg-[#111113] p-3">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-[#10B981]">
                  07-A Bull Advocate
                </span>
                <span className="text-[10px] tabular-nums text-[#10B981]">
                  {bull.conviction_score}/100
                </span>
              </div>
              <p className="mt-1.5 break-words leading-relaxed text-[#D4D4D8]">
                {bull.thesis}
              </p>
              {bull.key_points.length > 0 && (
                <ul className="mt-2 space-y-1 text-[11px] text-[#A1A1AA]">
                  {bull.key_points.map((pt, idx) => (
                    <li key={idx} className="flex items-start gap-1.5">
                      <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-[#10B981]" />
                      <span className="min-w-0 break-words">{pt}</span>
                    </li>
                  ))}
                </ul>
              )}
              <p className="mt-2 border-t border-[#27272A] pt-1.5 text-[10px] text-[#71717A]">
                Invalidation: {bull.invalidation_risk}
              </p>
            </div>
          )}

          {bear && (
            <div className="rounded-md border border-rose-500/25 bg-[#111113] p-3">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-[#F43F5E]">
                  07-B Bear Devil&apos;s Advocate
                </span>
                <span className="text-[10px] tabular-nums text-[#F43F5E]">
                  {bear.conviction_score}/100
                </span>
              </div>
              <p className="mt-1.5 break-words leading-relaxed text-[#D4D4D8]">
                {bear.thesis}
              </p>
              {bear.key_points.length > 0 && (
                <ul className="mt-2 space-y-1 text-[11px] text-[#A1A1AA]">
                  {bear.key_points.map((pt, idx) => (
                    <li key={idx} className="flex items-start gap-1.5">
                      <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-[#F43F5E]" />
                      <span className="min-w-0 break-words">{pt}</span>
                    </li>
                  ))}
                </ul>
              )}
              <p className="mt-2 border-t border-[#27272A] pt-1.5 text-[10px] text-[#71717A]">
                Invalidation: {bear.invalidation_risk}
              </p>
            </div>
          )}
        </div>
      )}

      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-[#27272A] pt-2 text-[10px] tabular-nums text-[#71717A]">
        <span>
          Tier 1: {tier1Model} | Tier 2: {tier2Model}
        </span>
        <span>Latency: {latencySec}</span>
      </div>
    </div>
  );
}
