// Request and response shapes for the Monitoring & audit endpoints (layer: pulse).
// Modelled on the utinix-admin mockup; owned by hand. Names and numbers are illustrative.
import type { BreakdownItem, Series, Stat, TraceSpan } from "./common";

export interface UsageView {
  stats: Stat[];
  days: Series;
  departments: BreakdownItem[];
  offices: BreakdownItem[];
  assistants: { id: string; name: string; questions: number; users: number; helpful: number; trend: number }[];
}

export interface ValueReport {
  month: string;
  figures: { label: string; value: string }[];
  highlights: string[];
  method: string;
  hours: Series;
}

export interface CostView {
  stats: Stat[];
  items: { id: string; department: string; answers: number; tokens: string; cost: number; perAnswer: number; usedPct: number; over: boolean }[];
}

export interface TraceView {
  request: string;
  assistant: string;
  when: string;
  took: string;
  askedFrom: string;
  decision: string;
  question: string;
  spans: TraceSpan[];
  answer: string;
}

export interface AuditRow {
  id: string;
  time: string;
  /** Display name of who acted, or "System". */
  actorName: string;
  system: boolean;
  event: string;
  target: string;
  ip: string;
}

export interface AuditDetail {
  row: AuditRow;
  record: string;
}

export interface AlertRow {
  id: string;
  level: "crit" | "warn" | "info";
  title: string;
  note: string;
  time: string;
  status: string;
}

export interface AlertRule {
  id: string;
  rule: string;
  threshold: string;
  notify: string;
}

export interface AlertsView {
  alerts: AlertRow[];
  rules: AlertRule[];
  watch: string[];
  channels: string[];
}

export interface AlertRuleCreate {
  watch: string;
  condition: string;
  notify: string;
}

export interface FeedbackView {
  stats: Stat[];
  items: { id: string; assistant: string; comment: string; reason: string; from: string; when: string; status: string }[];
}

export interface FeedbackAction {
  action: "close";
}

export interface ComplianceView {
  frameworks: { id: string; name: string; area: string; controls: number; met: number; evidence: string[] }[];
}

export interface EvidenceDownload {
  framework?: string;
  item?: string;
}
