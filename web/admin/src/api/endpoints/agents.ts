// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Agents endpoints. Layer: weave (see each endpoint for exceptions).
import { defineEndpoint } from "../endpoint";
import type { ListResponse, ActionResult, ActionRequest } from "../types/common";
import type {
  AgentOverviewSettings,
  AgentOverviewView,
  AgentRecentRunsRow,
  AgentrunOverviewRow,
  AgentrunOverviewView,
  ApprovalsRow,
  AuditRow,
  HighestLevelPerDepartmentRow,
  OverviewSummary,
  PolicyRow,
  PolicySettings,
  PolicySummary,
  RegistryRow,
  RunningNowRow,
  RunsRow,
  ToolsRow,
} from "../types/agents";

export const getOverviewSummary = defineEndpoint<OverviewSummary>({
  id: "agents.getOverviewSummary",
  method: "GET",
  path: "/admin/v1/agents/overview/summary",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Agents › Overview.",
  response: "OverviewSummary",
  mock: "agents/overview.summary.json",
  usedBy: ["/agents/overview"],
});

export const listRunningNow = defineEndpoint<ListResponse<RunningNowRow>>({
  id: "agents.listRunningNow",
  method: "GET",
  path: "/admin/v1/agents/overview/running-now",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "Running now" table on Agents › Overview.',
  response: "ListResponse<RunningNowRow>",
  mock: "agents/overview.running-now.json",
  usedBy: ["/agents/overview"],
});

export const autonomyPolicy = defineEndpoint<ActionResult, ActionRequest>({
  id: "agents.autonomyPolicy",
  method: "POST",
  path: "/admin/v1/agents/overview/actions/autonomy-policy",
  layer: "weave",
  kind: "action",
  summary: '"Autonomy policy" on Agents › Overview.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/agents/overview"],
});

export const stopAgents = defineEndpoint<ActionResult, ActionRequest>({
  id: "agents.stopAgents",
  method: "POST",
  path: "/admin/v1/agents/overview/actions/stop-agents",
  layer: "weave",
  kind: "action",
  summary: '"Stop all agents" on Agents › Overview.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/agents/overview"],
});

export const stopRunningNow = defineEndpoint<ActionResult, ActionRequest, { id: string }>({
  id: "agents.stopRunningNow",
  method: "POST",
  path: "/admin/v1/agents/overview/running-now/{id}/actions/stop",
  layer: "weave",
  kind: "action",
  summary: '"Stop" on Agents › Overview (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["id"],
  usedBy: ["/agents/overview"],
});

export const listRegistry = defineEndpoint<ListResponse<RegistryRow>>({
  id: "agents.listRegistry",
  method: "GET",
  path: "/admin/v1/agents/registry",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "Agent registry" table on Agents › Agent registry.',
  response: "ListResponse<RegistryRow>",
  mock: "agents/registry.list.json",
  usedBy: ["/agents/registry"],
});

export const createAgentTemplate = defineEndpoint<ActionResult, ActionRequest>({
  id: "agents.createAgentTemplate",
  method: "POST",
  path: "/admin/v1/agents/registry/actions/new-agent-template",
  layer: "weave",
  kind: "action",
  summary: '"New agent template" on Agents › Agent registry.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/agents/registry"],
});

export const listRuns = defineEndpoint<ListResponse<RunsRow>>({
  id: "agents.listRuns",
  method: "GET",
  path: "/admin/v1/agents/runs",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "Runs & kill switch" table on Agents › Runs & kill switch.',
  response: "ListResponse<RunsRow>",
  mock: "agents/runs.list.json",
  usedBy: ["/agents/runs"],
});

export const stopDepartment = defineEndpoint<ActionResult, ActionRequest>({
  id: "agents.stopDepartment",
  method: "POST",
  path: "/admin/v1/agents/runs/actions/stop-department",
  layer: "weave",
  kind: "action",
  summary: '"Stop a department" on Agents › Runs & kill switch.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/agents/runs"],
});

export const stopAgents2 = defineEndpoint<ActionResult, ActionRequest>({
  id: "agents.stopAgents2",
  method: "POST",
  path: "/admin/v1/agents/runs/actions/stop-agents",
  layer: "weave",
  kind: "action",
  summary: '"Stop all agents" on Agents › Runs & kill switch.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/agents/runs"],
});

export const listApprovals = defineEndpoint<ListResponse<ApprovalsRow>>({
  id: "agents.listApprovals",
  method: "GET",
  path: "/admin/v1/agents/approvals",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "Approvals" table on Agents › Approvals.',
  response: "ListResponse<ApprovalsRow>",
  mock: "agents/approvals.list.json",
  usedBy: ["/agents/approvals"],
});

export const remindApproval = defineEndpoint<ActionResult, ActionRequest, { id: string }>({
  id: "agents.remindApproval",
  method: "POST",
  path: "/admin/v1/agents/approvals/{id}/actions/remind",
  layer: "weave",
  kind: "action",
  summary: '"Remind" on Agents › Approvals (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["id"],
  usedBy: ["/agents/approvals"],
});

export const getPolicySummary = defineEndpoint<PolicySummary>({
  id: "agents.getPolicySummary",
  method: "GET",
  path: "/admin/v1/agents/policy/summary",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Agents › Autonomy policy.",
  response: "PolicySummary",
  mock: "agents/policy.summary.json",
  usedBy: ["/agents/policy"],
});

export const updatePolicySettings = defineEndpoint<PolicySettings, Partial<PolicySettings>>({
  id: "agents.updatePolicySettings",
  method: "PATCH",
  path: "/admin/v1/agents/policy/settings",
  layer: "weave",
  kind: "update",
  summary: "Change one or more settings on Agents › Autonomy policy. Send only the fields that changed.",
  response: "PolicySettings",
  request: "Partial<PolicySettings>",
  mock: "agents/policy.summary.json",
  usedBy: ["/agents/policy"],
});

export const listPolicy = defineEndpoint<ListResponse<PolicyRow>>({
  id: "agents.listPolicy",
  method: "GET",
  path: "/admin/v1/agents/policy",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "Autonomy policy" table on Agents › Autonomy policy.',
  response: "ListResponse<PolicyRow>",
  mock: "agents/policy.list.json",
  usedBy: ["/agents/policy"],
});

export const listHighestLevelPerDepartment = defineEndpoint<ListResponse<HighestLevelPerDepartmentRow>>({
  id: "agents.listHighestLevelPerDepartment",
  method: "GET",
  path: "/admin/v1/agents/policy/highest-level-per-department",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "Highest level per department" table on Agents › Autonomy policy.',
  response: "ListResponse<HighestLevelPerDepartmentRow>",
  mock: "agents/policy.highest-level-per-department.json",
  usedBy: ["/agents/policy"],
});

export const updateHighestLevelPerDepartment = defineEndpoint<
  HighestLevelPerDepartmentRow,
  Partial<HighestLevelPerDepartmentRow>,
  { id: string }
>({
  id: "agents.updateHighestLevelPerDepartment",
  method: "PATCH",
  path: "/admin/v1/agents/policy/highest-level-per-department/{id}",
  layer: "weave",
  kind: "update",
  summary: 'Change a row of the "Highest level per department" table (the toggles and choices in its cells).',
  response: "HighestLevelPerDepartmentRow",
  request: "Partial<HighestLevelPerDepartmentRow>",
  pathParams: ["id"],
  mock: "agents/policy.highest-level-per-department.json",
  usedBy: ["/agents/policy"],
});

export const savePolicy = defineEndpoint<ActionResult, ActionRequest>({
  id: "agents.savePolicy",
  method: "POST",
  path: "/admin/v1/agents/policy/actions/save-policy",
  layer: "weave",
  kind: "action",
  summary: '"Save policy" on Agents › Autonomy policy.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/agents/policy"],
});

export const listTools = defineEndpoint<ListResponse<ToolsRow>>({
  id: "agents.listTools",
  method: "GET",
  path: "/admin/v1/agents/tools",
  layer: "relay",
  kind: "list",
  summary: 'Rows of the "Tool permissions" table on Agents › Tool permissions.',
  response: "ListResponse<ToolsRow>",
  mock: "agents/tools.list.json",
  usedBy: ["/agents/tools"],
});

export const listAudit = defineEndpoint<ListResponse<AuditRow>>({
  id: "agents.listAudit",
  method: "GET",
  path: "/admin/v1/agents/audit",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "Agent audit" table on Agents › Agent audit.',
  response: "ListResponse<AuditRow>",
  mock: "agents/audit.list.json",
  usedBy: ["/agents/audit"],
});

export const exportAction = defineEndpoint<ActionResult, ActionRequest>({
  id: "agents.exportAction",
  method: "POST",
  path: "/admin/v1/agents/audit/actions/export",
  layer: "weave",
  kind: "action",
  summary: '"Export" on Agents › Agent audit.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/agents/audit"],
});

export const getAgentrunOverview = defineEndpoint<AgentrunOverviewView, undefined, { runId: string }>({
  id: "agents.getAgentrunOverview",
  method: "GET",
  path: "/admin/v1/agent-runs/{runId}",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Agent run › overview.",
  response: "AgentrunOverviewView",
  pathParams: ["runId"],
  mock: "agents/agentrun-overview.summary.json",
  usedBy: ["/agentrun/:id"],
});

export const listAgentrunOverview = defineEndpoint<ListResponse<AgentrunOverviewRow>, undefined, { runId: string }>({
  id: "agents.listAgentrunOverview",
  method: "GET",
  path: "/admin/v1/agent-runs/{runId}/overview",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "agentrun-overview" table on Agent run › overview.',
  response: "ListResponse<AgentrunOverviewRow>",
  pathParams: ["runId"],
  mock: "agents/agentrun-overview.overview.json",
  usedBy: ["/agentrun/:id"],
});

export const stopRun = defineEndpoint<ActionResult, ActionRequest, { runId: string }>({
  id: "agents.stopRun",
  method: "POST",
  path: "/admin/v1/agent-runs/{runId}/actions/stop-run",
  layer: "weave",
  kind: "action",
  summary: '"Stop this run" on Agent run › overview.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["runId"],
  usedBy: ["/agentrun/:id"],
});

export const getAgentOverview = defineEndpoint<AgentOverviewView, undefined, { agentId: string }>({
  id: "agents.getAgentOverview",
  method: "GET",
  path: "/admin/v1/agents/{agentId}",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Agent › overview.",
  response: "AgentOverviewView",
  pathParams: ["agentId"],
  mock: "agents/agent-overview.summary.json",
  usedBy: ["/agent/:id"],
});

export const updateAgentSettings = defineEndpoint<
  AgentOverviewSettings,
  Partial<AgentOverviewSettings>,
  { agentId: string }
>({
  id: "agents.updateAgentSettings",
  method: "PATCH",
  path: "/admin/v1/agents/{agentId}/settings",
  layer: "weave",
  kind: "update",
  summary: "Change one or more settings on Agent › overview. Send only the fields that changed.",
  response: "AgentOverviewSettings",
  request: "Partial<AgentOverviewSettings>",
  pathParams: ["agentId"],
  mock: "agents/agent-overview.summary.json",
  usedBy: ["/agent/:id"],
});

export const listAgentRecentRuns = defineEndpoint<ListResponse<AgentRecentRunsRow>, undefined, { agentId: string }>({
  id: "agents.listAgentRecentRuns",
  method: "GET",
  path: "/admin/v1/agents/{agentId}/recent-runs",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "Recent runs" table on Agent › overview.',
  response: "ListResponse<AgentRecentRunsRow>",
  pathParams: ["agentId"],
  mock: "agents/agent-overview.recent-runs.json",
  usedBy: ["/agent/:id"],
});

export const pause = defineEndpoint<ActionResult, ActionRequest, { agentId: string }>({
  id: "agents.pause",
  method: "POST",
  path: "/admin/v1/agents/{agentId}/actions/pause",
  layer: "weave",
  kind: "action",
  summary: '"Pause" on Agent › overview.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["agentId"],
  usedBy: ["/agent/:id"],
});

export const stopRuns = defineEndpoint<ActionResult, ActionRequest, { agentId: string }>({
  id: "agents.stopRuns",
  method: "POST",
  path: "/admin/v1/agents/{agentId}/actions/stop-runs",
  layer: "weave",
  kind: "action",
  summary: '"Stop runs" on Agent › overview.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["agentId"],
  usedBy: ["/agent/:id"],
});
