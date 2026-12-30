// The AI gateway pages on the real Conduit routes (contracts/openapi/admin.yaml). The pages keep
// the shapes in ../types/gateway; these adapters read the backend's routes and fill those shapes, so
// one page serves both the mock server and the API. Counts, tokens, latency and cost only: the
// gateway log stores no prompt text (I-1) and names no user (I-2). Types mirror the YAML by hand
// until `make contracts` generates the client (web/AGENTS.md); keep them in step with it.
import { apiFetch, buildPath, type QueryParams } from "../client";
import type { BreakdownItem, ListResponse, Stat } from "../types/common";
import type { BudgetsView, GatewayOverview, GatewayPolicies, KeyDetail, KeyRow, KeysView, RequestDetail, RequestRow, RoutesView } from "../types/gateway";

interface Totals { requests: number; prompt_tokens: number; completion_tokens: number; cost_inr: number | null }
interface AliasStats extends Totals { alias: string; p95_latency_ms: number | null; p95_first_token_ms: number | null }
interface Overview { requests: number; refused: number; failed: number; outside_requests: number; cost_inr: number | null; by_alias: AliasStats[] }
interface Usage { priced: boolean; rows: (Totals & { key: string | null })[] }
interface Alias { alias: string; purpose: string; server: string; model: string; outside: boolean }
interface Routing { claude_enabled: boolean; aliases: Alias[] }
interface Policies {
  limits: { user_questions_per_minute: number; department_tokens_per_minute: number };
  max_context_tokens: number;
  max_input_chars: number;
  request_log_retention_days: number;
  stores_prompt_text: boolean;
  outside_models: string[];
}
interface Budgets { enabled: boolean; priced: boolean; rows: (Totals & { department: string | null; limit_inr: number | null; used_pct: number | null })[]; total: Totals }
interface Keys { key_file: boolean; rows: { department: string; internal_key: boolean; external_key: boolean; requests_30d: number; last_request_at: string | null }[] }
interface Item extends Omit<Totals, "requests"> {
  request_id: string; started_at: string; alias: string; model: string | null; outside: boolean; department: string | null; latency_ms: number; outcome: string;
}

const get = <T>(path: string, query?: QueryParams) => apiFetch<T>("GET", `/admin/v1/gateway/${path}`, query ? { query } : {});

// ---- display helpers, Indian number grouping as the rest of the console ----
const nf = new Intl.NumberFormat("en-IN");
const count = (n: number) => nf.format(n);
const tokens = (n: number) => (n >= 1_000_000 ? `${(n / 1_000_000).toFixed(1)} M` : n >= 1_000 ? `${(n / 1_000).toFixed(1)} K` : String(n));
const ms = (n: number | null) => (n === null ? "—" : n >= 1000 ? `${(n / 1000).toFixed(1)} s` : `${String(n)} ms`);
const inr = (n: number | null) => (n === null ? "Not priced" : `₹ ${n.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`);
const pct = (part: number, whole: number) => (whole > 0 ? Math.round((part / whole) * 100) : 0);
const ist = (iso: string, opts: Intl.DateTimeFormatOptions) => new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", ...opts });
const ago = (hours: number) => new Date(Date.now() - hours * 3_600_000).toISOString();
/** The India-time hour of an instant, as the usage route keys it: `YYYY-MM-DDTHH`. */
const hourKey = (t: number) => new Date(t + 330 * 60_000).toISOString().slice(0, 13);
const SLOW_MS = 3000;

// ---- Overview ----
async function overview(): Promise<GatewayOverview> {
  const [o, hours, depts, routing] = await Promise.all([
    get<Overview>("overview", { hours: 24 }),
    get<Usage>("usage", { group_by: "hour", since: ago(24) }),
    get<Usage>("usage", { group_by: "department", since: ago(24) }),
    get<Routing>("routing"),
  ]);
  const inTok = o.by_alias.reduce((n, a) => n + a.prompt_tokens, 0);
  const outTok = o.by_alias.reduce((n, a) => n + a.completion_tokens, 0);
  const p95 = o.by_alias.reduce<number | null>((m, a) => (a.p95_latency_ms !== null && (m === null || a.p95_latency_ms > m) ? a.p95_latency_ms : m), null);
  const stats: Stat[] = [
    { label: "Requests, last 24 h", value: count(o.requests), tone: "pri", note: `${count(o.outside_requests)} sent outside`, icon: "chat" },
    { label: "Tokens, last 24 h", value: tokens(inTok + outTok), tone: "sec", note: `${String(pct(inTok, inTok + outTok))}% input, ${String(pct(outTok, inTok + outTok))}% output`, icon: "bar" },
    { label: "Slowest model p95", value: ms(p95), tone: p95 !== null && p95 > SLOW_MS ? "warn" : "ok", note: "Target 3.0 s", icon: "clock" },
    { label: "Failed / refused", value: `${count(o.failed)} / ${count(o.refused)}`, tone: o.failed > 0 ? "err" : "ok", note: `Cost ${inr(o.cost_inr)}`, icon: "alert" },
  ];
  // Every hour of the last 24, empty ones included, so the bars line up with the clock.
  const perHour = new Map(hours.rows.map((r) => [r.key ?? "", r.requests]));
  const last24 = Array.from({ length: 24 }, (_, i) => hourKey(Date.now() - (23 - i) * 3_600_000));
  const server = new Map(routing.aliases.map((a) => [a.alias, a.server]));
  const deptTokens = depts.rows.reduce((n, r) => n + r.prompt_tokens + r.completion_tokens, 0);
  const departments: BreakdownItem[] = depts.rows.map((r) => {
    const share = pct(r.prompt_tokens + r.completion_tokens, deptTokens);
    return { label: r.key ?? "No department", value: `${String(share)}%`, pct: share };
  });
  const attention: GatewayOverview["attention"] = [];
  if (o.failed > 0) attention.push({ title: `${count(o.failed)} model calls failed`, note: "Timeouts, overload or a model server down. See the request log." });
  if (o.refused > 0) attention.push({ title: `${count(o.refused)} requests refused`, note: "Stopped by a limit or a policy before a model ran." });
  if (o.outside_requests > 0) attention.push({ title: `${count(o.outside_requests)} requests sent outside`, note: "Answered by an outside provider (ADR 0030)." });
  for (const a of o.by_alias) if (a.p95_latency_ms !== null && a.p95_latency_ms > SLOW_MS) attention.push({ title: `${a.alias} p95 above 3 s`, note: `p95 ${ms(a.p95_latency_ms)} over ${count(a.requests)} calls.` });
  if (attention.length === 0) attention.push({ title: "Nothing needs attention", note: "No failures, refusals or slow models in the last 24 hours." });
  return {
    stats,
    hours: { labels: last24.map((h, i) => (i % 3 ? "" : `${h.slice(11, 13)}:00`)), values: last24.map((h) => perHour.get(h) ?? 0), unit: "requests" },
    health: o.by_alias.map((a) => ({ model: a.alias, pool: server.get(a.alias) ?? "", p95: ms(a.p95_latency_ms), ok: a.p95_latency_ms === null || a.p95_latency_ms <= SLOW_MS })),
    departments,
    attention,
    outsideProviders: routing.claude_enabled ? ["Claude"] : [],
  };
}

// ---- Models & routing ----
async function routes(): Promise<RoutesView> {
  const [r, o] = await Promise.all([get<Routing>("routing"), get<Overview>("overview", { hours: 24 })]);
  const calls = new Map(o.by_alias.map((a) => [a.alias, a.requests]));
  return {
    items: r.aliases.map((a) => ({
      id: a.alias,
      name: a.alias,
      primary: a.model,
      fallback: "—",
      usedFor: a.outside ? `${a.purpose} · outside provider` : a.purpose,
      traffic: pct(calls.get(a.alias) ?? 0, o.requests),
      canary: 0,
    })),
    models: r.aliases.map((a) => a.model),
  };
}

// ---- Policies ----
async function policies(): Promise<GatewayPolicies> {
  const p = await get<Policies>("policies");
  return {
    perUserRate: p.limits.user_questions_per_minute,
    maxTokens: p.max_context_tokens,
    storePrompts: p.stores_prompt_text ? "Masked" : "Metadata only",
    retention: `${String(p.request_log_retention_days)} days`,
    maxRequestSize: `${count(p.max_input_chars)} characters`,
    outsideModels: p.outside_models,
  };
}

// ---- Request log: the gateway records an outcome, not an HTTP code, so the page shows the outcome ----
type Kind = "OK" | "Refused" | "Failed" | "Cancelled";
const TONE: Record<Kind, NonNullable<RequestRow["statusTone"]>> = { OK: "ok", Refused: "warn", Failed: "err", Cancelled: "mut" };
const STATUS: Record<string, [Kind, string]> = {
  ok: ["OK", "Answered"],
  invalid_request: ["Refused", "Refused: the request was not valid"],
  unauthenticated: ["Refused", "Refused: not signed in"],
  forbidden: ["Refused", "Refused: not allowed"],
  request_too_large: ["Refused", "Refused: the request was too large"],
  rate_limited: ["Refused", "Refused: a rate limit or budget was reached"],
  policy_unavailable: ["Refused", "Refused: the policy service was unavailable"],
  cancelled: ["Cancelled", "Cancelled by the caller"],
  error: ["Failed", "Failed: gateway error"],
  bad_output: ["Failed", "Failed: the model returned an unusable answer"],
  overloaded: ["Failed", "Failed: the model server was overloaded"],
  circuit_open: ["Failed", "Failed: the model server was paused after errors"],
  unavailable: ["Failed", "Failed: the model server was unavailable"],
  timeout: ["Failed", "Failed: the model did not answer in time"],
};
const kind = (outcome: string): Kind => STATUS[outcome]?.[0] ?? "Failed";
const row = (i: Item): RequestRow => ({
  id: i.request_id,
  time: ist(i.started_at, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }),
  app: i.outside ? "Utinix API · outside" : "Utinix API",
  department: i.department ?? "—",
  route: `${i.alias} → ${i.model ?? "—"}`,
  tokensIn: i.prompt_tokens,
  tokensOut: i.completion_tokens,
  latency: Math.round(i.latency_ms / 100) / 10,
  status: kind(i.outcome),
  statusTone: TONE[kind(i.outcome)],
  cost: i.cost_inr,
});

/** The newest 200 calls of the last 24 hours (the API's default window); the search box filters
 *  them here, as the API has no free-text filter. */
async function requests({ query }: Args): Promise<ListResponse<RequestRow>> {
  const page = await get<{ items: Item[] }>("requests", { limit: 200 });
  const q = String(query.q ?? "").trim().toLowerCase();
  const items = page.items.filter((i) => !q || [i.request_id, i.alias, i.model ?? "", i.department ?? ""].some((v) => v.toLowerCase().includes(q))).map(row);
  return { items, total: items.length };
}

async function request({ params }: Args): Promise<RequestDetail> {
  const i = await apiFetch<Item>("GET", buildPath("/admin/v1/gateway/requests/{request_id}", { request_id: params.requestId ?? "" }));
  return {
    request: row(i),
    statusNote: STATUS[i.outcome]?.[1] ?? i.outcome,
    prompt: null,
  };
}

// ---- Budgets ----
async function budgets(): Promise<BudgetsView> {
  const b = await get<Budgets>("budgets");
  return {
    stats: [
      { label: "Requests this month", value: count(b.total.requests), tone: "pri", icon: "chat" },
      { label: "Tokens this month", value: tokens(b.total.prompt_tokens + b.total.completion_tokens), tone: "sec", icon: "bar" },
      { label: "Spent this month", value: inr(b.total.cost_inr), tone: "ok", note: b.priced ? "At catalogue prices" : "Our own models carry no price yet" },
      { label: "Monthly budgets", value: b.enabled ? "Enforced" : "Not set yet", tone: "mut" },
    ],
    items: b.rows.map((r) => ({
      id: r.department ?? "(no department)",
      department: r.department ?? "No department",
      owner: "",
      monthly: r.limit_inr,
      // No bar without a budget: the page shows "No budget set" while limit_inr is null.
      usedPct: r.limit_inr === null ? 0 : Math.round(r.used_pct ?? 0),
      alertAt: null,
      hardLimit: b.enabled && r.limit_inr !== null,
      extra: `Spent ${inr(r.cost_inr)} · ${count(r.requests)} requests`,
    })),
    owners: [],
    departments: [],
    note: "Spend is worked out from token counts at catalogue prices, India time, from the 1st of the month.",
  };
}

// ---- Apps & keys: one LiteLLM key per department, made by the department sync job ----
async function keyRows(): Promise<{ rows: KeyRow[]; keyFile: boolean }> {
  const [k, p] = await Promise.all([get<Keys>("keys"), get<Policies>("policies")]);
  const rate = `${count(p.limits.department_tokens_per_minute)} tokens/min`;
  const rows = k.rows.map((r): KeyRow => ({
    id: r.department,
    app: `${r.department} department`,
    key: "Hidden",
    routes: [r.internal_key ? "Our models" : "", r.external_key ? "Outside models" : ""].filter(Boolean).join(", ") || "None",
    rateLimit: rate,
    chargedTo: r.department,
    lastUsed: r.last_request_at === null ? "Not in 30 days" : ist(r.last_request_at, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }),
    status: r.internal_key || r.external_key ? "Active" : "Not issued",
    profile: "—",
    expires: "—",
  }));
  return { rows, keyFile: k.key_file };
}

async function keys(): Promise<KeysView> {
  const { rows, keyFile } = await keyRows();
  return {
    items: rows,
    routes: [],
    departments: rows.map((r) => r.chargedTo),
    profiles: [],
    expiries: [],
    ...(keyFile ? {} : { note: "No department keys yet: every call uses the gateway's default key, so spend is not split by department at the proxy." }),
  };
}

async function key({ params }: Args): Promise<KeyDetail> {
  const [{ rows }, day] = await Promise.all([keyRows(), get<Usage>("usage", { group_by: "department", since: ago(24) })]);
  const k = rows.find((r) => r.id === params.keyId);
  if (!k) throw new Error("No key for this department.");
  // The log keeps a department as the directory spells it; the key file lower-cases it.
  const same = (a: string | null) => (a ?? "").toLowerCase() === k.id.toLowerCase();
  return { key: k, createdBy: k.status === "Not issued" ? "—" : "Department sync job", requests24h: day.rows.filter((r) => same(r.key)).reduce((n, r) => n + r.requests, 0) };
}

interface Args { params: Record<string, string>; query: QueryParams }

/** Endpoint id → adapter. Only reads: changes are not served yet (config/capabilities `canWrite`). */
export const liveReads: Record<string, ((args: Args) => Promise<unknown>) | undefined> = {
  "gateway.getGatewayOverview": overview,
  "gateway.listRoutes": routes,
  "gateway.getGatewayPolicies": policies,
  "gateway.listGatewayRequests": requests,
  "gateway.getGatewayRequest": request,
  "gateway.listBudgets": budgets,
  "gateway.listKeys": keys,
  "gateway.getKey": key,
};
