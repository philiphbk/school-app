import type { NextRequest } from "next/server";

import { apiBaseUrl } from "@/lib/api-base";

// Browser requests reach the private FastAPI service only through this
// same-origin route. School rules stay in FastAPI; this layer forwards the
// request, refuses cross-site state changes and keeps responses uncached.

// x-paystack-signature lets the signed Paystack webhook reach the API through this route.
const FORWARD_REQUEST_HEADERS = ["content-type", "cookie", "x-csrf-token", "accept", "x-paystack-signature"];
const FORWARD_RESPONSE_HEADERS = ["content-type", "content-disposition"];
const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

function sameOrigin(request: NextRequest): boolean {
  const origin = request.headers.get("origin");
  if (!origin) return request.headers.get("sec-fetch-site") !== "cross-site";
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
  try {
    return new URL(origin).host === host;
  } catch {
    return false;
  }
}

function unavailable(): Response {
  return Response.json(
    { message: "The school service is temporarily unavailable. Try again in a moment." },
    { status: 503, headers: { "Cache-Control": "no-store" } },
  );
}

async function forward(request: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const base = apiBaseUrl();
  if (!base) return unavailable();
  if (!SAFE_METHODS.has(request.method) && !sameOrigin(request)) {
    return Response.json(
      { message: "The request could not be verified." },
      { status: 403, headers: { "Cache-Control": "no-store" } },
    );
  }

  const { path } = await ctx.params;
  const target = new URL(`/v1/${path.map(encodeURIComponent).join("/")}`, base);
  target.search = request.nextUrl.search;

  const headers = new Headers();
  for (const name of FORWARD_REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }

  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method: request.method,
      headers,
      body: SAFE_METHODS.has(request.method) ? undefined : await request.arrayBuffer(),
      cache: "no-store",
      redirect: "manual",
      signal: AbortSignal.timeout(30_000),
    });
  } catch {
    return unavailable();
  }

  const responseHeaders = new Headers({ "Cache-Control": "no-store" });
  for (const name of FORWARD_RESPONSE_HEADERS) {
    const value = upstream.headers.get(name);
    if (value) responseHeaders.set(name, value);
  }
  for (const cookie of upstream.headers.getSetCookie()) {
    responseHeaders.append("set-cookie", cookie);
  }
  return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
}

export const GET = forward;
export const POST = forward;
export const PUT = forward;
export const DELETE = forward;
