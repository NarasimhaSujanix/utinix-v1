// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Request and response shapes for the Monitoring & audit endpoints (layer: pulse).
import type { Stat, Series, BreakdownItem, ListItem, TraceSpan } from "./common";

/** Everything Monitoring & audit › Usage & adoption shows apart from its tables. */
export interface UsageSummary {
  stats: Stat[];
  questionsPerDaySeries: Series;
  department: BreakdownItem[];
  adoptionOffice: BreakdownItem[];
}

/** A row of the "Usage & adoption" table on Monitoring & audit › Usage & adoption. */
export interface UsageRow {
  id: string;
  assistant: string;
  questions: string;
  users: string;
  helpful: string;
  trend: string;
}

/** Everything Monitoring & audit › Value report shows apart from its tables. */
export interface ValueSummary {
  hoursSavedDepartmentSeries: Series;
}

/** Everything Monitoring & audit › Cost by department shows apart from its tables. */
export interface CostSummary {
  stats: Stat[];
}

/** A row of the "Cost by department" table on Monitoring & audit › Cost by department. */
export interface CostRow {
  id: string;
  department: string;
  answers: string;
  tokens: string;
  cost: string;
  perAnswer: string;
  budgetUsed: string;
  budgetUsedPct: number;
}

/** A row of the "Audit log" table on Monitoring & audit › Audit log. */
export interface AuditRow {
  id: string;
  time: string;
  actor: string;
  event: string;
  target: string;
  ip: string;
}

/** Everything Monitoring & audit › Staff feedback shows apart from its tables. */
export interface FeedbackSummary {
  stats: Stat[];
}

/** A row of the "Staff feedback" table on Monitoring & audit › Staff feedback. */
export interface FeedbackRow {
  id: string;
  assistant: string;
  comment: string;
  reason: string;
  from: string;
  fromPerson: string;
  when: string;
}

/** Everything Monitoring & audit › Traces shows apart from its tables. */
export interface TracesSummary {
  req8f21c0BillExplainer: string;
  traceSpans: TraceSpan[];
}

/** Everything Monitoring & audit › Alerts shows apart from its tables. */
export interface AlertsSummary {
  items: ListItem[];
  items2: ListItem[];
  items3: ListItem[];
  items4: ListItem[];
  items5: ListItem[];
}

/** A row of the "Rules" table on Monitoring & audit › Alerts. */
export interface RulesRow {
  id: string;
  rule: string;
  threshold: string;
  notify: string;
}

/** Everything Monitoring & audit › Compliance evidence shows apart from its tables. */
export interface ComplianceSummary {
  items: ListItem[];
  items2: ListItem[];
  items3: ListItem[];
  items4: ListItem[];
}
