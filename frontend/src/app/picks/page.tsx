"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Check, RefreshCw, Send, X } from "lucide-react";
import { getApiBaseUrl, getSupabaseClient } from "@/lib/supabase";
import type { Market, PickStatus, TradePick } from "@/lib/types";

type MarketFilter = "ALL" | Market;
type StatusFilter = "pending" | "approved" | "all";

function formatPrice(val: number): string {
  const num = Number(val);
  if (!Number.isFinite(num)) return "—";
  const decimals = num < 10 ? 4 : 2;
  return num.toLocaleString("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

function statusPillMeta(status: PickStatus): { label: string; dot: string } {
  switch (status) {
    case "approved":
      return { label: "Approved", dot: "bg-[#10B981]" };
    case "alerted":
      return { label: "Alerted", dot: "bg-[#10B981]" };
    case "rejected":
      return { label: "Rejected", dot: "bg-[#F43F5E]" };
    case "skipped_gap":
      return { label: "Skipped Gap", dot: "bg-[#F59E0B]" };
    default:
      return { label: "Pending", dot: "bg-[#F59E0B]" };
  }
}

export default function PicksPage() {
  const [picks, setPicks] = useState<TradePick[]>([]);
  const [marketFilter, setMarketFilter] = useState<MarketFilter>("ALL");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("pending");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadPicks = useCallback(async () => {
    const supabase = getSupabaseClient();
    if (!supabase) return;

    const { data, error: queryError } = await supabase
      .from("kairo_trade_picks")
      .select("*")
      .order("created_at", { ascending: false })
      .limit(100);

    if (queryError) {
      setError(queryError.message);
      return;
    }
    if (data) {
      setPicks(data as TradePick[]);
    }
  }, []);

  useEffect(() => {
    void loadPicks();

    const supabase = getSupabaseClient();
    if (!supabase) return;

    const channel = supabase
      .channel("kairo-picks")
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_trade_picks" },
        () => {
          void loadPicks();
        }
      )
      .subscribe();

    return () => {
      void supabase.removeChannel(channel);
    };
  }, [loadPicks]);

  const filteredPicks = useMemo(() => {
    return picks.filter((pick) => {
      if (marketFilter !== "ALL" && pick.market !== marketFilter) return false;
      if (statusFilter !== "all" && pick.status !== statusFilter) return false;
      return true;
    });
  }, [picks, marketFilter, statusFilter]);

  async function handleAction(pickId: string, action: "approve" | "reject") {
    setBusyId(pickId);
    setError(null);
    setFeedback(null);

    try {
      const res = await fetch(
        `${getApiBaseUrl()}/api/picks/${pickId}/${action}`,
        { method: "POST" }
      );
      if (!res.ok) {
        const detail = await res.text();
        throw new Error(`HTTP ${res.status}: ${detail || res.statusText}`);
      }

      const nextStatus: PickStatus =
        action === "approve" ? "approved" : "rejected";
      setPicks((prev) =>
        prev.map((p) => (p.id === pickId ? { ...p, status: nextStatus } : p))
      );
      setFeedback(
        action === "approve"
          ? "Pick approved and LINE Flex alert dispatched."
          : "Pick marked as rejected."
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-[#FAFAFA]">
            Trade Picks
          </h1>
          <p className="mt-0.5 text-xs text-[#A1A1AA]">
            Validated setups (R:R ≥ 1:2.0) awaiting approval for LINE Flex
            alerts.
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadPicks()}
          className="inline-flex w-fit items-center gap-1.5 rounded-lg border border-[#27272A] bg-[#18181B] px-3 py-1.5 text-xs text-[#A1A1AA] transition-colors hover:text-[#FAFAFA]"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Sync Picks
        </button>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#27272A] pb-3">
        <div className="flex items-center gap-1 rounded-lg border border-[#27272A] bg-[#111113] p-1">
          {(["ALL", "US", "CRYPTO"] as const).map((m) => (
            <button
              key={m}
              type="button"
              onClick={() => setMarketFilter(m)}
              className={`rounded-md px-3 py-1 text-xs font-medium transition-colors ${
                marketFilter === m
                  ? "bg-zinc-100 text-zinc-950"
                  : "text-[#A1A1AA] hover:text-[#FAFAFA]"
              }`}
            >
              {m}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-1 rounded-lg border border-[#27272A] bg-[#111113] p-1">
          {(["pending", "approved", "all"] as const).map((st) => (
            <button
              key={st}
              type="button"
              onClick={() => setStatusFilter(st)}
              className={`rounded-md px-3 py-1 text-xs font-medium capitalize transition-colors ${
                statusFilter === st
                  ? "bg-[#18181B] text-[#FAFAFA]"
                  : "text-[#71717A] hover:text-[#A1A1AA]"
              }`}
            >
              {st}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div
          role="alert"
          aria-live="polite"
          className="rounded-lg border border-rose-500/30 bg-rose-950/30 px-3.5 py-2.5 text-xs text-[#F43F5E]"
        >
          {error}
        </div>
      )}

      {feedback && (
        <div
          aria-live="polite"
          className="rounded-lg border border-emerald-500/30 bg-emerald-950/20 px-3.5 py-2.5 text-xs text-[#10B981]"
        >
          {feedback}
        </div>
      )}

      {filteredPicks.length === 0 ? (
        <div className="rounded-xl border border-[#27272A] bg-[#111113] px-5 py-12 text-center">
          <p className="text-sm font-medium text-[#FAFAFA]">
            No trade picks match this filter
          </p>
          <p className="mt-1 text-xs text-[#71717A]">
            Run a US or Crypto demo scan from Monitor, or switch status filter
            to All.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {filteredPicks.map((pick) => {
            const pill = statusPillMeta(pick.status);
            const isBusy = busyId === pick.id;
            const isPending = pick.status === "pending";

            return (
              <article
                key={pick.id}
                className="divide-y divide-[#27272A]/80 rounded-xl border border-[#27272A] bg-[#111113] px-5 transition-colors duration-150 hover:border-zinc-700"
              >
                <div className="flex items-start justify-between gap-3 py-4">
                  <div>
                    <div className="flex items-center gap-2">
                      <h2 className="font-mono text-base font-semibold text-[#FAFAFA]">
                        {pick.symbol}
                      </h2>
                      <span className="rounded border border-[#27272A] bg-[#18181B] px-1.5 py-0.5 font-mono text-[10px] font-medium text-[#A1A1AA]">
                        {pick.market}
                      </span>
                      <span className="inline-flex items-center gap-1 rounded-full border border-[#27272A] bg-[#18181B] px-2 py-0.5 text-[10px] font-medium text-[#A1A1AA]">
                        <span className={`h-1.5 w-1.5 rounded-full ${pill.dot}`} />
                        {pill.label}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-[#A1A1AA]">
                      {pick.strategy_name}
                    </p>
                  </div>

                  <div className="flex shrink-0 flex-col items-end gap-1 font-mono tabular-nums">
                    <span className="rounded-md border border-[#27272A] bg-[#18181B] px-2 py-0.5 text-xs font-semibold text-[#F59E0B]">
                      1:{Number(pick.rr_ratio).toFixed(2)}
                    </span>
                    <span className="text-[11px] text-[#A1A1AA]">
                      Win {Number(pick.win_prob).toFixed(1)}%
                    </span>
                  </div>
                </div>

                <div className="grid grid-cols-3 gap-3 py-3.5 font-mono tabular-nums">
                  <div>
                    <p className="font-sans text-[11px] text-[#71717A]">
                      Entry Zone
                    </p>
                    <p className="mt-1 text-xs font-semibold text-[#FAFAFA]">
                      {formatPrice(pick.entry_low)}–{formatPrice(pick.entry_high)}
                    </p>
                  </div>
                  <div>
                    <p className="font-sans text-[11px] text-[#71717A]">
                      Stop-Loss
                    </p>
                    <p className="mt-1 text-xs font-semibold text-[#F43F5E]">
                      {formatPrice(pick.stop_loss)}
                    </p>
                  </div>
                  <div>
                    <p className="font-sans text-[11px] text-[#71717A]">
                      Target
                    </p>
                    <p className="mt-1 text-xs font-semibold text-[#10B981]">
                      {formatPrice(pick.target_price)}
                    </p>
                  </div>
                </div>

                <div className="py-3.5">
                  <p className="text-xs leading-relaxed text-[#A1A1AA]">
                    {pick.catalyst_summary || "Rule-based setup passed risk gate."}
                  </p>
                </div>

                <div className="flex items-center justify-between gap-2 py-3.5">
                  {isPending ? (
                    <>
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => void handleAction(pick.id, "approve")}
                        className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-zinc-100 px-3 py-2 text-xs font-semibold text-zinc-950 transition-colors hover:bg-white disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        <Send className="h-3.5 w-3.5" />
                        {isBusy ? "Sending..." : "Approve → LINE Alert"}
                      </button>
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => void handleAction(pick.id, "reject")}
                        className="inline-flex items-center justify-center gap-1 rounded-lg border border-[#27272A] bg-[#18181B] px-3 py-2 text-xs font-medium text-[#A1A1AA] transition-colors hover:border-zinc-600 hover:text-[#FAFAFA] disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        <X className="h-3.5 w-3.5" />
                        Reject
                      </button>
                    </>
                  ) : (
                    <div className="flex w-full items-center justify-between text-xs text-[#71717A]">
                      <span className="inline-flex items-center gap-1.5">
                        <Check className="h-3.5 w-3.5 text-[#10B981]" />
                        Decision recorded ({pill.label})
                      </span>
                      <span className="font-mono text-[11px] tabular-nums">
                        {new Date(pick.created_at).toLocaleDateString("en-GB")}
                      </span>
                    </div>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}
