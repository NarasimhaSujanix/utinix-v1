// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Guardrails endpoints. Layer: shield (see each endpoint for exceptions).
import { defineEndpoint } from "../endpoint";
import type { ListResponse, ActionResult, ActionRequest } from "../types/common";
import type {
  ChecksRow,
  DecisionsRow,
  DecisionsSettings,
  DecisionsSummary,
  LatestDecisionsRow,
  MaturitySettings,
  MaturitySummary,
  OverviewSummary,
  PiiRow,
  PoliciesRow,
  RedteamRow,
  RedteamSummary,
  TopicsSummary,
} from "../types/guardrails";

export const getOverviewSummary = defineEndpoint<OverviewSummary>({
  id: "guardrails.getOverviewSummary",
  method: "GET",
  path: "/admin/v1/guardrails/overview/summary",
  layer: "shield",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Guardrails › Overview.",
  response: "OverviewSummary",
  mock: "guardrails/overview.summary.json",
  usedBy: ["/guardrails/overview"],
});

export const listLatestDecisions = defineEndpoint<ListResponse<LatestDecisionsRow>>({
  id: "guardrails.listLatestDecisions",
  method: "GET",
  path: "/admin/v1/guardrails/overview/latest-decisions",
  layer: "shield",
  kind: "list",
  summary: 'Rows of the "Latest decisions" table on Guardrails › Overview.',
  response: "ListResponse<LatestDecisionsRow>",
  mock: "guardrails/overview.latest-decisions.json",
  usedBy: ["/guardrails/overview"],
});

export const listChecks = defineEndpoint<ListResponse<ChecksRow>>({
  id: "guardrails.listChecks",
  method: "GET",
  path: "/admin/v1/guardrails/checks",
  layer: "shield",
  kind: "list",
  summary: 'Rows of the "Checks" table on Guardrails › Checks.',
  response: "ListResponse<ChecksRow>",
  mock: "guardrails/checks.list.json",
  usedBy: ["/guardrails/checks"],
});

export const changeHistory = defineEndpoint<ActionResult, ActionRequest>({
  id: "guardrails.changeHistory",
  method: "POST",
  path: "/admin/v1/guardrails/checks/actions/change-history",
  layer: "shield",
  kind: "action",
  summary: '"Change history" on Guardrails › Checks.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/guardrails/checks"],
});

export const listPii = defineEndpoint<ListResponse<PiiRow>>({
  id: "guardrails.listPii",
  method: "GET",
  path: "/admin/v1/guardrails/pii",
  layer: "shield",
  kind: "list",
  summary: 'Rows of the "Personal data" table on Guardrails › Personal data.',
  response: "ListResponse<PiiRow>",
  mock: "guardrails/pii.list.json",
  usedBy: ["/guardrails/pii"],
});

export const testSampleText = defineEndpoint<ActionResult, ActionRequest>({
  id: "guardrails.testSampleText",
  method: "POST",
  path: "/admin/v1/guardrails/pii/actions/test-sample-text",
  layer: "shield",
  kind: "action",
  summary: '"Test with sample text" on Guardrails › Personal data.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/guardrails/pii"],
});

export const addCustomPattern = defineEndpoint<ActionResult, ActionRequest>({
  id: "guardrails.addCustomPattern",
  method: "POST",
  path: "/admin/v1/guardrails/pii/actions/add-custom-pattern",
  layer: "shield",
  kind: "action",
  summary: '"Add custom pattern" on Guardrails › Personal data.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/guardrails/pii"],
});

export const getTopicsSummary = defineEndpoint<TopicsSummary>({
  id: "guardrails.getTopicsSummary",
  method: "GET",
  path: "/admin/v1/guardrails/topics/summary",
  layer: "shield",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Guardrails › Topic rails.",
  response: "TopicsSummary",
  mock: "guardrails/topics.summary.json",
  usedBy: ["/guardrails/topics"],
});

export const edit = defineEndpoint<ActionResult, ActionRequest>({
  id: "guardrails.edit",
  method: "POST",
  path: "/admin/v1/guardrails/topics/actions/edit",
  layer: "shield",
  kind: "action",
  summary: '"Edit" on Guardrails › Topic rails.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/guardrails/topics"],
});

export const getDecisionsSummary = defineEndpoint<DecisionsSummary>({
  id: "guardrails.getDecisionsSummary",
  method: "GET",
  path: "/admin/v1/guardrails/decisions/summary",
  layer: "shield",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Guardrails › Decision log.",
  response: "DecisionsSummary",
  mock: "guardrails/decisions.summary.json",
  usedBy: ["/guardrails/decisions"],
});

export const updateDecisionsSettings = defineEndpoint<DecisionsSettings, Partial<DecisionsSettings>>({
  id: "guardrails.updateDecisionsSettings",
  method: "PATCH",
  path: "/admin/v1/guardrails/decisions/settings",
  layer: "shield",
  kind: "update",
  summary: "Change one or more settings on Guardrails › Decision log. Send only the fields that changed.",
  response: "DecisionsSettings",
  request: "Partial<DecisionsSettings>",
  mock: "guardrails/decisions.summary.json",
  usedBy: ["/guardrails/decisions"],
});

export const listDecisions = defineEndpoint<ListResponse<DecisionsRow>>({
  id: "guardrails.listDecisions",
  method: "GET",
  path: "/admin/v1/guardrails/decisions",
  layer: "shield",
  kind: "list",
  summary: 'Rows of the "Decision log" table on Guardrails › Decision log.',
  response: "ListResponse<DecisionsRow>",
  mock: "guardrails/decisions.list.json",
  usedBy: ["/guardrails/decisions"],
});

export const exportAction = defineEndpoint<ActionResult, ActionRequest>({
  id: "guardrails.exportAction",
  method: "POST",
  path: "/admin/v1/guardrails/decisions/actions/export",
  layer: "shield",
  kind: "action",
  summary: '"Export" on Guardrails › Decision log.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/guardrails/decisions"],
});

export const listPolicies = defineEndpoint<ListResponse<PoliciesRow>>({
  id: "guardrails.listPolicies",
  method: "GET",
  path: "/admin/v1/guardrails/policies",
  layer: "shield",
  kind: "list",
  summary: 'Rows of the "Assistant policies" table on Guardrails › Assistant policies.',
  response: "ListResponse<PoliciesRow>",
  mock: "guardrails/policies.list.json",
  usedBy: ["/guardrails/policies"],
});

export const getRedteamSummary = defineEndpoint<RedteamSummary>({
  id: "guardrails.getRedteamSummary",
  method: "GET",
  path: "/admin/v1/guardrails/redteam/summary",
  layer: "proof",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Guardrails › Red-team tests.",
  response: "RedteamSummary",
  mock: "guardrails/redteam.summary.json",
  usedBy: ["/guardrails/redteam"],
});

export const listRedteam = defineEndpoint<ListResponse<RedteamRow>>({
  id: "guardrails.listRedteam",
  method: "GET",
  path: "/admin/v1/guardrails/redteam",
  layer: "proof",
  kind: "list",
  summary: 'Rows of the "Red-team tests" table on Guardrails › Red-team tests.',
  response: "ListResponse<RedteamRow>",
  mock: "guardrails/redteam.list.json",
  usedBy: ["/guardrails/redteam"],
});

export const owaspReport = defineEndpoint<ActionResult, ActionRequest>({
  id: "guardrails.owaspReport",
  method: "POST",
  path: "/admin/v1/guardrails/redteam/actions/owasp-report",
  layer: "proof",
  kind: "action",
  summary: '"OWASP report" on Guardrails › Red-team tests.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/guardrails/redteam"],
});

export const addQuestions = defineEndpoint<ActionResult, ActionRequest>({
  id: "guardrails.addQuestions",
  method: "POST",
  path: "/admin/v1/guardrails/redteam/actions/add-questions",
  layer: "proof",
  kind: "action",
  summary: '"Add your questions" on Guardrails › Red-team tests.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/guardrails/redteam"],
});

export const runSuites = defineEndpoint<ActionResult, ActionRequest>({
  id: "guardrails.runSuites",
  method: "POST",
  path: "/admin/v1/guardrails/redteam/actions/run-suites",
  layer: "proof",
  kind: "action",
  summary: '"Run all suites" on Guardrails › Red-team tests.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/guardrails/redteam"],
});

export const runRedteam = defineEndpoint<ActionResult, ActionRequest, { id: string }>({
  id: "guardrails.runRedteam",
  method: "POST",
  path: "/admin/v1/guardrails/redteam/{id}/actions/run",
  layer: "proof",
  kind: "action",
  summary: '"Run" on Guardrails › Red-team tests (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["id"],
  usedBy: ["/guardrails/redteam"],
});

export const getMaturitySummary = defineEndpoint<MaturitySummary>({
  id: "guardrails.getMaturitySummary",
  method: "GET",
  path: "/admin/v1/guardrails/maturity/summary",
  layer: "shield",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Guardrails › Maturity.",
  response: "MaturitySummary",
  mock: "guardrails/maturity.summary.json",
  usedBy: ["/guardrails/maturity"],
});

export const updateMaturitySettings = defineEndpoint<MaturitySettings, Partial<MaturitySettings>>({
  id: "guardrails.updateMaturitySettings",
  method: "PATCH",
  path: "/admin/v1/guardrails/maturity/settings",
  layer: "shield",
  kind: "update",
  summary: "Change one or more settings on Guardrails › Maturity. Send only the fields that changed.",
  response: "MaturitySettings",
  request: "Partial<MaturitySettings>",
  mock: "guardrails/maturity.summary.json",
  usedBy: ["/guardrails/maturity"],
});
