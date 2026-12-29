// Guardrails endpoints (layer: shield). Modelled on the utinix-admin mockup; owned by hand.
// Changes to checks and topic rails are proposals: they go live only after Proof and a second admin (I-9).
import { defineEndpoint } from "../endpoint";
import type { ActionRequest, ActionResult, ListResponse } from "../types/common";
import type {
  AssistantPolicyRow,
  CheckChange,
  ChecksView,
  DecisionDetail,
  DecisionsView,
  GuardrailsOverview,
  MaturityAnswer,
  MaturityView,
  PiiMaskRequest,
  PiiMaskResult,
  PiiPatternCreate,
  PiiRow,
  PolicyChangeRow,
  PolicyFile,
  RedteamQuestions,
  RedteamRun,
  RedteamView,
  TopicRail,
  TopicRailUpdate,
} from "../types/guardrails";

export const getGuardrailsOverview = defineEndpoint<GuardrailsOverview>({
  id: "guardrails.getGuardrailsOverview",
  method: "GET",
  path: "/admin/v1/guardrails/overview",
  layer: "shield",
  kind: "get",
  summary: "Requests checked, redacted, retried and blocked today; the checks at each stage of the request path; the latest decisions.",
  response: "GuardrailsOverview",
  usedBy: ["/guardrails/overview"],
});

export const listChecks = defineEndpoint<ChecksView>({
  id: "guardrails.listChecks",
  method: "GET",
  path: "/admin/v1/guardrails/checks",
  layer: "shield",
  kind: "list",
  summary: "The guardrails on the path of every request, their mode, action on failure, rule version and any change waiting for sign-off.",
  response: "ChecksView",
  usedBy: ["/guardrails/checks"],
});

export const proposeCheckChange = defineEndpoint<ActionResult, CheckChange, { checkId: string }>({
  id: "guardrails.proposeCheckChange",
  method: "POST",
  path: "/admin/v1/guardrails/checks/{checkId}/changes",
  layer: "shield",
  kind: "action",
  summary: "Propose a change to a check. Proof re-runs its tests, then a second admin signs it off; the change is not live until then.",
  response: "ActionResult",
  request: "CheckChange",
  pathParams: ["checkId"],
  usedBy: ["/guardrails/checks"],
});

export const listPolicyChanges = defineEndpoint<ListResponse<PolicyChangeRow>>({
  id: "guardrails.listPolicyChanges",
  method: "GET",
  path: "/admin/v1/guardrails/changes",
  layer: "shield",
  kind: "list",
  summary: "Change history for checks, topic rails and assistant policies, with changes waiting for sign-off.",
  response: "ListResponse<PolicyChangeRow>",
  usedBy: ["/guardrails/checks"],
});

export const listDecisions = defineEndpoint<DecisionsView>({
  id: "guardrails.listDecisions",
  method: "GET",
  path: "/admin/v1/guardrails/decisions",
  layer: "shield",
  kind: "list",
  summary: "Every guardrail decision with its reason, rule version and request ID. Filter with ?decision= and ?q=.",
  response: "DecisionsView",
  usedBy: ["/guardrails/decisions"],
});

export const getDecision = defineEndpoint<DecisionDetail, undefined, { requestId: string }>({
  id: "guardrails.getDecision",
  method: "GET",
  path: "/admin/v1/guardrails/decisions/{requestId}",
  layer: "shield",
  kind: "get",
  summary: "One request: the decision that acted on it and the result of every other check.",
  response: "DecisionDetail",
  pathParams: ["requestId"],
  usedBy: ["/guardrails/decisions", "/guardrails/overview"],
});

export const exportDecisions = defineEndpoint<ActionResult, ActionRequest>({
  id: "guardrails.exportDecisions",
  method: "POST",
  path: "/admin/v1/guardrails/decisions/actions/export",
  layer: "shield",
  kind: "action",
  summary: "Send the decision log to security monitoring.",
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/guardrails/decisions"],
});

export const listPii = defineEndpoint<ListResponse<PiiRow>>({
  id: "guardrails.listPii",
  method: "GET",
  path: "/admin/v1/guardrails/pii",
  layer: "shield",
  kind: "list",
  summary: "The India personal-data pack and custom patterns: how each is detected and what happens in prompts, answers and logs.",
  response: "ListResponse<PiiRow>",
  usedBy: ["/guardrails/pii"],
});

export const maskSample = defineEndpoint<PiiMaskResult, PiiMaskRequest>({
  id: "guardrails.maskSample",
  method: "POST",
  path: "/admin/v1/guardrails/pii/actions/mask",
  layer: "shield",
  kind: "action",
  summary: "Run sample text through the masking rules. Nothing is stored or logged.",
  response: "PiiMaskResult",
  request: "PiiMaskRequest",
  usedBy: ["/guardrails/pii"],
});

export const addPiiPattern = defineEndpoint<ActionResult, PiiPatternCreate>({
  id: "guardrails.addPiiPattern",
  method: "POST",
  path: "/admin/v1/guardrails/pii/patterns",
  layer: "shield",
  kind: "action",
  summary: "Add a custom pattern. It is tested in Proof before it acts on live traffic.",
  response: "ActionResult",
  request: "PiiPatternCreate",
  usedBy: ["/guardrails/pii"],
});

export const listTopicRails = defineEndpoint<ListResponse<TopicRail>>({
  id: "guardrails.listTopicRails",
  method: "GET",
  path: "/admin/v1/guardrails/topics",
  layer: "shield",
  kind: "list",
  summary: "What each assistant may and may not talk about, and the refusal it gives.",
  response: "ListResponse<TopicRail>",
  usedBy: ["/guardrails/topics"],
});

export const proposeTopicRail = defineEndpoint<ActionResult, TopicRailUpdate, { railId: string }>({
  id: "guardrails.proposeTopicRail",
  method: "POST",
  path: "/admin/v1/guardrails/topics/{railId}/changes",
  layer: "shield",
  kind: "action",
  summary: "Propose new allowed and blocked topics or a new refusal message; waits for a second admin.",
  response: "ActionResult",
  request: "TopicRailUpdate",
  pathParams: ["railId"],
  usedBy: ["/guardrails/topics"],
});

export const listAssistantPolicies = defineEndpoint<ListResponse<AssistantPolicyRow>>({
  id: "guardrails.listAssistantPolicies",
  method: "GET",
  path: "/admin/v1/guardrails/policies",
  layer: "shield",
  kind: "list",
  summary: "One reviewed policy file per assistant: version, reviewer, last change, red-team score and status.",
  response: "ListResponse<AssistantPolicyRow>",
  usedBy: ["/guardrails/policies"],
});

export const getAssistantPolicy = defineEndpoint<PolicyFile, undefined, { policyId: string }>({
  id: "guardrails.getAssistantPolicy",
  method: "GET",
  path: "/admin/v1/guardrails/policies/{policyId}",
  layer: "shield",
  kind: "get",
  summary: "The policy file and its last change, and whether the signed-in admin may approve it.",
  response: "PolicyFile",
  pathParams: ["policyId"],
  usedBy: ["/guardrails/policies"],
});

export const approveAssistantPolicy = defineEndpoint<ActionResult, ActionRequest, { policyId: string }>({
  id: "guardrails.approveAssistantPolicy",
  method: "POST",
  path: "/admin/v1/guardrails/policies/{policyId}/actions/approve",
  layer: "shield",
  kind: "action",
  summary: "Approve a policy change. The admin who made the change cannot approve it.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["policyId"],
  usedBy: ["/guardrails/policies"],
});

export const getRedteam = defineEndpoint<RedteamView>({
  id: "guardrails.getRedteam",
  method: "GET",
  path: "/admin/v1/guardrails/redteam",
  layer: "shield",
  kind: "get",
  summary: "Attack suites, how many questions each stops, when they last ran, and recent failures to fix.",
  response: "RedteamView",
  usedBy: ["/guardrails/redteam"],
});

export const runRedteam = defineEndpoint<ActionResult, RedteamRun>({
  id: "guardrails.runRedteam",
  method: "POST",
  path: "/admin/v1/guardrails/redteam/actions/run",
  layer: "shield",
  kind: "action",
  summary: "Run one suite, or every suite when suiteId is left out.",
  response: "ActionResult",
  request: "RedteamRun",
  usedBy: ["/guardrails/redteam"],
});

export const addRedteamQuestions = defineEndpoint<ActionResult, RedteamQuestions>({
  id: "guardrails.addRedteamQuestions",
  method: "POST",
  path: "/admin/v1/guardrails/redteam/questions",
  layer: "shield",
  kind: "action",
  summary: "Add attack questions to a suite with the outcome expected.",
  response: "ActionResult",
  request: "RedteamQuestions",
  usedBy: ["/guardrails/redteam"],
});

export const exportOwaspReport = defineEndpoint<ActionResult, ActionRequest>({
  id: "guardrails.exportOwaspReport",
  method: "POST",
  path: "/admin/v1/guardrails/redteam/actions/owasp-report",
  layer: "shield",
  kind: "action",
  summary: "Produce the OWASP LLM Top 10 report card.",
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/guardrails/redteam"],
});

export const getMaturity = defineEndpoint<MaturityView>({
  id: "guardrails.getMaturity",
  method: "GET",
  path: "/admin/v1/guardrails/maturity",
  layer: "shield",
  kind: "get",
  summary: "The five guardrail maturity levels, the self-assessment and the indicative level.",
  response: "MaturityView",
  usedBy: ["/guardrails/maturity"],
});

export const answerMaturity = defineEndpoint<MaturityView, MaturityAnswer>({
  id: "guardrails.answerMaturity",
  method: "PATCH",
  path: "/admin/v1/guardrails/maturity",
  layer: "shield",
  kind: "update",
  summary: "Tick or untick one self-assessment statement; returns the new indicative level.",
  response: "MaturityView",
  request: "MaturityAnswer",
  usedBy: ["/guardrails/maturity"],
});

