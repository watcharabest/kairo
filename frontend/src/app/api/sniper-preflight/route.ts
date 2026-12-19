import { NextResponse } from "next/server";
import { createClient } from "@supabase/supabase-js";

export const dynamic = "force-dynamic";

interface PreflightPayload {
  status: "ok" | "fallback";
  should_wake_backend: boolean;
  approved_picks: number;
  open_positions: number;
  open_us_desk_positions: number;
  checked_at: string;
  reason?: string;
}

function jsonNoStore(payload: PreflightPayload) {
  return NextResponse.json(payload, {
    status: 200,
    headers: {
      "Cache-Control": "no-store, max-age=0",
    },
  });
}

export async function GET() {
  const checkedAt = new Date().toISOString();
  const url = (process.env.NEXT_PUBLIC_SUPABASE_URL ?? "").trim();
  const anonKey = (process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY ?? "").trim();

  if (
    !url ||
    !anonKey ||
    url.includes("your-project") ||
    anonKey.startsWith("your-")
  ) {
    return jsonNoStore({
      status: "fallback",
      should_wake_backend: true,
      approved_picks: 0,
      open_positions: 0,
      open_us_desk_positions: 0,
      checked_at: checkedAt,
      reason: "Supabase environment variables not configured; fail-safe wake enabled.",
    });
  }

  try {
    const supabase = createClient(url, anonKey, {
      auth: { persistSession: false },
    });

    const [picksRes, ledgerRes, deskRes] = await Promise.all([
      supabase
        .from("kairo_trade_picks")
        .select("id", { count: "exact", head: true })
        .eq("status", "approved")
        .is("invalidated_at", null),
      supabase
        .from("kairo_paper_ledger")
        .select("trade_id, event_type")
        .order("created_at", { ascending: true }),
      supabase
        .from("kairo_us_desk_positions")
        .select("id", { count: "exact", head: true })
        .eq("status", "OPEN"),
    ]);

    if (picksRes.error || ledgerRes.error) {
      const errMsg = picksRes.error?.message || ledgerRes.error?.message || "Supabase query error";
      return jsonNoStore({
        status: "fallback",
        should_wake_backend: true,
        approved_picks: 0,
        open_positions: 0,
        open_us_desk_positions: 0,
        checked_at: checkedAt,
        reason: `Preflight query failed (${errMsg}); fail-safe wake enabled.`,
      });
    }

    const approvedPicks = typeof picksRes.count === "number" ? picksRes.count : 0;
    // Gracefully treat pre-Migration 012 missing table as 0 (never trigger false wakeups).
    const openUsDeskPositions =
      !deskRes.error && typeof deskRes.count === "number" ? deskRes.count : 0;

    const openTradeIds = new Set<string>();
    const ledgerRows = (ledgerRes.data ?? []) as Array<{
      trade_id?: string | null;
      event_type?: string | null;
    }>;
    for (const row of ledgerRows) {
      const tradeId = String(row.trade_id ?? "").trim();
      const evType = String(row.event_type ?? "").trim();
      if (!tradeId) continue;
      if (evType === "OPEN") {
        openTradeIds.add(tradeId);
      } else if (
        evType === "CLOSE_TP" ||
        evType === "CLOSE_SL" ||
        evType === "CLOSE_MANUAL" ||
        evType === "CLOSE_TIME_STOP"
      ) {
        openTradeIds.delete(tradeId);
      }
    }

    const openPositions = openTradeIds.size;
    const shouldWakeBackend =
      approvedPicks > 0 || openPositions > 0 || openUsDeskPositions > 0;

    return jsonNoStore({
      status: "ok",
      should_wake_backend: shouldWakeBackend,
      approved_picks: approvedPicks,
      open_positions: openPositions,
      open_us_desk_positions: openUsDeskPositions,
      checked_at: checkedAt,
    });
  } catch (err) {
    const msg = err instanceof Error ? err.message : "Unknown error";
    return jsonNoStore({
      status: "fallback",
      should_wake_backend: true,
      approved_picks: 0,
      open_positions: 0,
      open_us_desk_positions: 0,
      checked_at: checkedAt,
      reason: `Preflight exception (${msg}); fail-safe wake enabled.`,
    });
  }
}
