// HTTP client for the admin API (/admin/v1).
// Conventions from contracts/openapi/admin.yaml: identity from the session cookie only (I-2, I-3),
// Idempotency-Key on every mutating call, errors as application/problem+json with a stable `code`.
// While VITE_API_MOCKS is on, Mock Service Worker answers these calls from src/mocks.

export type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

/** RFC 9457 problem details, as the backend returns them. */
export interface Problem {
  type: string;
  title: string;
  status: number;
  code: string;
  detail?: string;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, problem: Partial<Problem>) {
    super(problem.detail ?? problem.title ?? `Request failed (${String(status)})`);
    this.status = status;
    this.code = problem.code ?? "unknown";
  }
}

/** How requests reach the server. The mock server swaps this only when a service worker is unavailable. */
let transport: (request: Request) => Promise<Response> = (request) => fetch(request);

export function setTransport(next: (request: Request) => Promise<Response>) {
  transport = next;
}

export type QueryParams = Record<string, string | number | boolean | undefined>;

/** Fill `{name}` placeholders in a path; values are URL-encoded. */
export function buildPath(path: string, params: Record<string, string> = {}): string {
  return path.replace(/\{(\w+)\}/g, (_, name: string) => {
    const v = params[name];
    if (v === undefined) throw new Error(`Missing path parameter "${name}" for ${path}`);
    return encodeURIComponent(v);
  });
}

/**
 * `idempotencyKey` lets a form retry one submission without creating a second job. A `FormData`
 * body is sent as multipart/form-data (the browser writes the boundary); anything else as JSON.
 */
export async function apiFetch<T>(method: Method, path: string, options: { query?: QueryParams; body?: unknown; idempotencyKey?: string } = {}): Promise<T> {
  const url = new URL(path, window.location.origin);
  for (const [k, v] of Object.entries(options.query ?? {})) if (v !== undefined && v !== "") url.searchParams.set(k, String(v));

  const form = options.body instanceof FormData ? options.body : undefined;
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.body !== undefined && !form) headers["Content-Type"] = "application/json";
  if (method !== "GET") {
    headers["Idempotency-Key"] = options.idempotencyKey ?? crypto.randomUUID();
    // Double-submit CSRF: echo the readable __Host-utinix_csrf cookie (never stored elsewhere, I-3).
    const csrf = document.cookie.split(";").map((c) => c.trim()).find((c) => c.startsWith("__Host-utinix_csrf="));
    if (csrf) headers["X-CSRF-Token"] = decodeURIComponent(csrf.slice(csrf.indexOf("=") + 1));
  }

  const res = await transport(
    new Request(url, {
      method,
      headers,
      credentials: "same-origin",
      ...(form ? { body: form } : options.body !== undefined ? { body: JSON.stringify(options.body) } : {}),
    }),
  );
  if (!res.ok) {
    const problem = (await res.json().catch(() => ({}))) as Partial<Problem>;
    throw new ApiError(res.status, problem);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}
