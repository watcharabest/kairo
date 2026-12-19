import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";
export const maxDuration = 30;

export async function POST(request: Request) {
  let rawBody: Record<string, unknown>;
  try {
    const parsed = await request.json();
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw new Error("invalid");
    }
    rawBody = parsed as Record<string, unknown>;
  } catch {
    return NextResponse.json(
      { detail: "Invalid JSON request body." },
      { status: 400, headers: { "Cache-Control": "no-store" } }
    );
  }

  const positionId =
    typeof rawBody.position_id === "string" ? rawBody.position_id.trim() : "";
  const actualExitPrice = Number(rawBody.actual_exit_price);
  if (!positionId || !Number.isFinite(actualExitPrice) || actualExitPrice <= 0) {
    return NextResponse.json(
      { detail: "position_id and positive actual_exit_price are required." },
      { status: 422, headers: { "Cache-Control": "no-store" } }
    );
  }

  const secret = (
    process.env.KAIRO_CRON_SECRET ||
    process.env.CRON_SECRET ||
    ""
  ).trim();
  if (!secret) {
    return NextResponse.json(
      { detail: "Server operator secret not configured on Vercel" },
      { status: 500, headers: { "Cache-Control": "no-store" } }
    );
  }

  const backendUrl = (
    process.env.KAIRO_API_URL ||
    process.env.NEXT_PUBLIC_API_URL ||
    ""
  )
    .trim()
    .replace(/\/+$/, "");
  if (!backendUrl) {
    return NextResponse.json(
      { detail: "Backend API URL not configured on Vercel" },
      { status: 500, headers: { "Cache-Control": "no-store" } }
    );
  }

  const upstreamPayload = {
    actual_exit_price: actualExitPrice,
    actual_exit_date: rawBody.actual_exit_date ?? null,
    used_free_quota_leg: Boolean(rawBody.used_free_quota_leg),
    close_reason: rawBody.close_reason ?? null,
    note: rawBody.note ?? null,
  };

  try {
    const upstream = await fetch(
      `${backendUrl}/api/us-desk/positions/${encodeURIComponent(positionId)}/close`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Cron-Secret": secret,
        },
        body: JSON.stringify(upstreamPayload),
        cache: "no-store",
      }
    );

    const contentType = upstream.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      const data = await upstream.json();
      return NextResponse.json(data, {
        status: upstream.status,
        headers: { "Cache-Control": "no-store" },
      });
    }
    const text = await upstream.text();
    return NextResponse.json(
      { detail: text || upstream.statusText },
      { status: upstream.status, headers: { "Cache-Control": "no-store" } }
    );
  } catch (err) {
    const msg = err instanceof Error ? err.message : "Upstream request failed";
    return NextResponse.json(
      { detail: `Failed to reach Kairo backend: ${msg}` },
      { status: 502, headers: { "Cache-Control": "no-store" } }
    );
  }
}
