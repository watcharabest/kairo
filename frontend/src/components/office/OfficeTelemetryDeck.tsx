"use client";

import { useState } from "react";
import { ChevronDown, ChevronUp } from "lucide-react";
import { EdgeAnalyticsPanel } from "@/components/EdgeAnalyticsPanel";
import { ProximityRadarPanel } from "@/components/ProximityRadarPanel";
import {
  RawTerminalAccordion,
  type RealtimeStatus,
} from "@/components/RawTerminalAccordion";
import { FunnelTelemetryStrip } from "@/components/monitor/FunnelTelemetryStrip";
import { MistakeLabPanel } from "@/components/monitor/MistakeLabPanel";
import type { ProximityRadarItem } from "@/lib/proximityRadar";
import type {
  AgentMemoryRow,
  BotLog,
  EdgeAnalyticsTier,
  EdgeMetricsResponse,
  Market,
  ScanFunnelTelemetry,
} from "@/lib/types";

export type OfficeTelemetryTabId = "funnel" | "radar" | "edge" | "stream" | "mistake";

const TELEMETRY_TABS: ReadonlyArray<{ id: OfficeTelemetryTabId; label: string }> = [
  { id: "funnel", label: "Scan Funnel" },
  { id: "radar", label: "Proximity Radar" },
  { id: "edge", label: "Edge Analytics" },
  { id: "stream", label: "Raw System Stream" },
  { id: "mistake", label: "Mistake Lab" },
];

interface OfficeTelemetryDeckProps {
  funnel: ScanFunnelTelemetry | null;
  radarItems: ProximityRadarItem[];
  edgeMetrics: EdgeMetricsResponse;
  metricsByTier: Record<EdgeAnalyticsTier, EdgeMetricsResponse>;
  logs: BotLog[];
  rtStatus: RealtimeStatus;
  engineStatusLabel: string;
  engineStatusColor: string;
  activePicksCount: number;
  scanningKey: string | null;
  memoryRows: AgentMemoryRow[];
  onTriggerScan: (market: Market, demoMode: boolean) => void;
  onEnterReplay: (market: Market) => void;
  onRefresh: () => void;
}

export function OfficeTelemetryDeck({
  funnel,
  radarItems,
  edgeMetrics,
  metricsByTier,
  logs,
  rtStatus,
  engineStatusLabel,
  engineStatusColor,
  activePicksCount,
  scanningKey,
  memoryRows,
  onTriggerScan,
  onEnterReplay,
  onRefresh,
}: OfficeTelemetryDeckProps) {
  const [openTab, setOpenTab] = useState<OfficeTelemetryTabId | null>(null);
  const [lastTab, setLastTab] = useState<OfficeTelemetryTabId>("funnel");

  const isExpanded = openTab !== null;

  function handleSelectTab(tabId: OfficeTelemetryTabId) {
    setLastTab(tabId);
    setOpenTab((prev) => (prev === tabId ? null : tabId));
  }

  function handleToggleDeck() {
    setOpenTab((prev) => (prev === null ? lastTab : null));
  }

  return (
    <section
      aria-label="Office Read-Only Telemetry Deck"
      data-testid="office-telemetry-deck"
      className="kairo-bento-card overflow-hidden rounded-xl"
    >
      <div className="flex flex-col gap-3 border-b border-kairo-border px-4 py-3 sm:flex-row sm:items-center sm:justify-between sm:px-5">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-gold">
              Operational Telemetry
            </h2>
            <span className="rounded border border-kairo-border bg-kairo-elevated px-1.5 py-0.5 font-mono text-[9px] font-semibold uppercase tracking-wider text-kairo-ink-muted">
              Read-Only · Supabase
            </span>
          </div>
          <p className="mt-0.5 text-xs text-kairo-ink-muted">
            Legacy Monitor panels preserved below the office floor: select any module to expand.
          </p>
        </div>

        <button
          type="button"
          data-testid="telemetry-deck-toggle"
          aria-expanded={isExpanded}
          onClick={handleToggleDeck}
          className="inline-flex min-h-[34px] shrink-0 items-center justify-center gap-1.5 rounded-lg border border-kairo-border bg-kairo-elevated px-3 font-mono text-[10px] font-semibold uppercase tracking-wider text-kairo-ink transition-colors hover:border-kairo-gold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold"
        >
          {isExpanded ? (
            <>
              <ChevronUp className="h-3.5 w-3.5 text-kairo-gold" aria-hidden="true" />
              Collapse
            </>
          ) : (
            <>
              <ChevronDown className="h-3.5 w-3.5 text-kairo-gold" aria-hidden="true" />
              Expand
            </>
          )}
        </button>
      </div>

      {/* Tab Strip */}
      <div
        role="tablist"
        aria-label="Telemetry modules"
        className="flex flex-wrap gap-1.5 bg-kairo-elevated/45 px-4 py-2.5 sm:px-5"
      >
        {TELEMETRY_TABS.map((tab) => {
          const active = openTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={active}
              data-testid={`telemetry-tab-${tab.id}`}
              onClick={() => handleSelectTab(tab.id)}
              className={`min-h-[34px] rounded-md border px-2.5 font-mono text-[10px] font-semibold uppercase tracking-wider transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold ${
                active
                  ? "kairo-gold-pill"
                  : "border-kairo-border bg-kairo-card text-kairo-ink-secondary hover:border-kairo-border-strong hover:text-kairo-ink"
              }`}
            >
              {tab.label}
            </button>
          );
        })}
      </div>

      {openTab !== null && (
        <div
          role="tabpanel"
          data-testid={`telemetry-panel-${openTab}`}
          className="border-t border-kairo-border p-3 sm:p-4"
        >
          {openTab === "funnel" && (
            <FunnelTelemetryStrip funnel={funnel} marketScope="US" />
          )}
          {openTab === "radar" && (
            <ProximityRadarPanel items={radarItems} />
          )}
          {openTab === "edge" && (
            <EdgeAnalyticsPanel
              metrics={edgeMetrics}
              metricsByTier={metricsByTier}
            />
          )}
          {openTab === "stream" && (
            <RawTerminalAccordion
              logs={logs}
              rtStatus={rtStatus}
              engineStatusLabel={engineStatusLabel}
              engineStatusColor={engineStatusColor}
              activePicksCount={activePicksCount}
              scanningKey={scanningKey}
              onTriggerScan={onTriggerScan}
              onEnterReplay={onEnterReplay}
              onRefresh={onRefresh}
            />
          )}
          {openTab === "mistake" && (
            <MistakeLabPanel memoryRows={memoryRows} />
          )}
        </div>
      )}
    </section>
  );
}
