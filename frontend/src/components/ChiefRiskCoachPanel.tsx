"use client";

interface ChiefRiskCoachPanelProps {
  metrics: Record<string, unknown>;
  summary?: string;
}

export function ChiefRiskCoachPanel({
  metrics,
  summary,
}: ChiefRiskCoachPanelProps) {
  const action = String(metrics.action ?? "WATCH");
  const currentHeat =
    typeof metrics.current_heat_pct === "number" ? metrics.current_heat_pct : 0;
  const projectedHeat =
    typeof metrics.projected_heat_pct === "number"
      ? metrics.projected_heat_pct
      : currentHeat;
  const maxHeat =
    typeof metrics.max_heat_pct === "number" && metrics.max_heat_pct > 0
      ? metrics.max_heat_pct
      : 3.5;
  const heatPctRatio = Math.min(100, Math.max(0, (projectedHeat / maxHeat) * 100));

  const correlatedRaw = String(metrics.correlated_symbols ?? "").trim();
  const correlatedSymbols = correlatedRaw
    ? correlatedRaw.split(",").map((s) => s.trim()).filter(Boolean)
    : [];

  const lessonsRaw = metrics.recent_memory_lessons;
  const lessons = Array.isArray(lessonsRaw)
    ? lessonsRaw.filter((item): item is string => typeof item === "string" && item.trim().length > 0)
    : [];

  const barColor =
    heatPctRatio >= 90
      ? "bg-kairo-negative"
      : heatPctRatio >= 65
        ? "bg-kairo-caution"
        : "bg-kairo-positive";

  const badgeClass = action.startsWith("REJECT")
    ? "border-kairo-negative/35 bg-kairo-negative/10 text-kairo-negative"
    : action === "SCALE_HEAT"
      ? "border-kairo-caution/35 bg-kairo-caution/10 text-kairo-caution"
      : "border-kairo-positive/35 bg-kairo-positive/10 text-kairo-positive";

  return (
    <div className="rounded-lg border border-slate-400/15 bg-[#090D16]/90 p-3.5 font-mono text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-kairo-border pb-2.5">
        <div>
          <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-ink-muted">
            08 Chief Risk &amp; Coach
          </p>
          <p className="mt-0.5 text-[11px] text-kairo-ink-secondary">
            Portfolio Heat Guard &amp; Reflective Memory
          </p>
        </div>
        <span
          className={`rounded border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider ${badgeClass}`}
        >
          {action}
        </span>
      </div>

      {/* Portfolio Heat Meter */}
      <div className="mt-3 rounded-md border border-kairo-border bg-kairo-card p-3">
        <div className="flex items-center justify-between text-[11px] tabular-nums">
          <span className="text-kairo-ink-secondary">Portfolio Heat</span>
          <span className="font-semibold text-kairo-ink">
            {projectedHeat.toFixed(2)}% / {maxHeat.toFixed(2)}%
          </span>
        </div>
        <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-kairo-elevated">
          <div
            className={`h-full transition-[width] duration-300 ${barColor}`}
            style={{ width: `${heatPctRatio}%` }}
          />
        </div>
        <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[10px] text-kairo-ink-muted tabular-nums">
          <span>Open Heat: {currentHeat.toFixed(2)}%</span>
          <span>
            Correlated:{" "}
            {correlatedSymbols.length > 0 ? correlatedSymbols.join(", ") : "None"}
          </span>
        </div>
        {summary && (
          <p className="mt-2 border-t border-kairo-border pt-2 text-[11px] leading-relaxed text-[#D4D4D8]">
            {summary}
          </p>
        )}
      </div>

      {/* Reflective Memory Log */}
      <div className="mt-3 rounded-md border border-kairo-border bg-kairo-card p-3">
        <p className="text-[10px] font-semibold uppercase tracking-wider text-kairo-ink-secondary">
          Reflective Memory Log
        </p>
        {lessons.length === 0 ? (
          <p className="mt-1.5 text-[11px] text-kairo-ink-muted">
            No closed-trade lessons recorded yet.
          </p>
        ) : (
          <ul className="mt-2 space-y-1.5 text-[11px] text-[#D4D4D8]">
            {lessons.map((lesson, idx) => (
              <li key={idx} className="flex items-start gap-1.5">
                <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-kairo-info" />
                <span className="min-w-0 break-words leading-relaxed">{lesson}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
