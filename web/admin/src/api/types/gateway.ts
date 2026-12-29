// Request and response shapes for the AI gateway endpoints (layer: conduit).
// Modelled on the utinix-admin mockup; owned by hand. Names and numbers are illustrative.
import type { BreakdownItem, Series, Stat } from "./common";

export interface GatewayOverview {
  stats: Stat[];
  hours: Series;
  health: { model: string; pool: string; p95: string; ok: boolean }[];
  departments: BreakdownItem[];
  attention: { title: string; note: string }[];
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
  rules: RoutingRules;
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
  status: "Active" | "Revoked";
  profile: string;
  expires: string;
}

export interface KeysView {
  items: KeyRow[];
  routes: string[];
  departments: string[];
  profiles: string[];
  expiries: string[];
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
  monthly: number;
  usedPct: number;
  alertAt: number;
  hardLimit: boolean;
  extra: string | null;
}

export interface BudgetsView {
  stats: Stat[];
  items: BudgetRow[];
  owners: { id: string; name: string }[];
  departments: string[];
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
  status: number;
  cost: number;
}

export interface RequestDetail {
  request: RequestRow;
  statusNote: string;
  prompt: string;
}

export interface GatewayPolicies {
  perUserRate: number;
  maxTokens: number;
  storePrompts: string;
  retention: string;
  blockUnknownApps: boolean;
  ipAllowlist: string;
  maxRequestSize: string;
  defaultProfile: string;
}
