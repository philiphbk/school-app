// Browser-side API client. Requests go to the app's own /api/v1 route.

export class ApiError extends Error {
  status: number;
  data: Record<string, unknown>;

  constructor(status: number, data: Record<string, unknown>) {
    super(typeof data.message === "string" ? data.message : "Something went wrong. Try again.");
    this.status = status;
    this.data = data;
  }

  get offline(): boolean {
    return this.status === 0 || this.status === 503;
  }
}

function csrfToken(): string | undefined {
  return document.cookie
    .split("; ")
    .find((c) => c.startsWith("gisl_csrf="))
    ?.slice("gisl_csrf=".length);
}

type Options = { method?: string; body?: unknown };

export async function api<T = unknown>(path: string, options: Options = {}): Promise<T> {
  const method = options.method ?? (options.body === undefined ? "GET" : "POST");
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  const csrf = csrfToken();
  if (csrf && method !== "GET") headers["X-CSRF-Token"] = decodeURIComponent(csrf);

  let response: Response;
  try {
    response = await fetch(`/api/v1${path}`, {
      method,
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      cache: "no-store",
      credentials: "same-origin",
    });
  } catch {
    throw new ApiError(0, {
      message: "Changes haven't been saved. Keep this page open and try again.",
    });
  }

  if (response.status === 401 && !path.startsWith("/auth/login") && !path.startsWith("/invitations")) {
    const next = encodeURIComponent(window.location.pathname + window.location.search);
    window.location.assign(`/sign-in?next=${next}`);
  }

  const type = response.headers.get("content-type") ?? "";
  const data = type.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) {
    throw new ApiError(response.status, typeof data === "object" && data ? data : { message: String(data) });
  }
  return data as T;
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "Something went wrong. Try again.";
}
