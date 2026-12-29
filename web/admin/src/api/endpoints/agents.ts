// Agents endpoints (layer: weave). Modelled on the utinix-admin mockup; owned by hand.
import { defineEndpoint } from "../endpoint";
import type { ActionRequest, ActionResult, ListResponse } from "../types/common";
import type {
  AgentAction,
  AgentApproval,
  AgentAuditRow,
  AgentDetail,
  AgentPolicyUpdate,
  AgentPolicyView,
  AgentRunDetail,
  AgentRunsView,
  AgentsOverview,
  AgentsView,
  StopAll,
  StopDepartment,
} from "../types/agents";

export const getAgentsOverview = defineEndpoint<AgentsOverview>({
  id: "agents.getAgentsOverview",
  method: "GET",
  path: "/admin/v1/agents/overview",
  layer: "weave",
  kind: "get",
  summary: "Active agents, runs now, approvals waiting, agents by autonomy level and runs stopped by limits or guardrails.",
  response: "AgentsOverview",
  usedBy: ["/agents/overview"],
});

export const listAgents = defineEndpoint<AgentsView>({
  id: "agents.listAgents",
  method: "GET",
  path: "/admin/v1/agents",
  layer: "weave",
  kind: "list",
  summary: "Every agent in the organisation, its owner, autonomy level, runs and status.",
  response: "AgentsView",
  usedBy: ["/agents/registry"],
});

export const getAgent = defineEndpoint<AgentDetail, undefined, { agentId: string }>({
  id: "agents.getAgent",
  method: "GET",
  path: "/admin/v1/agents/{agentId}",
  layer: "weave",
  kind: "get",
  summary: "One agent: its tools, release check, recent runs and the autonomy its department allows.",
  response: "AgentDetail",
  pathParams: ["agentId"],
  usedBy: ["/agent/:id"],
});

export const agentAction = defineEndpoint<ActionResult, AgentAction, { agentId: string }>({
  id: "agents.agentAction",
  method: "POST",
  path: "/admin/v1/agents/{agentId}/actions",
  layer: "weave",
  kind: "action",
  summary: "Approve, send back, pause, resume, stop runs, explain a block, or change the autonomy level of an agent.",
  response: "ActionResult",
  request: "AgentAction",
  pathParams: ["agentId"],
  usedBy: ["/agent/:id"],
});

export const getAgentPolicy = defineEndpoint<AgentPolicyView>({
  id: "agents.getAgentPolicy",
  method: "GET",
  path: "/admin/v1/agents/policy",
  layer: "weave",
  kind: "get",
  summary: "Autonomy levels, the highest level per department, default run limits and what is never allowed.",
  response: "AgentPolicyView",
  usedBy: ["/agents/policy"],
});

export const updateAgentPolicy = defineEndpoint<ActionResult, AgentPolicyUpdate>({
  id: "agents.updateAgentPolicy",
  method: "PATCH",
  path: "/admin/v1/agents/policy",
  layer: "weave",
  kind: "action",
  summary: "Change the highest level per department or the default run limits. Recorded in the audit log.",
  response: "ActionResult",
  request: "AgentPolicyUpdate",
  usedBy: ["/agents/policy"],
});

export const listAgentRuns = defineEndpoint<AgentRunsView>({
  id: "agents.listAgentRuns",
  method: "GET",
  path: "/admin/v1/agent-runs",
  layer: "weave",
  kind: "list",
  summary: "Every agent run across the organisation.",
  response: "AgentRunsView",
  usedBy: ["/agents/runs"],
});

export const getAgentRun = defineEndpoint<AgentRunDetail, undefined, { runId: string }>({
  id: "agents.getAgentRun",
  method: "GET",
  path: "/admin/v1/agent-runs/{runId}",
  layer: "weave",
  kind: "get",
  summary: "One run: every step, the system it used, the result and why.",
  response: "AgentRunDetail",
  pathParams: ["runId"],
  usedBy: ["/agentrun/:id"],
});

export const stopAgentRun = defineEndpoint<ActionResult, ActionRequest, { runId: string }>({
  id: "agents.stopAgentRun",
  method: "POST",
  path: "/admin/v1/agent-runs/{runId}/actions/stop",
  layer: "weave",
  kind: "action",
  summary: "Stop one run after its current step. The owner is told.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["runId"],
  usedBy: ["/agents/overview", "/agentrun/:id"],
});

export const stopDepartmentAgents = defineEndpoint<ActionResult, StopDepartment>({
  id: "agents.stopDepartmentAgents",
  method: "POST",
  path: "/admin/v1/agents/actions/stop-department",
  layer: "weave",
  kind: "action",
  summary: "Stop a department's running agents and pause its schedules.",
  response: "ActionResult",
  request: "StopDepartment",
  usedBy: ["/agents/runs"],
});

export const stopAllAgents = defineEndpoint<ActionResult, StopAll>({
  id: "agents.stopAllAgents",
  method: "POST",
  path: "/admin/v1/agents/actions/stop-all",
  layer: "weave",
  kind: "action",
  summary: "Ask to stop every agent. A second security admin must confirm within 10 minutes.",
  response: "ActionResult",
  request: "StopAll",
  usedBy: ["/agents/overview", "/agents/runs"],
});

export const listAgentApprovals = defineEndpoint<ListResponse<AgentApproval>>({
  id: "agents.listAgentApprovals",
  method: "GET",
  path: "/admin/v1/agent-approvals",
  layer: "weave",
  kind: "list",
  summary: "Changes agents prepared that wait on people to approve.",
  response: "ListResponse<AgentApproval>",
  usedBy: ["/agents/approvals"],
});

export const remindAgentApproval = defineEndpoint<ActionResult, ActionRequest, { runId: string }>({
  id: "agents.remindAgentApproval",
  method: "POST",
  path: "/admin/v1/agent-approvals/{runId}/actions/remind",
  layer: "weave",
  kind: "action",
  summary: "Remind the approvers of a waiting change.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["runId"],
  usedBy: ["/agents/approvals"],
});

export const listAgentAudit = defineEndpoint<ListResponse<AgentAuditRow>>({
  id: "agents.listAgentAudit",
  method: "GET",
  path: "/admin/v1/agent-audit",
  layer: "weave",
  kind: "list",
  summary: "Every step every agent took, as whom, and the result.",
  response: "ListResponse<AgentAuditRow>",
  usedBy: ["/agents/audit"],
});

export const exportAgentAudit = defineEndpoint<ActionResult, ActionRequest>({
  id: "agents.exportAgentAudit",
  method: "POST",
  path: "/admin/v1/agent-audit/export",
  layer: "weave",
  kind: "action",
  summary: "Export the agent audit as CSV.",
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/agents/audit"],
});
