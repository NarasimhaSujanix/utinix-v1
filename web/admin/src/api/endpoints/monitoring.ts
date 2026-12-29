// Monitoring & audit endpoints (layer: pulse). Modelled on the utinix-admin mockup; owned by hand.
import { defineEndpoint } from "../endpoint";
import type { ActionRequest, ActionResult, ListResponse } from "../types/common";
import type {
  AlertRuleCreate,
  AlertsView,
  AuditDetail,
  AuditRow,
  ComplianceView,
  CostView,
  EvidenceDownload,
  FeedbackAction,
  FeedbackView,
  TraceView,
  UsageView,
  ValueReport,
} from "../types/monitoring";

export const getUsage = defineEndpoint<UsageView>({
  id: "monitoring.getUsage",
  method: "GET",
  path: "/admin/v1/monitoring/usage",
  layer: "pulse",
  kind: "get",
  summary: "Active staff, questions, weekly active share and helpful rating; questions per day; use by department, office and assistant. ?period= picks the window.",
  response: "UsageView",
  usedBy: ["/monitoring/usage"],
});

export const getValueReport = defineEndpoint<ValueReport>({
  id: "monitoring.getValueReport",
  method: "GET",
  path: "/admin/v1/monitoring/value",
  layer: "pulse",
  kind: "get",
  summary: "The monthly value report for leadership: questions answered, hours saved, adoption and cost per answer.",
  response: "ValueReport",
  usedBy: ["/monitoring/value"],
});

export const downloadValueReport = defineEndpoint<ActionResult, ActionRequest>({
  id: "monitoring.downloadValueReport",
  method: "POST",
  path: "/admin/v1/monitoring/value/actions/download",
  layer: "pulse",
  kind: "action",
  summary: "Produce the value report as a PDF.",
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/monitoring/value"],
});

export const getCost = defineEndpoint<CostView>({
  id: "monitoring.getCost",
  method: "GET",
  path: "/admin/v1/monitoring/cost",
  layer: "pulse",
  kind: "get",
  summary: "GPU time converted into a cost per department and per answer, against each budget.",
  response: "CostView",
  usedBy: ["/monitoring/cost"],
});

export const exportChargeback = defineEndpoint<ActionResult, ActionRequest>({
  id: "monitoring.exportChargeback",
  method: "POST",
  path: "/admin/v1/monitoring/cost/actions/export",
  layer: "pulse",
  kind: "action",
  summary: "Export the chargeback for Finance.",
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/monitoring/cost"],
});

export const getTrace = defineEndpoint<TraceView, undefined, { requestId: string }>({
  id: "monitoring.getTrace",
  method: "GET",
  path: "/admin/v1/monitoring/traces/{requestId}",
  layer: "pulse",
  kind: "get",
  summary: "Every step of one request: sign-in, checks, plan, tools, passages, routing, generation and audit, with timings.",
  response: "TraceView",
  pathParams: ["requestId"],
  usedBy: ["/monitoring/traces"],
});

export const listAudit = defineEndpoint<ListResponse<AuditRow>>({
  id: "monitoring.listAudit",
  method: "GET",
  path: "/admin/v1/monitoring/audit",
  layer: "pulse",
  kind: "list",
  summary: "Sign-ins, admin changes, tool calls and decisions. Filter with ?q= and ?range=.",
  response: "ListResponse<AuditRow>",
  usedBy: ["/monitoring/audit"],
});

export const getAuditEvent = defineEndpoint<AuditDetail, undefined, { eventId: string }>({
  id: "monitoring.getAuditEvent",
  method: "GET",
  path: "/admin/v1/monitoring/audit/{eventId}",
  layer: "pulse",
  kind: "get",
  summary: "One audit record with its clock source and where it is stored.",
  response: "AuditDetail",
  pathParams: ["eventId"],
  usedBy: ["/monitoring/audit"],
});

export const siemStatus = defineEndpoint<ActionResult, ActionRequest>({
  id: "monitoring.siemStatus",
  method: "POST",
  path: "/admin/v1/monitoring/audit/actions/siem-status",
  layer: "pulse",
  kind: "action",
  summary: "Check the stream to security monitoring.",
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/monitoring/audit"],
});

export const exportAudit = defineEndpoint<ActionResult, ActionRequest>({
  id: "monitoring.exportAudit",
  method: "POST",
  path: "/admin/v1/monitoring/audit/actions/export",
  layer: "pulse",
  kind: "action",
  summary: "Export a signed audit pack.",
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/monitoring/audit"],
});

export const listAlerts = defineEndpoint<AlertsView>({
  id: "monitoring.listAlerts",
  method: "GET",
  path: "/admin/v1/monitoring/alerts",
  layer: "pulse",
  kind: "list",
  summary: "Open and recent alerts, the alert rules, and the choices for a new rule.",
  response: "AlertsView",
  usedBy: ["/monitoring/alerts"],
});

export const acknowledgeAlert = defineEndpoint<ActionResult, ActionRequest, { alertId: string }>({
  id: "monitoring.acknowledgeAlert",
  method: "POST",
  path: "/admin/v1/monitoring/alerts/{alertId}/actions/acknowledge",
  layer: "pulse",
  kind: "action",
  summary: "Acknowledge an open alert.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["alertId"],
  usedBy: ["/monitoring/alerts"],
});

export const createAlertRule = defineEndpoint<ActionResult, AlertRuleCreate>({
  id: "monitoring.createAlertRule",
  method: "POST",
  path: "/admin/v1/monitoring/alerts/rules",
  layer: "pulse",
  kind: "action",
  summary: "Add an alert rule: what to watch, the condition and who to notify.",
  response: "ActionResult",
  request: "AlertRuleCreate",
  usedBy: ["/monitoring/alerts"],
});

export const getFeedback = defineEndpoint<FeedbackView>({
  id: "monitoring.getFeedback",
  method: "GET",
  path: "/admin/v1/monitoring/feedback",
  layer: "pulse",
  kind: "get",
  summary: "Thumbs-down ratings with a reason, for the assistant owner.",
  response: "FeedbackView",
  usedBy: ["/monitoring/feedback"],
});

export const feedbackAction = defineEndpoint<ActionResult, FeedbackAction, { feedbackId: string }>({
  id: "monitoring.feedbackAction",
  method: "POST",
  path: "/admin/v1/monitoring/feedback/{feedbackId}/actions",
  layer: "pulse",
  kind: "action",
  summary: "Close a rating, or turn it into a test question for the assistant.",
  response: "ActionResult",
  request: "FeedbackAction",
  pathParams: ["feedbackId"],
  usedBy: ["/monitoring/feedback"],
});

export const getCompliance = defineEndpoint<ComplianceView>({
  id: "monitoring.getCompliance",
  method: "GET",
  path: "/admin/v1/monitoring/compliance",
  layer: "pulse",
  kind: "get",
  summary: "Controls and evidence mapped to CEA, DPDP, CERT-In and other guidelines.",
  response: "ComplianceView",
  usedBy: ["/monitoring/compliance"],
});

export const downloadEvidence = defineEndpoint<ActionResult, EvidenceDownload>({
  id: "monitoring.downloadEvidence",
  method: "POST",
  path: "/admin/v1/monitoring/compliance/actions/download",
  layer: "pulse",
  kind: "action",
  summary: "Download one evidence item, or the whole signed evidence pack.",
  response: "ActionResult",
  request: "EvidenceDownload",
  usedBy: ["/monitoring/compliance"],
});

