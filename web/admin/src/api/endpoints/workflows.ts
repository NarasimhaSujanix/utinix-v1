// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Workflows endpoints. Layer: weave (see each endpoint for exceptions).
import { defineEndpoint } from "../endpoint";
import type { ListResponse, ActionResult, ActionRequest } from "../types/common";
import type {
  AllRow,
  FormsRow,
  NeedsAttentionRow,
  OverviewSummary,
  RunsRow,
  TasksRow,
  TasksSummary,
  WfrunOverviewView,
  WorkflowBuilderView,
  WorkflowOverviewView,
  WorkflowRunsRow,
  WorkflowRunsView,
  WorkflowSettingsSettings,
  WorkflowSettingsView,
  WorkflowVersionsRow,
  WorkflowVersionsView,
} from "../types/workflows";

export const getOverviewSummary = defineEndpoint<OverviewSummary>({
  id: "workflows.getOverviewSummary",
  method: "GET",
  path: "/admin/v1/workflows/overview/summary",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Workflows › Overview.",
  response: "OverviewSummary",
  mock: "workflows/overview.summary.json",
  usedBy: ["/workflows/overview"],
});

export const listNeedsAttention = defineEndpoint<ListResponse<NeedsAttentionRow>>({
  id: "workflows.listNeedsAttention",
  method: "GET",
  path: "/admin/v1/workflows/overview/needs-attention",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "Needs attention" table on Workflows › Overview.',
  response: "ListResponse<NeedsAttentionRow>",
  mock: "workflows/overview.needs-attention.json",
  usedBy: ["/workflows/overview"],
});

export const templates = defineEndpoint<ActionResult, ActionRequest>({
  id: "workflows.templates",
  method: "POST",
  path: "/admin/v1/workflows/overview/actions/templates",
  layer: "weave",
  kind: "action",
  summary: '"Templates" on Workflows › Overview.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/workflows/overview"],
});

export const createWorkflow = defineEndpoint<ActionResult, ActionRequest>({
  id: "workflows.createWorkflow",
  method: "POST",
  path: "/admin/v1/workflows/overview/actions/new-workflow",
  layer: "weave",
  kind: "action",
  summary: '"New workflow" on Workflows › Overview.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/workflows/overview"],
});

export const listAll = defineEndpoint<ListResponse<AllRow>>({
  id: "workflows.listAll",
  method: "GET",
  path: "/admin/v1/workflows/all",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "All workflows" table on Workflows › All workflows.',
  response: "ListResponse<AllRow>",
  mock: "workflows/all.list.json",
  usedBy: ["/workflows/all"],
});

export const createWorkflow2 = defineEndpoint<ActionResult, ActionRequest>({
  id: "workflows.createWorkflow2",
  method: "POST",
  path: "/admin/v1/workflows/all/actions/new-workflow",
  layer: "weave",
  kind: "action",
  summary: '"New workflow" on Workflows › All workflows.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/workflows/all"],
});

export const createWorkflow3 = defineEndpoint<ActionResult, ActionRequest>({
  id: "workflows.createWorkflow3",
  method: "POST",
  path: "/admin/v1/workflows/templates/actions/new-workflow",
  layer: "weave",
  kind: "action",
  summary: '"New workflow" on Workflows › Templates.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/workflows/templates"],
});

export const useTemplate = defineEndpoint<ActionResult, ActionRequest>({
  id: "workflows.useTemplate",
  method: "POST",
  path: "/admin/v1/workflows/templates/actions/use-template",
  layer: "weave",
  kind: "action",
  summary: '"Use template" on Workflows › Templates.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/workflows/templates"],
});

export const listRuns = defineEndpoint<ListResponse<RunsRow>>({
  id: "workflows.listRuns",
  method: "GET",
  path: "/admin/v1/workflows/runs",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "Runs" table on Workflows › Runs.',
  response: "ListResponse<RunsRow>",
  mock: "workflows/runs.list.json",
  usedBy: ["/workflows/runs"],
});

export const getTasksSummary = defineEndpoint<TasksSummary>({
  id: "workflows.getTasksSummary",
  method: "GET",
  path: "/admin/v1/workflows/tasks/summary",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Workflows › Tasks with people.",
  response: "TasksSummary",
  mock: "workflows/tasks.summary.json",
  usedBy: ["/workflows/tasks"],
});

export const listTasks = defineEndpoint<ListResponse<TasksRow>>({
  id: "workflows.listTasks",
  method: "GET",
  path: "/admin/v1/workflows/tasks",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "Tasks with people" table on Workflows › Tasks with people.',
  response: "ListResponse<TasksRow>",
  mock: "workflows/tasks.list.json",
  usedBy: ["/workflows/tasks"],
});

export const remind = defineEndpoint<ActionResult, ActionRequest>({
  id: "workflows.remind",
  method: "POST",
  path: "/admin/v1/workflows/tasks/actions/remind",
  layer: "weave",
  kind: "action",
  summary: '"Remind all" on Workflows › Tasks with people.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/workflows/tasks"],
});

export const remindTask = defineEndpoint<ActionResult, ActionRequest, { id: string }>({
  id: "workflows.remindTask",
  method: "POST",
  path: "/admin/v1/workflows/tasks/{id}/actions/remind",
  layer: "weave",
  kind: "action",
  summary: '"Remind" on Workflows › Tasks with people (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["id"],
  usedBy: ["/workflows/tasks"],
});

export const reassignTask = defineEndpoint<ActionResult, ActionRequest, { id: string }>({
  id: "workflows.reassignTask",
  method: "POST",
  path: "/admin/v1/workflows/tasks/{id}/actions/reassign",
  layer: "weave",
  kind: "action",
  summary: '"Reassign" on Workflows › Tasks with people (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["id"],
  usedBy: ["/workflows/tasks"],
});

export const listForms = defineEndpoint<ListResponse<FormsRow>>({
  id: "workflows.listForms",
  method: "GET",
  path: "/admin/v1/workflows/forms",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "Start forms" table on Workflows › Start forms.',
  response: "ListResponse<FormsRow>",
  mock: "workflows/forms.list.json",
  usedBy: ["/workflows/forms"],
});

export const getWfrunOverview = defineEndpoint<WfrunOverviewView, undefined, { runId: string }>({
  id: "workflows.getWfrunOverview",
  method: "GET",
  path: "/admin/v1/workflow-runs/{runId}",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Workflow run › overview.",
  response: "WfrunOverviewView",
  pathParams: ["runId"],
  mock: "workflows/wfrun-overview.summary.json",
  usedBy: ["/wfrun/:id"],
});

export const getWorkflowOverview = defineEndpoint<WorkflowOverviewView, undefined, { workflowId: string }>({
  id: "workflows.getWorkflowOverview",
  method: "GET",
  path: "/admin/v1/workflows/{workflowId}",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Workflow › overview.",
  response: "WorkflowOverviewView",
  pathParams: ["workflowId"],
  mock: "workflows/workflow-overview.summary.json",
  usedBy: ["/workflow/:id"],
});

export const testRun = defineEndpoint<ActionResult, ActionRequest, { workflowId: string }>({
  id: "workflows.testRun",
  method: "POST",
  path: "/admin/v1/workflows/{workflowId}/actions/test-run",
  layer: "weave",
  kind: "action",
  summary: '"Test run" on Workflow › overview.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["workflowId"],
  usedBy: ["/workflow/:id"],
});

export const publish = defineEndpoint<ActionResult, ActionRequest, { workflowId: string }>({
  id: "workflows.publish",
  method: "POST",
  path: "/admin/v1/workflows/{workflowId}/actions/publish",
  layer: "weave",
  kind: "action",
  summary: '"Publish" on Workflow › overview.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["workflowId"],
  usedBy: ["/workflow/:id"],
});

export const getWorkflowBuilder = defineEndpoint<WorkflowBuilderView, undefined, { workflowId: string }>({
  id: "workflows.getWorkflowBuilder",
  method: "GET",
  path: "/admin/v1/workflows/{workflowId}/builder",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Workflow › builder.",
  response: "WorkflowBuilderView",
  pathParams: ["workflowId"],
  mock: "workflows/workflow-builder.summary.json",
  usedBy: ["/workflow/:id/builder"],
});

export const testRun2 = defineEndpoint<ActionResult, ActionRequest, { workflowId: string }>({
  id: "workflows.testRun2",
  method: "POST",
  path: "/admin/v1/workflows/{workflowId}/builder/actions/test-run",
  layer: "weave",
  kind: "action",
  summary: '"Test run" on Workflow › builder.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["workflowId"],
  usedBy: ["/workflow/:id/builder"],
});

export const publish2 = defineEndpoint<ActionResult, ActionRequest, { workflowId: string }>({
  id: "workflows.publish2",
  method: "POST",
  path: "/admin/v1/workflows/{workflowId}/builder/actions/publish",
  layer: "weave",
  kind: "action",
  summary: '"Publish" on Workflow › builder.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["workflowId"],
  usedBy: ["/workflow/:id/builder"],
});

export const getWorkflowRuns = defineEndpoint<WorkflowRunsView, undefined, { workflowId: string }>({
  id: "workflows.getWorkflowRuns",
  method: "GET",
  path: "/admin/v1/workflows/{workflowId}/runs",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Workflow › runs.",
  response: "WorkflowRunsView",
  pathParams: ["workflowId"],
  mock: "workflows/workflow-runs.summary.json",
  usedBy: ["/workflow/:id/runs"],
});

export const listWorkflowRuns = defineEndpoint<ListResponse<WorkflowRunsRow>, undefined, { workflowId: string }>({
  id: "workflows.listWorkflowRuns",
  method: "GET",
  path: "/admin/v1/workflows/{workflowId}/runs/runs",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "workflow-runs" table on Workflow › runs.',
  response: "ListResponse<WorkflowRunsRow>",
  pathParams: ["workflowId"],
  mock: "workflows/workflow-runs.runs.json",
  usedBy: ["/workflow/:id/runs"],
});

export const getWorkflowSettings = defineEndpoint<WorkflowSettingsView, undefined, { workflowId: string }>({
  id: "workflows.getWorkflowSettings",
  method: "GET",
  path: "/admin/v1/workflows/{workflowId}/settings",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Workflow › settings.",
  response: "WorkflowSettingsView",
  pathParams: ["workflowId"],
  mock: "workflows/workflow-settings.summary.json",
  usedBy: ["/workflow/:id/settings"],
});

export const updateWorkflowSettings = defineEndpoint<
  WorkflowSettingsSettings,
  Partial<WorkflowSettingsSettings>,
  { workflowId: string }
>({
  id: "workflows.updateWorkflowSettings",
  method: "PATCH",
  path: "/admin/v1/workflows/{workflowId}/settings/settings",
  layer: "weave",
  kind: "update",
  summary: "Change one or more settings on Workflow › settings. Send only the fields that changed.",
  response: "WorkflowSettingsSettings",
  request: "Partial<WorkflowSettingsSettings>",
  pathParams: ["workflowId"],
  mock: "workflows/workflow-settings.summary.json",
  usedBy: ["/workflow/:id/settings"],
});

export const change = defineEndpoint<ActionResult, ActionRequest, { workflowId: string }>({
  id: "workflows.change",
  method: "POST",
  path: "/admin/v1/workflows/{workflowId}/settings/actions/change",
  layer: "weave",
  kind: "action",
  summary: '"Change" on Workflow › settings.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["workflowId"],
  usedBy: ["/workflow/:id/settings"],
});

export const transfer = defineEndpoint<ActionResult, ActionRequest, { workflowId: string }>({
  id: "workflows.transfer",
  method: "POST",
  path: "/admin/v1/workflows/{workflowId}/settings/actions/transfer",
  layer: "weave",
  kind: "action",
  summary: '"Transfer" on Workflow › settings.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["workflowId"],
  usedBy: ["/workflow/:id/settings"],
});

export const getWorkflowVersions = defineEndpoint<WorkflowVersionsView, undefined, { workflowId: string }>({
  id: "workflows.getWorkflowVersions",
  method: "GET",
  path: "/admin/v1/workflows/{workflowId}/versions",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Workflow › versions.",
  response: "WorkflowVersionsView",
  pathParams: ["workflowId"],
  mock: "workflows/workflow-versions.summary.json",
  usedBy: ["/workflow/:id/versions"],
});

export const listWorkflowVersions = defineEndpoint<
  ListResponse<WorkflowVersionsRow>,
  undefined,
  { workflowId: string }
>({
  id: "workflows.listWorkflowVersions",
  method: "GET",
  path: "/admin/v1/workflows/{workflowId}/versions/versions",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "workflow-versions" table on Workflow › versions.',
  response: "ListResponse<WorkflowVersionsRow>",
  pathParams: ["workflowId"],
  mock: "workflows/workflow-versions.versions.json",
  usedBy: ["/workflow/:id/versions"],
});

export const restoreVersion = defineEndpoint<ActionResult, ActionRequest, { workflowId: string; id: string }>({
  id: "workflows.restoreVersion",
  method: "POST",
  path: "/admin/v1/workflows/{workflowId}/versions/versions/{id}/actions/restore",
  layer: "weave",
  kind: "action",
  summary: '"Restore" on Workflow › versions (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["workflowId", "id"],
  usedBy: ["/workflow/:id/versions"],
});
