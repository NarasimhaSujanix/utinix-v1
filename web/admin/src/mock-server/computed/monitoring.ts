// Monitoring & audit (prototype p3): usage, value report, cost, traces, the audit log, alerts,
// staff feedback and compliance evidence, answered from the shared demo model.
import type { ActionResult, ListResponse } from "../../api/types/common";
import type {
  AlertRuleCreate,
  AlertsView,
  AuditDetail,
  AuditRow,
  ComplianceView,
  CostView,
  EvidenceDownload,
  FeedbackView,
  TraceView,
  UsageView,
  ValueReport,
} from "../../api/types/monitoring";
import { D, personName } from "../model/db";
import { Problem, bodyOf, slug, type Computed } from "./types";

type OfficeTuple = [string, number, number];
/** time, actor, event, target, ip */
type AuditTuple = [string, string, string, string, string];
/** level, title, note, time, status */
type AlertTuple = ["crit" | "warn" | "info", string, string, string, string];
/** assistant, comment, reason, from, when */
type FeedbackTuple = [string, string, string, string, string];
type ComplianceTuple = [string, string, number, number, string[]];
type BudgetTuple = [string, string, number, number, number, boolean];
/** time, request, assistant, askedFrom, check, decision, reason, rule */
type DecisionTuple = [string, string, string, string, string, string, string, string];

const ok = (message: string): ActionResult => ({ ok: true, message });
const fmt = (n: number) => n.toLocaleString("en-IN");

const getUsage: Computed = (ctx): UsageView => {
  const period = ctx.query.get("period") ?? "Last 30 days";
  const scale = period === "Last 7 days" ? 0.24 : period === "This quarter" ? 2.7 : 1;
  const days = (D.usageDays as number[]).slice(period === "Last 7 days" ? -7 : 0);
  return {
    stats: [
      { label: `Active staff (${period.toLowerCase()})`, value: fmt(Math.round(6940 * Math.min(1, scale + 0.4))), tone: "pri", icon: "users" },
      { label: `Questions (${period.toLowerCase()})`, value: `${(16.4 * scale).toFixed(1)} lakh`, tone: "sec", icon: "chat" },
      { label: "Weekly active of those with access", value: "62%", tone: "ok", icon: "act" },
      { label: "Answers rated helpful", value: "91%", tone: "warn", icon: "tup" },
    ],
    days: { labels: days.map((_, i) => (i % 5 ? "" : `D-${String(days.length - 1 - i)}`)), values: days, unit: "thousand questions" },
    departments: (D.deptUse as [string, number, number][]).map(([label, pct, n]) => ({ label, value: fmt(Math.round(n * scale)), pct: (pct / 31) * 100 })),
    offices: (D.offices as OfficeTuple[]).map(([label, staff, pct]) => ({ label, value: `${String(pct)}% of ${fmt(staff)}`, pct })),
    assistants: D.assistants.filter((a) => a.users).sort((a, b) => b.users - a.users).map((a) => ({
      id: a.id, name: a.name, questions: Math.round(a.users * 6 * scale), users: a.users, helpful: 86 + (a.name.length % 10), trend: (a.name.length % 20) + 2,
    })),
  };
};

const getValueReport: Computed = (): ValueReport => ({
  month: "November 2026",
  figures: [
    { label: "Questions answered", value: "16.4 lakh" },
    { label: "Staff hours saved (est.)", value: "54,600" },
    { label: "Weekly active staff", value: "62%" },
    { label: "Cost per answer", value: "₹ 0.31" },
  ],
  highlights: [
    "HR Policy Assistant answered 28,900 questions – HR section emails down 41%.",
    "Bill Explainer pilot: average dispute call 3.2 minutes shorter at Section Office 4.",
    "Safety and SOP Search used by 2,140 field staff, 38% in Hindi or Bengali.",
    "Content gaps closed: 22 documents added after the October gap report.",
  ],
  method: "Hours saved = questions × measured minutes saved per question type, from the October time study.",
  hours: { labels: ["Commercial", "HR", "Operations", "IT", "Finance", "Customer Care"], values: [18200, 12900, 7400, 6800, 5100, 4200], unit: "hours" },
});

const getCost: Computed = (): CostView => ({
  stats: [
    { label: "Cost so far this month", value: "₹ 3.84 L", tone: "pri", icon: "bar" },
    { label: "Average per answer", value: "₹ 0.31", tone: "sec", icon: "zap" },
    { label: "GPU utilisation (month)", value: "64%", tone: "ok", icon: "cpu" },
    { label: "Departments over alert level", value: String((D.budgets as BudgetTuple[]).filter((b) => b[3] >= b[4]).length), tone: "warn", icon: "alert" },
  ],
  items: (D.budgets as BudgetTuple[]).map((b, i) => {
    const per = 0.24 + i * 0.03;
    const answers = Math.round((b[2] * b[3]) / 100 / per);
    return { id: slug(b[0]), department: b[0], answers, tokens: `${((answers * 1150) / 1e6).toFixed(1)} M`, cost: Math.round((b[2] * b[3]) / 100), perAnswer: per, usedPct: b[3], over: b[3] >= b[4] };
  }),
});

const STEPS: [string, string, number, number][] = [
  ["Keystone", "Signed in · Commercial, Section Office 4", 0, 12],
  ["Shield (in)", "Consumer number tokenised · on topic", 12, 38],
  ["Weave", "Plan: billing history + tariff + supply code", 50, 210],
  ["Relay", "SAP IS-U: 3 readings (2 estimated)", 260, 320],
  ["Vault", "2 passages: Tariff 2026 LT-D, Supply Code 6.11", 260, 140],
  ["Conduit", "Route general → Reason · Commercial budget", 580, 4],
  ["Forge", "Generated 212 tokens on Pool A", 584, 1610],
  ["Shield (out)", "4 of 4 figures match the billing record", 2194, 180],
  ["Pulse", "Audit record saved, in India", 2374, 6],
];

const getTrace: Computed = (ctx): TraceView => {
  const id = (ctx.params.requestId ?? "").trim();
  const d = (D.decisions as DecisionTuple[]).find((x) => x[1] === id);
  if (!d) throw new Problem(404, "not_found", "No trace for that request ID. Traces are kept for 180 days.");
  const total = 2380;
  return {
    request: d[1],
    assistant: d[2],
    when: `Dec 11, ${d[0]}`,
    took: "2.38 s",
    askedFrom: d[3].replace(/\bSO-(\d+)/, "Section Office $1"),
    // A redaction lets the request through: the trace reports the request as passed.
    decision: d[5] === "Redact" ? "Pass" : d[5],
    question: d[2] === "Bill Explainer" ? "Why is the October bill for consumer CN-⟨tok_7f3a⟩ so high?" : `A question to ${d[2]} (stored masked)`,
    spans: STEPS.map(([label, note, start, ms]) => ({
      label,
      note: label.startsWith("Shield") && d[5] !== "Redact" && d[4].includes(label.includes("out") ? "out" : "in") ? `${d[4]}: ${d[6]}` : note,
      duration: ms >= 1000 ? `${(ms / 1000).toFixed(2)} s` : `${String(ms)} ms`,
      start: (start / total) * 100,
      width: (ms / total) * 100,
    })),
    answer: d[5] === "Block" ? "No answer was generated: the request was blocked by a guardrail." : "August and September were billed on an estimate of 96 units each. October’s actual reading added 220 units, billed at current slab rates…",
  };
};

const audit = () => D.audit as AuditTuple[];
const auditRow = (r: AuditTuple, i: number): AuditRow => ({ id: `ev${String(i)}`, time: r[0], actorName: r[1] === "system" ? "System" : personName(r[1]), system: r[1] === "system", event: r[2], target: r[3], ip: r[4] });

const listAudit: Computed = (ctx): ListResponse<AuditRow> => {
  const q = (ctx.query.get("q") ?? "").toLowerCase();
  const items = audit().map(auditRow).filter((r) => !q || [r.time, r.actorName, r.event, r.target, r.ip].join(" ").toLowerCase().includes(q));
  return { items, total: items.length };
};

const getAuditEvent: Computed = (ctx): AuditDetail => {
  const i = Number((ctx.params.eventId ?? "").replace(/^ev/, ""));
  const r = audit()[i];
  if (!r) throw new Problem(404, "not_found", "No such audit record.");
  const row = auditRow(r, i);
  return { row, record: JSON.stringify({ time: `2026-${r[0]}`, actor: r[1], event: r[2], target: r[3], ip: r[4], env: "Production", clock: "NIC time server", stored: "India", result: "success" }, null, 2) };
};

const alerts = () => D.alerts as AlertTuple[];
const RULES = [
  { id: "r1", rule: "GPU pool queue", threshold: "p95 wait > 2 s for 5 min", notify: "IT on-call (SMS, Teams)" },
  { id: "r2", rule: "Department budget", threshold: "≥ alert level", notify: "Budget owner (email)" },
  { id: "r3", rule: "Connector failure", threshold: "3 errors in 10 min", notify: "IT on-call" },
  { id: "r4", rule: "Groundedness retries", threshold: "+15% week on week", notify: "Assistant owner" },
  { id: "r5", rule: "Drift", threshold: "Weekly regression outside tolerance", notify: "Platform admin" },
];

const listAlerts: Computed = (): AlertsView => ({
  alerts: alerts().map((a, i) => ({ id: `al${String(i)}`, level: a[0], title: a[1], note: a[2], time: a[3], status: a[4] })),
  rules: RULES,
  watch: ["Department budget", "GPU pool queue", "Connector errors", "Guardrail blocks", "Helpful rating"],
  channels: ["Email", "Teams", "SMS (on-call)"],
});

const acknowledgeAlert: Computed = (ctx): ActionResult => {
  const a = alerts()[Number((ctx.params.alertId ?? "").replace(/^al/, ""))];
  if (!a) throw new Problem(404, "not_found", "No such alert.");
  if (a[4] !== "Open") throw new Problem(409, "not_open", "Only an open alert can be acknowledged.");
  a[4] = "Acknowledged";
  return ok("Acknowledged");
};

const createAlertRule: Computed = (ctx): ActionResult => {
  const b = bodyOf<AlertRuleCreate>(ctx);
  if (!b.watch || !b.condition?.trim()) throw new Problem(422, "missing", "Choose what to watch and give a condition.");
  RULES.push({ id: `r${String(RULES.length + 1)}`, rule: b.watch, threshold: b.condition.trim(), notify: b.notify ?? "Email" });
  return ok("Alert rule created");
};

const closedFeedback = new Map<string, string>();
const fbId = (f: FeedbackTuple) => slug(`${f[0]} ${f[1]}`).slice(0, 40);

const getFeedback: Computed = (): FeedbackView => {
  const all = D.feedback as FeedbackTuple[];
  const open = all.filter((f) => !closedFeedback.has(fbId(f))).length;
  return {
    stats: [
      { label: "Helpful", value: "91%", tone: "ok", icon: "tup" },
      { label: "Ratings this month", value: "3,410", tone: "sec", icon: "cmt" },
      { label: "Open for review", value: String(open), tone: "warn", icon: "alert" },
      { label: "Median time to close", value: "1.4 days", tone: "pri", icon: "clock" },
    ],
    items: all.map((f) => ({ id: fbId(f), assistant: f[0], comment: f[1], reason: f[2], from: personName(f[3]), when: f[4], status: closedFeedback.get(fbId(f)) ?? "Open" })),
  };
};

const feedbackAction: Computed = (ctx): ActionResult => {
  const f = (D.feedback as FeedbackTuple[]).find((x) => fbId(x) === ctx.params.feedbackId);
  if (!f) throw new Problem(404, "not_found", "No such rating.");
  closedFeedback.set(fbId(f), "Closed");
  return ok("Closed · the person who rated it is told");
};

const getCompliance: Computed = (): ComplianceView => ({
  frameworks: (D.compliance as ComplianceTuple[]).map((c) => ({ id: slug(c[0]), name: c[0], area: c[1], controls: c[2], met: c[3], evidence: c[4] })),
});

const downloadEvidence: Computed = (ctx): ActionResult => {
  const b = bodyOf<EvidenceDownload>(ctx);
  return ok(b.item ? `${b.item} downloaded` : "Evidence pack downloaded (signed ZIP)");
};

export const monitoringHandlers: Record<string, Computed> = {
  "monitoring.getUsage": getUsage,
  "monitoring.getValueReport": getValueReport,
  "monitoring.downloadValueReport": () => ok("Value report PDF downloaded"),
  "monitoring.getCost": getCost,
  "monitoring.exportChargeback": () => ok("Chargeback CSV exported for Finance"),
  "monitoring.getTrace": getTrace,
  "monitoring.listAudit": listAudit,
  "monitoring.getAuditEvent": getAuditEvent,
  "monitoring.siemStatus": () => ok("Streaming to security monitoring: healthy"),
  "monitoring.exportAudit": () => ok("Audit pack exported (signed)"),
  "monitoring.listAlerts": listAlerts,
  "monitoring.acknowledgeAlert": acknowledgeAlert,
  "monitoring.createAlertRule": createAlertRule,
  "monitoring.getFeedback": getFeedback,
  "monitoring.feedbackAction": feedbackAction,
  "monitoring.getCompliance": getCompliance,
  "monitoring.downloadEvidence": downloadEvidence,
};
