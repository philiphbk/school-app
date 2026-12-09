import { apiBaseUrl } from "@/lib/api-base";

const responseHeaders = { "Cache-Control": "no-store" };

export async function GET(): Promise<Response> {
  const apiUrl = apiBaseUrl();

  if (apiUrl) {
    try {
      const response = await fetch(new URL("/health/ready", apiUrl), {
        cache: "no-store",
        signal: AbortSignal.timeout(3_000),
      });

      if (response.ok && (await response.json()).status === "ok") {
        return Response.json({ status: "ok" }, { headers: responseHeaders });
      }
    } catch {
      // Keep internal address and connectivity details out of the public response.
    }
  }

  return Response.json(
    { status: "unavailable" },
    { status: 503, headers: responseHeaders },
  );
}
