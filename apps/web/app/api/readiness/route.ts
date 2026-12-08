const responseHeaders = { "Cache-Control": "no-store" };

// Render's private-service hostport has no scheme ("gisl-api:10000"), while
// local development uses a full URL. Accept both.
function apiBaseUrl(): string | undefined {
  const value = process.env.GISL_API_URL?.trim();
  if (!value) return undefined;
  return /^https?:\/\//.test(value) ? value : `http://${value}`;
}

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
