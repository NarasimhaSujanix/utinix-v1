// Request and response shapes for the AI gateway endpoints (layer: conduit).
// Modelled on the utinix-admin mockup; owned by hand. Names and numbers are illustrative.
import type { BreakdownItem, Series, Stat } from "./common";

export interface GatewayOverview {
  stats: Stat[];
  hours: Series;
  health: { model: string; pool: string; p95: string; ok: boolean }[];
  departments: BreakdownItem[];
  attention: { title: string; note: string }[];
  /** Outside AI providers switched on (ADR 0030); absent in the mock, which has none. */
  outsideProviders?: string[];
}

export interface RouteRow {
  id: string;
  name: string;
  primary: string;
  fallback: string;
  usedFor: string;
  traffic: number;
  canary: number;
}

export interface RoutingRules {
  fallbackOnQueue: boolean;
  retryOnError: boolean;
  longContext: boolean;
  cacheIdentical: boolean;
}

export interface RoutesView {
  items: RouteRow[];
  /** Absent where the backend does not serve the routing rules: the panel is hidden. */
  rules?: RoutingRules;
  models: string[];
}

export interface RouteUpdate {
  primary: string;
  fallback: string;
  canary: number;
}

export interface RouteCreate {
  name: string;
  primary: string;
  fallback: string;
  usedFor?: string;
}

export interface KeyRow {
  id: string;
  app: string;
  key: string;
  routes: string;
  rateLimit: string;
  chargedTo: string;
  lastUsed: string;
  status: "Active" | "Revoked" | "Not issued";
  profile: string;
  expires: string;
}

export interface KeysView {
  items: KeyRow[];
  routes: string[];
  departments: string[];
  profiles: string[];
  expiries: string[];
  /** Shown above the table when set. */
  note?: string;
}

export interface KeyDetail {
  key: KeyRow;
  createdBy: string;
  requests24h: number;
}

export interface KeyCreate {
  app: string;
  routes: string[];
  ratePerMinute: number;
  chargeTo: string;
}

/** The full key, returned once at creation or rotation and never stored in the clear (I-10). */
export interface KeySecret {
  key: KeyRow;
  secret: string;
  note: string;
}

export interface KeyUpdate {
  profile?: string;
  expires?: string;
}

export type ApiMode = "model" | "assistant";

export interface ApiTry {
  mode: ApiMode;
  keyId: string;
}

export interface ApiTryResult {
  status: string;
  took: string;
  body: string;
}

export interface BudgetRow {
  id: string;
  department: string;
  owner: string;
  /** Null while no monthly budget is set. */
  monthly: number | null;
  usedPct: number;
  alertAt: number | null;
  hardLimit: boolean;
  extra: string | null;
}

export interface BudgetsView {
  stats: Stat[];
  items: BudgetRow[];
  owners: { id: string; name: string }[];
  departments: string[];
  /** How cost is worked out, under the table; the page has a default. */
  note?: string;
}

export interface BudgetUpdate {
  hardLimit?: boolean;
  monthly?: number;
  alertAt?: number;
}

export interface BudgetCreate {
  department: string;
  ownerId: string;
  monthly: number;
  alertAt: number;
}

export interface BudgetIncrease {
  amount: number;
  until: string;
  reason: string;
}

export interface RequestRow {
  id: string;
  time: string;
  app: string;
  department: string;
  route: string;
  tokensIn: number;
  tokensOut: number;
  latency: number;
  /** An HTTP code in the mock; the gateway's own outcome label on the real log. */
  status: number | string;
  /** Chip colour; without it, 200 is ok and anything else an error. */
  statusTone?: "ok" | "warn" | "err" | "mut";
  /** Rupees; null when no price is set or the stream was cut (the API never guesses). */
  cost: number | null;
}

export interface RequestDetail {
  request: RequestRow;
  statusNote: string;
  /** Null where prompts are not stored (the real log keeps no text, I-1). */
  prompt: string | null;
}

export interface GatewayPolicies {
  perUserRate: number;
  maxTokens: number;
  storePrompts: string;
  retention: string;
  /** The next three are absent where the backend has no such setting: their rows are hidden. */
  blockUnknownApps?: boolean;
  ipAllowlist?: string;
  maxRequestSize: string;
  defaultProfile?: string;
  /** Outside models allowed (ADR 0030); absent in the mock, where sovereign mode is locked on. */
  outsideModels?: string[];
}
