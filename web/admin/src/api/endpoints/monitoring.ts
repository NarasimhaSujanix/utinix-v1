// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Monitoring & audit endpoints. Layer: pulse (see each endpoint for exceptions).
import { defineEndpoint } from "../endpoint";
import type { ListResponse, ActionResult, ActionRequest } from "../types/common";
import type {
  AlertsSummary,
  AuditRow,
  ComplianceSummary,
  CostRow,
  CostSummary,
  FeedbackRow,
  FeedbackSummary,
  RulesRow,
  TracesSummary,
  UsageRow,
  UsageSummary,
  ValueSummary,
} from "../types/monitoring";

export const getUsageSummary = defineEndpoint<UsageSummary>({
  id: "monitoring.getUsageSummary",
  method: "GET",
  path: "/admin/v1/monitoring/usage/summary",
  layer: "pulse",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Monitoring & audit › Usage & adoption.",
  response: "UsageSummary",
  mock: "monitoring/usage.summary.json",
  usedBy: ["/monitoring/usage"],
});

export const listUsage = defineEndpoint<ListResponse<UsageRow>>({
  id: "monitoring.listUsage",
  method: "GET",
  path: "/admin/v1/monitoring/usage",
  layer: "pulse",
  kind: "list",
  summary: 'Rows of the "Usage & adoption" table on Monitoring & audit › Usage & adoption.',
  response: "ListResponse<UsageRow>",
  mock: "monitoring/usage.list.json",
  usedBy: ["/monitoring/usage"],
});

export const getValueSummary = defineEndpoint<ValueSummary>({
  id: "monitoring.getValueSummary",
  method: "GET",
  path: "/admin/v1/monitoring/value/summary",
  layer: "pulse",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Monitoring & audit › Value report.",
  response: "ValueSummary",
  mock: "monitoring/value.summary.json",
  usedBy: ["/monitoring/value"],
});

export const downloadPdf = defineEndpoint<ActionResult, ActionRequest>({
  id: "monitoring.downloadPdf",
  method: "POST",
  path: "/admin/v1/monitoring/value/actions/download-pdf",
  layer: "pulse",
  kind: "action",
  summary: '"Download PDF" on Monitoring & audit › Value report.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/monitoring/value"],
});

export const getCostSummary = defineEndpoint<CostSummary>({
  id: "monitoring.getCostSummary",
  method: "GET",
  path: "/admin/v1/monitoring/cost/summary",
  layer: "pulse",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Monitoring & audit › Cost by department.",
  response: "CostSummary",
  mock: "monitoring/cost.summary.json",
  usedBy: ["/monitoring/cost"],
});

export const listCost = defineEndpoint<ListResponse<CostRow>>({
  id: "monitoring.listCost",
  method: "GET",
  path: "/admin/v1/monitoring/cost",
  layer: "pulse",
  kind: "list",
  summary: 'Rows of the "Cost by department" table on Monitoring & audit › Cost by department.',
  response: "ListResponse<CostRow>",
  mock: "monitoring/cost.list.json",
  usedBy: ["/monitoring/cost"],
});

export const exportChargeback = defineEndpoint<ActionResult, ActionRequest>({
  id: "monitoring.exportChargeback",
  method: "POST",
  path: "/admin/v1/monitoring/cost/actions/export-chargeback",
  layer: "pulse",
  kind: "action",
  summary: '"Export chargeback" on Monitoring & audit › Cost by department.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/monitoring/cost"],
});

export const listAudit = defineEndpoint<ListResponse<AuditRow>>({
  id: "monitoring.listAudit",
  method: "GET",
  path: "/admin/v1/monitoring/audit",
  layer: "pulse",
  kind: "list",
  summary: 'Rows of the "Audit log" table on Monitoring & audit › Audit log.',
  response: "ListResponse<AuditRow>",
  mock: "monitoring/audit.list.json",
  usedBy: ["/monitoring/audit"],
});

export const siemStatus = defineEndpoint<ActionResult, ActionRequest>({
  id: "monitoring.siemStatus",
  method: "POST",
  path: "/admin/v1/monitoring/audit/actions/siem-status",
  layer: "pulse",
  kind: "action",
  summary: '"SIEM status" on Monitoring & audit › Audit log.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/monitoring/audit"],
});

export const exportAction = defineEndpoint<ActionResult, ActionRequest>({
  id: "monitoring.exportAction",
  method: "POST",
  path: "/admin/v1/monitoring/audit/actions/export",
  layer: "pulse",
  kind: "action",
  summary: '"Export" on Monitoring & audit › Audit log.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/monitoring/audit"],
});

export const getFeedbackSummary = defineEndpoint<FeedbackSummary>({
  id: "monitoring.getFeedbackSummary",
  method: "GET",
  path: "/admin/v1/monitoring/feedback/summary",
  layer: "pulse",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Monitoring & audit › Staff feedback.",
  response: "FeedbackSummary",
  mock: "monitoring/feedback.summary.json",
  usedBy: ["/monitoring/feedback"],
});

export const listFeedback = defineEndpoint<ListResponse<FeedbackRow>>({
  id: "monitoring.listFeedback",
  method: "GET",
  path: "/admin/v1/monitoring/feedback",
  layer: "pulse",
  kind: "list",
  summary: 'Rows of the "Staff feedback" table on Monitoring & audit › Staff feedback.',
  response: "ListResponse<FeedbackRow>",
  mock: "monitoring/feedback.list.json",
  usedBy: ["/monitoring/feedback"],
});

export const getTracesSummary = defineEndpoint<TracesSummary>({
  id: "monitoring.getTracesSummary",
  method: "GET",
  path: "/admin/v1/monitoring/traces/summary",
  layer: "pulse",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Monitoring & audit › Traces.",
  response: "TracesSummary",
  mock: "monitoring/traces.summary.json",
  usedBy: ["/monitoring/traces"],
});

export const find = defineEndpoint<ActionResult, ActionRequest>({
  id: "monitoring.find",
  method: "POST",
  path: "/admin/v1/monitoring/traces/actions/find",
  layer: "pulse",
  kind: "action",
  summary: '"Find" on Monitoring & audit › Traces.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/monitoring/traces"],
});

export const getAlertsSummary = defineEndpoint<AlertsSummary>({
  id: "monitoring.getAlertsSummary",
  method: "GET",
  path: "/admin/v1/monitoring/alerts/summary",
  layer: "pulse",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Monitoring & audit › Alerts.",
  response: "AlertsSummary",
  mock: "monitoring/alerts.summary.json",
  usedBy: ["/monitoring/alerts"],
});

export const listRules = defineEndpoint<ListResponse<RulesRow>>({
  id: "monitoring.listRules",
  method: "GET",
  path: "/admin/v1/monitoring/alerts/rules",
  layer: "pulse",
  kind: "list",
  summary: 'Rows of the "Rules" table on Monitoring & audit › Alerts.',
  response: "ListResponse<RulesRow>",
  mock: "monitoring/alerts.rules.json",
  usedBy: ["/monitoring/alerts"],
});

export const createAlertRule = defineEndpoint<ActionResult, ActionRequest>({
  id: "monitoring.createAlertRule",
  method: "POST",
  path: "/admin/v1/monitoring/alerts/actions/new-alert-rule",
  layer: "pulse",
  kind: "action",
  summary: '"New alert rule" on Monitoring & audit › Alerts.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/monitoring/alerts"],
});

export const acknowledge = defineEndpoint<ActionResult, ActionRequest>({
  id: "monitoring.acknowledge",
  method: "POST",
  path: "/admin/v1/monitoring/alerts/actions/acknowledge",
  layer: "pulse",
  kind: "action",
  summary: '"Acknowledge" on Monitoring & audit › Alerts.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/monitoring/alerts"],
});

export const getComplianceSummary = defineEndpoint<ComplianceSummary>({
  id: "monitoring.getComplianceSummary",
  method: "GET",
  path: "/admin/v1/monitoring/compliance/summary",
  layer: "pulse",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Monitoring & audit › Compliance evidence.",
  response: "ComplianceSummary",
  mock: "monitoring/compliance.summary.json",
  usedBy: ["/monitoring/compliance"],
});

export const downloadEvidencePack = defineEndpoint<ActionResult, ActionRequest>({
  id: "monitoring.downloadEvidencePack",
  method: "POST",
  path: "/admin/v1/monitoring/compliance/actions/download-evidence-pack",
  layer: "pulse",
  kind: "action",
  summary: '"Download evidence pack" on Monitoring & audit › Compliance evidence.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/monitoring/compliance"],
});
