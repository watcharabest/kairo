import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";
export const maxDuration = 60;

type AllowedMarket = "US";

interface DispatchPayload {
  market: AllowedMarket;
  demo_mode: boolean;
}

function parseDispatchBody(raw: unknown): { payload: DispatchPayload | null; decommissioned?: boolean } {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    return { payload: null };
  }
  const rec = raw as Record<string, unknown>;
  const marketRaw =
    typeof rec.market === "string" ? rec.market.toUpperCase().trim() : "";
  if (marketRaw === "CRYPTO") {
    return { payload: null, decommissioned: true };
  }
  if (marketRaw !== "US") {
    return { payload: null };
  }
  const demoMode = Boolean(rec.demo_mode);
  return {
    payload: {
      market: "US",
      demo_mode: demoMode,
    },
  };
}

export async function POST(request: Request) {
  let rawBody: unknown;
  try {
    rawBody = await request.json();
  } catch {
    return NextResponse.json(
      { detail: "Invalid JSON request body." },
      { status: 400, headers: { "Cache-Control": "no-store" } }
    );
  }

  const parsedResult = parseDispatchBody(rawBody);
  if (parsedResult.decommissioned) {
    return NextResponse.json(
      { detail: "Crypto market is decommissioned in v0.9.0; Kairo is US-equities only." },
      { status: 410, headers: { "Cache-Control": "no-store" } }
    );
  }
  const parsed = parsedResult.payload;
  if (!parsed) {
    return NextResponse.json(
      { detail: "Invalid payload: market must be 'US'." },
      { status: 400, headers: { "Cache-Control": "no-store" } }
    );
  }

  const secret = (
    process.env.KAIRO_CRON_SECRET ||
    process.env.CRON_SECRET ||
    ""
  ).trim();
  if (!secret) {
    return NextResponse.json(
      { detail: "Server dispatch secret not configured on Vercel" },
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

  try {
    const upstream = await fetch(`${backendUrl}/jobs/scan`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Cron-Secret": secret,
      },
      body: JSON.stringify({
        market: parsed.market,
        demo_mode: parsed.demo_mode,
      }),
      cache: "no-store",
    });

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
      {
        status: upstream.status,
        headers: { "Cache-Control": "no-store" },
      }
    );
  } catch (err) {
    const msg = err instanceof Error ? err.message : "Upstream request failed";
    return NextResponse.json(
      { detail: `Failed to reach Kairo backend: ${msg}` },
      { status: 502, headers: { "Cache-Control": "no-store" } }
    );
  }
}
