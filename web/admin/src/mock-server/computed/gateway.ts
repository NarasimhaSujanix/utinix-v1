// AI gateway (prototype p1 and p11): routes, app keys, the how-to-call example, budgets, the
// request log and gateway policies, answered from the shared demo model.
import type { ActionResult, ListResponse } from "../../api/types/common";
import type {
  ApiTry,
  ApiTryResult,
  BudgetCreate,
  BudgetIncrease,
  BudgetRow,
  BudgetsView,
  BudgetUpdate,
  GatewayOverview,
  GatewayPolicies,
  KeyCreate,
  KeyDetail,
  KeyRow,
  KeySecret,
  KeysView,
  KeyUpdate,
  RequestDetail,
  RequestRow,
  RouteCreate,
  RouteRow,
  RoutesView,
  RouteUpdate,
  RoutingRules,
} from "../../api/types/gateway";
import { D, db, personName } from "../model/db";
import { Problem, bodyOf, slug, type Computed } from "./types";

/** name, primary, fallback, usedFor, traffic */
type RouteTuple = [string, string, string, string, number];
/** app, key, routes, rate, chargedTo, lastUsed, status */
type KeyTuple = [string, string, string, string, string, string, "Active" | "Revoked"];
/** department, owner, monthly, used %, alert at, hard limit */
type BudgetTuple = [string, string, number, number, number, boolean];
type ModelTuple = [string, string, string, string, string, string, string, string, string, string];

const routes = () => D.routes as RouteTuple[];
const keys = () => D.keys as KeyTuple[];
const budgets = () => D.budgets as BudgetTuple[];
const models = () => D.models as ModelTuple[];
const ok = (message: string): ActionResult => ({ ok: true, message });
const inr = (n: number) => `₹ ${n.toLocaleString("en-IN")}`;
const lakh = (n: number) => `₹ ${(n / 100000).toFixed(1)} L`;

const getGatewayOverview: Computed = (): GatewayOverview => {
  const hours = [2, 1, 1, 1, 2, 4, 9, 18, 31, 36, 38, 35, 29, 33, 36, 34];
  const lat = ["1.9 s", "0.6 s", "1.1 s", "40 ms", "55 ms", "2.6 s"];
  return {
    stats: [
      { label: "Requests today", value: "1,84,320", tone: "pri", note: "+12% vs last Wed", icon: "chat" },
      { label: "Tokens today", value: "212 M", tone: "sec", note: "71% input, 29% output", icon: "bar" },
      { label: "p95 latency", value: "1.8 s", tone: "ok", note: "Target 3.0 s", icon: "clock" },
      { label: "Errors", value: "0.04%", tone: "warn", note: "38 retried, 0 failed", icon: "alert" },
    ],
    hours: { labels: hours.map((_, i) => (i % 3 ? "" : `${String(i)}:00`)), values: hours, unit: "thousand" },
    health: models().slice(0, 6).map((m, i) => ({ model: m[0], pool: m[7], p95: lat[i] ?? "", ok: i !== 5 })),
    departments: (D.deptUse as [string, number][]).map(([label, pct]) => ({ label, value: `${String(pct)}%`, pct: (pct / 31) * 100 })),
    attention: [
      { title: "Bhasha p95 above 2 s", note: "Queue building on Pool C since 14:05. Autoscale requested a third GPU." },
      { title: "Customer Care at 91% of monthly budget", note: "Day 11 of 31. Alert sent to the department head." },
      { title: "14 prompts blocked today", note: "By Shield before routing. See the decision log." },
    ],
  };
};

const canary = new Map<string, number>();
const rules: RoutingRules = { fallbackOnQueue: true, retryOnError: true, longContext: true, cacheIdentical: false };

const routeRow = (r: RouteTuple): RouteRow => ({ id: r[0], name: r[0], primary: r[1], fallback: r[2], usedFor: r[3], traffic: r[4], canary: canary.get(r[0]) ?? (r[4] < 100 ? r[4] : 0) });

const listRoutes: Computed = (): RoutesView => ({ items: routes().map(routeRow), rules, models: models().map((m) => `${m[0]} ${m[3]}`) });

function route(id: string | undefined): RouteTuple {
  const r = routes().find((x) => x[0] === id);
  if (!r) throw new Problem(404, "not_found", "No such route.");
  return r;
}

const updateRoute: Computed = (ctx): ActionResult => {
  const r = route(ctx.params.routeId);
  const b = bodyOf<RouteUpdate>(ctx);
  if (b.primary) r[1] = b.primary.replace(/ v[\d.]+$/, "");
  if (b.fallback) r[2] = b.fallback;
  if (b.canary !== undefined) {
    if (b.canary < 0 || b.canary > 50) throw new Problem(422, "canary", "Canary share must be between 0 and 50%.");
    canary.set(r[0], b.canary);
  }
  return ok("Route updated · Proof re-test queued");
};

const createRoute: Computed = (ctx): ActionResult => {
  const b = bodyOf<RouteCreate>(ctx);
  const name = slug(b.name ?? "");
  if (!name) throw new Problem(422, "missing", "Give the route a name.");
  if (routes().some((x) => x[0] === name)) throw new Problem(409, "exists", "A route with that name already exists.");
  routes().push([name, b.primary ?? "Reason", b.fallback ?? "None", b.usedFor ?? "New route", 100]);
  return ok(`Route ${name} created`);
};

const updateRoutingRules: Computed = (ctx): RoutingRules => Object.assign(rules, bodyOf<RoutingRules>(ctx));

const keyMeta = new Map<string, { profile: string; expires: string; created: string }>();
const keyId = (k: KeyTuple) => slug(k[0]);

function keyRow(k: KeyTuple): KeyRow {
  const m = keyMeta.get(keyId(k));
  return {
    id: keyId(k), app: k[0], key: k[1], routes: k[2], rateLimit: k[3], chargedTo: k[4], lastUsed: k[5], status: k[6],
    profile: m?.profile ?? (k[0].includes("Billing") ? "Strict (consumer-facing)" : "Standard (staff)"),
    expires: m?.expires ?? "Never (rotate every 90 days)",
  };
}

function key(id: string | undefined): KeyTuple {
  const k = keys().find((x) => keyId(x) === id);
  if (!k) throw new Problem(404, "not_found", "No such key.");
  return k;
}

const listKeys: Computed = (): KeysView => ({
  items: keys().map(keyRow),
  routes: routes().map((r) => r[0]),
  departments: budgets().map((b) => b[0]),
  profiles: ["Standard (staff)", "Strict (consumer-facing)", "Developer (code assistant)"],
  expiries: ["Never (rotate every 90 days)", "In 30 days", "In 7 days"],
});

const getKey: Computed = (ctx): KeyDetail => {
  const k = key(ctx.params.keyId);
  return { key: keyRow(k), createdBy: keyMeta.get(keyId(k))?.created ?? "Arjun Kumar · Oct 2", requests24h: k[6] === "Active" ? k[0].length * 3917 : 0 };
};

/** 128 bits from the platform's random source (I-10). Only a hash would be kept by the gateway. */
function secret(live: boolean): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return `utx_${live ? "live" : "test"}_${Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("")}`;
}

const createKey: Computed = (ctx): KeySecret => {
  const b = bodyOf<KeyCreate>(ctx);
  const app = (b.app ?? "").trim();
  if (!app) throw new Problem(422, "missing", "Name the app this key is for.");
  if (keys().some((k) => keyId(k) === slug(app))) throw new Problem(409, "exists", "That app already has a key.");
  if (!b.routes?.length) throw new Problem(422, "routes", "Choose at least one route.");
  const rate = b.ratePerMinute ?? 60;
  if (rate < 1 || rate > 2000) throw new Problem(422, "rate", "Rate limit must be between 1 and 2,000 a minute.");
  const s = secret(true);
  const k: KeyTuple = [app, `utx_live_…${s.slice(-4)}`, b.routes.join(", "), `${String(rate)}/min`, b.chargeTo ?? "IT", "Never", "Active"];
  keys().unshift(k);
  keyMeta.set(keyId(k), { profile: "Standard (staff)", expires: "Never (rotate every 90 days)", created: `${personName(D.me.id)} · Just now` });
  return { key: keyRow(k), secret: s, note: "Copy it now. It won’t be shown again. (Demo value – not a real key.)" };
};

const updateKey: Computed = (ctx): ActionResult => {
  const k = key(ctx.params.keyId);
  const b = bodyOf<KeyUpdate>(ctx);
  const cur = keyRow(k);
  keyMeta.set(keyId(k), { profile: b.profile ?? cur.profile, expires: b.expires ?? cur.expires, created: keyMeta.get(keyId(k))?.created ?? "Arjun Kumar · Oct 2" });
  return ok(b.profile ? "Guardrail profile updated" : "Expiry updated");
};

const rotateKey: Computed = (ctx): KeySecret => {
  const k = key(ctx.params.keyId);
  if (k[6] !== "Active") throw new Problem(409, "revoked", "A revoked key cannot be rotated.");
  const s = secret(!k[1].startsWith("utx_test"));
  k[1] = `${k[1].slice(0, 10)}…${s.slice(-4)}`;
  return { key: keyRow(k), secret: s, note: "Key rotated · the old key keeps working for 24 hours. (Demo value – not a real key.)" };
};

const revokeKey: Computed = (ctx): ActionResult => {
  const k = key(ctx.params.keyId);
  if (k[6] === "Revoked") throw new Problem(409, "revoked", "This key is already revoked.");
  k[6] = "Revoked";
  return ok("Key revoked");
};

const tryApi: Computed = (ctx): ApiTryResult => {
  const b = bodyOf<ApiTry>(ctx);
  const k = key(b.keyId);
  if (k[6] !== "Active") throw new Problem(401, "revoked", "This key is revoked.");
  if (b.mode === "assistant") {
    return {
      status: "200 OK",
      took: "1.6 s",
      body: JSON.stringify({
        answer: "The October bill used an estimated reading (code E07) because the meter was faulty until it was replaced on 18 Nov. The estimate was higher than your usual use. Under clause 5.7 of the Supply Code the bill will be revised on actual readings.",
        sources: [{ title: "Supply Code 2026", clause: "5.7", page: 41 }, { title: "Billing history · CN-⟨token⟩", page: null }],
        language: "en",
        utinix: { app: k[0], assistant: "Bill Explainer v7", on_behalf_of: "priya.sen (Commercial)", guardrails: { input: "pass", grounded: true, output: "pass" }, tools_used: ["billing.read_history"], charged_to: k[4], cost_inr: 0.11 },
      }, null, 2),
    };
  }
  return {
    status: "200 OK",
    took: "840 ms",
    body: JSON.stringify({
      id: "req_8fd21c",
      model: "general → reason-large (on-prem)",
      choices: [{ message: { role: "assistant", content: "Consumer CN-⟨token⟩ reports an October bill of ₹4,210, about three times usual, after a meter change. Asks for the reading to be checked." } }],
      usage: { prompt_tokens: 182, completion_tokens: 31 },
      utinix: { app: k[0], guardrails: { input: "pass", personal_data_masked: 1, output: "pass" }, charged_to: k[4], cost_inr: 0.04 },
    }, null, 2),
  };
};

const extra = new Map<string, string>();

const budgetRow = (b: BudgetTuple): BudgetRow => ({ id: slug(b[0]), department: b[0], owner: personName(b[1]), monthly: b[2], usedPct: b[3], alertAt: b[4], hardLimit: b[5], extra: extra.get(slug(b[0])) ?? null });

function budget(id: string | undefined): BudgetTuple {
  const b = budgets().find((x) => slug(x[0]) === id);
  if (!b) throw new Problem(404, "not_found", "No such budget.");
  return b;
}

const listBudgets: Computed = (): BudgetsView => {
  const all = budgets();
  const total = all.reduce((s, b) => s + b[2], 0);
  const used = all.reduce((s, b) => s + (b[2] * b[3]) / 100, 0);
  return {
    stats: [
      { label: "Total monthly budget", value: lakh(total), tone: "pri", icon: "bar" },
      { label: "Used so far (day 11)", value: lakh(used), tone: "sec", icon: "act" },
      { label: "Above alert threshold", value: String(all.filter((b) => b[3] >= b[4]).length), tone: "warn", icon: "alert" },
      { label: "Average cost per answer", value: "₹ 0.31", tone: "ok", icon: "zap" },
    ],
    items: all.map(budgetRow),
    owners: D.U.slice(0, 12).map((u) => ({ id: u.id, name: u.name })),
    departments: db.DEPTS.filter((d) => !all.some((b) => b[0] === d)),
  };
};

const createBudget: Computed = (ctx): ActionResult => {
  const b = bodyOf<BudgetCreate>(ctx);
  if (!b.department) throw new Problem(422, "missing", "Choose a department.");
  if (budgets().some((x) => x[0] === b.department)) throw new Problem(409, "exists", "That department already has a budget.");
  if (!b.monthly || b.monthly <= 0) throw new Problem(422, "amount", "Enter a monthly amount above zero.");
  budgets().push([b.department, b.ownerId ?? D.me.id, b.monthly, 0, b.alertAt ?? 80, true]);
  return ok(`Budget of ${inr(b.monthly)} a month added for ${b.department}`);
};

const updateBudget: Computed = (ctx): ActionResult => {
  const t = budget(ctx.params.budgetId);
  const b = bodyOf<BudgetUpdate>(ctx);
  if (b.hardLimit !== undefined) t[5] = b.hardLimit;
  if (b.monthly !== undefined) t[2] = b.monthly;
  if (b.alertAt !== undefined) t[4] = b.alertAt;
  return ok(b.hardLimit !== undefined ? `Hard limit ${b.hardLimit ? "on" : "off"} for ${t[0]}` : `Budget updated for ${t[0]}`);
};

const increaseBudget: Computed = (ctx): ActionResult => {
  const t = budget(ctx.params.budgetId);
  const b = bodyOf<BudgetIncrease>(ctx);
  if (!b.amount || b.amount <= 0) throw new Problem(422, "amount", "Enter an amount above zero.");
  if (!b.reason?.trim()) throw new Problem(422, "reason", "Give a reason; it goes to the department head.");
  extra.set(slug(t[0]), `+${inr(b.amount)} until ${(b.until ?? "end of this week").toLowerCase()}`);
  return ok(`Temporary increase approved · ${t[0]} notified`);
};

/** time, request, app, department, route, in, out, latency, status, cost */
type ReqTuple = [string, string, string, string, string, number, number, number, number, number];
const REQUESTS: ReqTuple[] = [
  ["14:32:04", "req_8f21d9", "Converse workspace", "Commercial", "general → Reason", 2840, 412, 1.9, 200, 0.42],
  ["14:32:03", "req_8f21d8", "Teams assistant", "HR", "fast → Swift", 620, 88, 0.5, 200, 0.03],
  ["14:32:01", "req_8f21d5", "Field mobile app", "Operations", "speech → Bhasha", 410, 140, 2.6, 200, 0.07],
  ["14:31:58", "req_8f21d1", "Converse workspace", "Finance", "general → Reason", 5120, 690, 2.4, 200, 0.71],
  ["14:31:55", "req_8f21cc", "Call-centre desktop", "Customer Care", "general → Swift (fallback)", 1880, 210, 0.9, 200, 0.09],
  ["14:31:52", "req_8f21c7", "Billing app (API)", "Commercial", "general → Reason", 3300, 520, 2.1, 429, 0],
  ["14:31:49", "req_8f21c0", "Converse workspace", "Commercial", "general → Reason", 2990, 300, 1.7, 200, 0.4],
  ["14:31:44", "req_8f21b8", "Proof test runner", "IT", "general-canary → Reason v2.4-rc", 2210, 330, 1.8, 200, 0.33],
  ["14:31:40", "req_8f21b1", "Converse workspace", "Legal", "general → Reason", 7400, 980, 3.2, 200, 1.04],
  ["14:31:37", "req_8f21aa", "Teams assistant", "IT", "fast → Swift", 540, 60, 0.4, 200, 0.02],
];

const reqRow = (r: ReqTuple): RequestRow => ({ id: r[1], time: r[0], app: r[2], department: r[3], route: r[4], tokensIn: r[5], tokensOut: r[6], latency: r[7], status: r[8], cost: r[9] });

const listGatewayRequests: Computed = (ctx): ListResponse<RequestRow> => {
  const q = (ctx.query.get("q") ?? "").toLowerCase();
  const items = REQUESTS.filter((r) => !q || r.join(" ").toLowerCase().includes(q)).map(reqRow);
  return { items, total: items.length };
};

const getGatewayRequest: Computed = (ctx): RequestDetail => {
  const r = REQUESTS.find((x) => x[1] === ctx.params.requestId);
  if (!r) throw new Problem(404, "not_found", "No such request.");
  return {
    request: reqRow(r),
    statusNote: r[8] === 429 ? "429 – app rate limit reached" : String(r[8]),
    prompt: "Answer only from the passages below. Cite each fact.\nQuestion: Why is the October bill for consumer CN-⟨token⟩ so high?\nPassage 1 · Supply Code · Cl. 6.11 …",
  };
};

const policies: GatewayPolicies = { perUserRate: 30, maxTokens: 32000, storePrompts: "Masked", retention: "180 days", blockUnknownApps: true, ipAllowlist: "10.20.0.0/16, 10.40.0.0/16", maxRequestSize: "25 MB", defaultProfile: "Standard (staff)" };

const updateGatewayPolicies: Computed = (ctx): GatewayPolicies => {
  const raw = bodyOf<Record<keyof GatewayPolicies, unknown>>(ctx);
  const b: Partial<GatewayPolicies> = { ...(raw as Partial<GatewayPolicies>) };
  if (raw.perUserRate !== undefined) b.perUserRate = Number(raw.perUserRate);
  if (raw.maxTokens !== undefined) b.maxTokens = Number(raw.maxTokens);
  if (b.perUserRate !== undefined && Number.isNaN(b.perUserRate)) throw new Problem(422, "rate", "Enter a number.");
  if (b.perUserRate !== undefined && (b.perUserRate < 1 || b.perUserRate > 600)) throw new Problem(422, "rate", "Per-user rate must be between 1 and 600 a minute.");
  if (b.maxTokens !== undefined && (b.maxTokens < 1000 || b.maxTokens > 128000)) throw new Problem(422, "tokens", "Maximum tokens must be between 1,000 and 128,000.");
  if (b.retention !== undefined && !["180 days", "1 year", "2 years"].includes(b.retention)) throw new Problem(422, "retention", "CERT-In requires at least 180 days.");
  return Object.assign(policies, b);
};

export const gatewayHandlers: Record<string, Computed> = {
  "gateway.getGatewayOverview": getGatewayOverview,
  "gateway.exportGatewayReport": () => ok("Gateway report exported"),
  "gateway.listRoutes": listRoutes,
  "gateway.createRoute": createRoute,
  "gateway.updateRoute": updateRoute,
  "gateway.updateRoutingRules": updateRoutingRules,
  "gateway.listKeys": listKeys,
  "gateway.getKey": getKey,
  "gateway.createKey": createKey,
  "gateway.updateKey": updateKey,
  "gateway.rotateKey": rotateKey,
  "gateway.revokeKey": revokeKey,
  "gateway.tryApi": tryApi,
  "gateway.listBudgets": listBudgets,
  "gateway.createBudget": createBudget,
  "gateway.updateBudget": updateBudget,
  "gateway.increaseBudget": increaseBudget,
  "gateway.listGatewayRequests": listGatewayRequests,
  "gateway.getGatewayRequest": getGatewayRequest,
  "gateway.exportGatewayRequests": () => ok("Request log exported"),
  "gateway.getGatewayPolicies": () => policies,
  "gateway.updateGatewayPolicies": updateGatewayPolicies,
};
