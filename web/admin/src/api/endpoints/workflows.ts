// Workflows endpoints (layer: weave). Modelled on the utinix-admin mockup; owned by hand.
import { defineEndpoint } from "../endpoint";
import type { ActionRequest, ActionResult, ListResponse } from "../types/common";
import type {
  StartForm,
  WfReassign,
  WfRunDetail,
  WfRunsView,
  WfStep,
  WfStepAdd,
  WfStepUpdate,
  WfTasksView,
  WfTestResult,
  WfTransfer,
  WorkflowCreate,
  WorkflowDetail,
  WorkflowRow,
  WorkflowSettingsUpdate,
  WorkflowTemplate,
  WorkflowsOverview,
  WorkflowsView,
} from "../types/workflows";

export const getWorkflowsOverview = defineEndpoint<WorkflowsOverview>({
  id: "workflows.getWorkflowsOverview",
  method: "GET",
  path: "/admin/v1/workflows/overview",
  layer: "weave",
  kind: "get",
  summary: "Live workflows, runs, on-time share, tasks waiting on people, and runs that need attention.",
  response: "WorkflowsOverview",
  usedBy: ["/workflows/overview"],
});

export const listWorkflows = defineEndpoint<WorkflowsView>({
  id: "workflows.listWorkflows",
  method: "GET",
  path: "/admin/v1/workflows",
  layer: "weave",
  kind: "list",
  summary: "Every workflow, its owner, where it starts, runs and on-time share.",
  response: "WorkflowsView",
  usedBy: ["/workflows/all"],
});

export const createWorkflow = defineEndpoint<WorkflowRow, WorkflowCreate>({
  id: "workflows.createWorkflow",
  method: "POST",
  path: "/admin/v1/workflows",
  layer: "weave",
  kind: "action",
  summary: "Create a draft workflow, blank or from a template.",
  response: "WorkflowRow",
  request: "WorkflowCreate",
  usedBy: ["/workflows/all", "/workflows/templates"],
});

export const listWorkflowTemplates = defineEndpoint<ListResponse<WorkflowTemplate>>({
  id: "workflows.listWorkflowTemplates",
  method: "GET",
  path: "/admin/v1/workflow-templates",
  layer: "weave",
  kind: "list",
  summary: "Ready-made workflows for utility work.",
  response: "ListResponse<WorkflowTemplate>",
  usedBy: ["/workflows/templates"],
});

export const getWorkflow = defineEndpoint<WorkflowDetail, undefined, { workflowId: string }>({
  id: "workflows.getWorkflow",
  method: "GET",
  path: "/admin/v1/workflows/{workflowId}",
  layer: "weave",
  kind: "get",
  summary: "One workflow: its steps, runs, settings, versions and publish checks.",
  response: "WorkflowDetail",
  pathParams: ["workflowId"],
  usedBy: ["/workflow/:id"],
});

export const updateWorkflow = defineEndpoint<ActionResult, WorkflowSettingsUpdate, { workflowId: string }>({
  id: "workflows.updateWorkflow",
  method: "PATCH",
  path: "/admin/v1/workflows/{workflowId}",
  layer: "weave",
  kind: "update",
  summary: "Change a workflow's settings: pause new runs, working days, owner alerts, retention, overall deadline.",
  response: "ActionResult",
  request: "WorkflowSettingsUpdate",
  pathParams: ["workflowId"],
  usedBy: ["/workflow/:id/settings"],
});

export const addWorkflowStep = defineEndpoint<WfStep, WfStepAdd, { workflowId: string }>({
  id: "workflows.addWorkflowStep",
  method: "POST",
  path: "/admin/v1/workflows/{workflowId}/steps",
  layer: "weave",
  kind: "action",
  summary: "Add a step to the draft at a place on the canvas.",
  response: "WfStep",
  request: "WfStepAdd",
  pathParams: ["workflowId"],
  usedBy: ["/workflow/:id/builder"],
});

export const updateWorkflowStep = defineEndpoint<ActionResult, WfStepUpdate, { workflowId: string; stepId: string }>({
  id: "workflows.updateWorkflowStep",
  method: "PATCH",
  path: "/admin/v1/workflows/{workflowId}/steps/{stepId}",
  layer: "weave",
  kind: "update",
  summary: "Change one step of the draft.",
  response: "ActionResult",
  request: "WfStepUpdate",
  pathParams: ["workflowId", "stepId"],
  usedBy: ["/workflow/:id/builder"],
});

export const deleteWorkflowStep = defineEndpoint<ActionResult, undefined, { workflowId: string; stepId: string }>({
  id: "workflows.deleteWorkflowStep",
  method: "DELETE",
  path: "/admin/v1/workflows/{workflowId}/steps/{stepId}",
  layer: "weave",
  kind: "action",
  summary: "Delete a step from the draft; a condition takes both branches with it.",
  response: "ActionResult",
  pathParams: ["workflowId", "stepId"],
  usedBy: ["/workflow/:id/builder"],
});

export const testWorkflow = defineEndpoint<WfTestResult, ActionRequest, { workflowId: string }>({
  id: "workflows.testWorkflow",
  method: "POST",
  path: "/admin/v1/workflows/{workflowId}/actions/test",
  layer: "weave",
  kind: "action",
  summary: "Run the draft with sample data. Nothing is sent and no system is changed.",
  response: "WfTestResult",
  request: "ActionRequest",
  pathParams: ["workflowId"],
  usedBy: ["/workflow/:id/builder"],
});

export const publishWorkflow = defineEndpoint<ActionResult, ActionRequest, { workflowId: string }>({
  id: "workflows.publishWorkflow",
  method: "POST",
  path: "/admin/v1/workflows/{workflowId}/actions/publish",
  layer: "weave",
  kind: "action",
  summary: "Send the draft for department sign-off; it goes live when approved.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["workflowId"],
  usedBy: ["/workflow/:id/builder"],
});

export const restoreWorkflowVersion = defineEndpoint<ActionResult, ActionRequest, { workflowId: string; version: string }>({
  id: "workflows.restoreWorkflowVersion",
  method: "POST",
  path: "/admin/v1/workflows/{workflowId}/versions/{version}/actions/restore",
  layer: "weave",
  kind: "action",
  summary: "Restore an earlier version as a draft.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["workflowId", "version"],
  usedBy: ["/workflow/:id/versions"],
});

export const transferWorkflow = defineEndpoint<ActionResult, WfTransfer, { workflowId: string }>({
  id: "workflows.transferWorkflow",
  method: "POST",
  path: "/admin/v1/workflows/{workflowId}/actions/transfer",
  layer: "weave",
  kind: "action",
  summary: "Send an ownership transfer for approval.",
  response: "ActionResult",
  request: "WfTransfer",
  pathParams: ["workflowId"],
  usedBy: ["/workflow/:id/settings"],
});

export const listWorkflowRuns = defineEndpoint<WfRunsView>({
  id: "workflows.listWorkflowRuns",
  method: "GET",
  path: "/admin/v1/workflow-runs",
  layer: "weave",
  kind: "list",
  summary: "Every workflow run, where it is now and whether it will finish on time.",
  response: "WfRunsView",
  usedBy: ["/workflows/runs"],
});

export const getWorkflowRun = defineEndpoint<WfRunDetail, undefined, { runId: string }>({
  id: "workflows.getWorkflowRun",
  method: "GET",
  path: "/admin/v1/workflow-runs/{runId}",
  layer: "weave",
  kind: "get",
  summary: "One run as a timeline of the steps on its path.",
  response: "WfRunDetail",
  pathParams: ["runId"],
  usedBy: ["/wfrun/:id"],
});

export const stopWorkflowRun = defineEndpoint<ActionResult, ActionRequest, { runId: string }>({
  id: "workflows.stopWorkflowRun",
  method: "POST",
  path: "/admin/v1/workflow-runs/{runId}/actions/stop",
  layer: "weave",
  kind: "action",
  summary: "Stop a run. Open tasks are cancelled and their people told.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["runId"],
  usedBy: ["/wfrun/:id"],
});

export const remindWorkflowRun = defineEndpoint<ActionResult, ActionRequest, { runId: string }>({
  id: "workflows.remindWorkflowRun",
  method: "POST",
  path: "/admin/v1/workflow-runs/{runId}/actions/remind",
  layer: "weave",
  kind: "action",
  summary: "Remind whoever the run is waiting on.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["runId"],
  usedBy: ["/wfrun/:id"],
});

export const retryWorkflowRun = defineEndpoint<ActionResult, ActionRequest, { runId: string }>({
  id: "workflows.retryWorkflowRun",
  method: "POST",
  path: "/admin/v1/workflow-runs/{runId}/actions/retry",
  layer: "weave",
  kind: "action",
  summary: "Retry the failed step of a run.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["runId"],
  usedBy: ["/wfrun/:id"],
});

export const listWorkflowTasks = defineEndpoint<WfTasksView>({
  id: "workflows.listWorkflowTasks",
  method: "GET",
  path: "/admin/v1/workflow-tasks",
  layer: "weave",
  kind: "list",
  summary: "Steps waiting on an officer: approvals, inspections and reviews.",
  response: "WfTasksView",
  usedBy: ["/workflows/tasks"],
});

export const remindWorkflowTasks = defineEndpoint<ActionResult, ActionRequest>({
  id: "workflows.remindWorkflowTasks",
  method: "POST",
  path: "/admin/v1/workflow-tasks/actions/remind",
  layer: "weave",
  kind: "action",
  summary: "Remind everyone with an open task.",
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/workflows/tasks"],
});

export const remindWorkflowTask = defineEndpoint<ActionResult, ActionRequest, { taskId: string }>({
  id: "workflows.remindWorkflowTask",
  method: "POST",
  path: "/admin/v1/workflow-tasks/{taskId}/actions/remind",
  layer: "weave",
  kind: "action",
  summary: "Remind the person a task is assigned to.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["taskId"],
  usedBy: ["/workflows/tasks"],
});

export const reassignWorkflowTask = defineEndpoint<ActionResult, WfReassign, { taskId: string }>({
  id: "workflows.reassignWorkflowTask",
  method: "POST",
  path: "/admin/v1/workflow-tasks/{taskId}/actions/reassign",
  layer: "weave",
  kind: "action",
  summary: "Give a task to someone else with the same designation or above.",
  response: "ActionResult",
  request: "WfReassign",
  pathParams: ["taskId"],
  usedBy: ["/workflows/tasks", "/wfrun/:id"],
});

export const listStartForms = defineEndpoint<ListResponse<StartForm>>({
  id: "workflows.listStartForms",
  method: "GET",
  path: "/admin/v1/workflow-forms",
  layer: "weave",
  kind: "list",
  summary: "Forms staff use in the workspace and mobile app to start a workflow.",
  response: "ListResponse<StartForm>",
  usedBy: ["/workflows/forms"],
});

