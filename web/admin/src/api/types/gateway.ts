// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Request and response shapes for the AI gateway endpoints (layer: conduit).
import type { Stat, Series, BreakdownItem, ListItem } from "./common";

/** Everything AI gateway › Overview shows apart from its tables. */
export interface OverviewSummary {
  requestsHourSeries: Series;
  modelHealthItems: ListItem[];
  usageDepartment: BreakdownItem[];
}

/** Editable settings on AI gateway › Models & routing. */
export interface RoutingSettings {
  fallBackSwiftWhen: boolean;
  retryServerError: boolean;
  routeLongDocumentsLong: boolean;
  cacheIdenticalQuestions10: boolean;
}

/** Everything AI gateway › Models & routing shows apart from its tables. */
export interface RoutingSummary {
  settings: RoutingSettings;
}

/** A row of the "Models & routing" table on AI gateway › Models & routing. */
export interface RoutingRow {
  id: string;
  route: string;
  primaryModel: string;
  fallback: string;
  used: string;
  traffic: string;
}

/** Everything AI gateway › Budgets shows apart from its tables. */
export interface BudgetsSummary {
  stats: Stat[];
}

/** A row of the "Budgets" table on AI gateway › Budgets. */
export interface BudgetsRow {
  id: string;
  department: string;
  owner: string;
  monthlyBudget: string;
  used: string;
  usedPct: number;
  alert: string;
  hardLimit: boolean;
}

/** A row of the "Apps & keys" table on AI gateway › Apps & keys. */
export interface KeysRow {
  id: string;
  app: string;
  key: string;
  routes: string;
  rateLimit: string;
  charged: string;
  lastUsed: string;
  status: string;
}

/** A row of the "Request log" table on AI gateway › Request log. */
export interface RequestsRow {
  id: string;
  time: string;
  request: string;
  app: string;
  dept: string;
  routeModel: string;
  tokens: string;
  latency: string;
  status: string;
  cost: string;
}

/** Editable settings on AI gateway › Gateway policies. */
export interface PoliciesSettings {
  perUserRateLimit: string;
  maximumTokensPerRequest: string;
  storePromptsRequestLog: string;
  keepRequestLog: string;
  blockRequestsUnknownApps: boolean;
  ipAllowlist: string;
  maximumRequestSize: string;
  defaultGuardrailProfileApi: string;
}

/** Everything AI gateway › Gateway policies shows apart from its tables. */
export interface PoliciesSummary {
  items: ListItem[];
  settings: PoliciesSettings;
}
