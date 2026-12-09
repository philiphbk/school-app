import "server-only";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { apiBaseUrl } from "@/lib/api-base";
import type { Me } from "@/lib/types";

// Server components call FastAPI directly over the private network,
// forwarding the signed-in user's cookies.
export async function serverApi<T>(path: string): Promise<{ status: number; data: T | null }> {
  // Read cookies first: it marks every caller as per-request, so Next never
  // prerenders a signed-in page at build time (when no API is reachable).
  const cookieHeader = (await cookies()).toString();
  const base = apiBaseUrl();
  if (!base) return { status: 503, data: null };
  try {
    const response = await fetch(new URL(`/v1${path}`, base), {
      headers: { cookie: cookieHeader, accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(10_000),
    });
    const data = response.ok ? ((await response.json()) as T) : null;
    return { status: response.status, data };
  } catch {
    return { status: 503, data: null };
  }
}

export const STAFF_ROLES = ["admin", "coordinator", "approver", "teacher", "bursar"] as const;

export function isStaff(me: Me): boolean {
  return me.roles.some((r) => (STAFF_ROLES as readonly string[]).includes(r));
}

export function homeFor(me: Me): string {
  if (me.roles.includes("approver") || me.roles.includes("admin") || me.roles.includes("coordinator")) {
    return "/staff/results";
  }
  if (me.roles.includes("teacher")) return "/staff/marksheets";
  if (me.roles.includes("bursar")) return "/staff/fees";
  return "/family";
}

/** The signed-in user, or a redirect to sign-in. */
export async function requireMe(next: string): Promise<Me> {
  const { status, data } = await serverApi<Me>("/auth/me");
  if (status === 401 || (status === 200 && !data)) redirect(`/sign-in?next=${encodeURIComponent(next)}`);
  if (!data) throw new Error("The school service is temporarily unavailable.");
  return data;
}
