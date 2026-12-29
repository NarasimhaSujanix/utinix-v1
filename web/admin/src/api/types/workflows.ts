// Request and response shapes for the Workflows endpoints (layer: weave): governed processes
// that mix people, connected systems, assistants and agents. Modelled on the utinix-admin mockup.
import type { ListResponse, Stat } from "./common";

export type WfStepType = "trigger" | "ai" | "agent" | "action" | "approval" | "human" | "cond" | "wait" | "notify";

/** One step on the canvas. Which fields are set depends on `t`; a condition holds two branches. */
export interface WfStep {
  id: string;
  t: WfStepType;
  name: string;
  /** trigger */
  kind?: string;
  detail?: string;
  /** ai */
  task?: string;
  asst?: string;
  out?: string;
  conf?: number;
  /** agent */
  agent?: string;
  /** action */
  sys?: string;
  op?: string;
  as?: string;
  /** approval and human */
  who?: string;
  sla?: string;
  second?: string;
  form?: string;
  /** cond */
  field?: string;
  val?: string;
  yes?: WfStep[];
  no?: WfStep[];
  /** wait */
  dur?: string;
  esc?: string;
  /** notify */
  ch?: string;
  to?: string;
}

export interface WorkflowRow {
  id: string;
  name: string;
  department: string;
  ownerId: string;
  owner: string;
  status: string;
  version: number;
  runs: number;
  onTime: number;
  avg: string;
  sla: string;
  starts: string;
  description: string;
  stepCount: number;
}

export interface WfRunRow {
  id: string;
  workflowId: string;
  workflow: string;
  started: string;
  startedBy: string;
  /** The step the run is at, or "Finished". */
  nowAt: string;
  due: string;
  status: string;
  note: string;
}

export interface WorkflowsOverview {
  stats: Stat[];
  attention: WfRunRow[];
  onTime: { label: string; value: string; pct: number }[];
  rules: string[];
}

export interface WorkflowsView extends ListResponse<WorkflowRow> {
  statuses: string[];
  departments: string[];
}

export interface WorkflowTemplate {
  index: number;
  name: string;
  department: string;
  description: string;
  steps: number;
}

/** Body of POST /admin/v1/workflows. `template` is an index from the templates list; -1 is blank. */
export interface WorkflowCreate {
  name: string;
  department: string;
  template: number;
}

export interface WfRunsView extends ListResponse<WfRunRow> {
  filters: string[];
}

export interface WfTask {
  id: string;
  runId: string;
  step: string;
  role: string;
  userId: string;
  userName: string;
  workflow: string;
  due: string;
  state: string;
}

export interface WfTasksView extends ListResponse<WfTask> {
  stats: Stat[];
}

/** Body of POST /admin/v1/workflow-tasks/{taskId}/actions/reassign. */
export interface WfReassign {
  assignee: string;
  reason: string;
}

export interface StartForm {
  index: number;
  name: string;
  workflowId: string;
  workflow: string;
  fields: string[];
  who: string;
  started: number;
  status: string;
}

export interface WfAgentOption {
  id: string;
  name: string;
  level: number;
  levelLabel: string;
  tools: string;
}

export interface WorkflowDetail extends WorkflowRow {
  steps: WfStep[];
  runList: WfRunRow[];
  versions: { version: number; published: string; by: string; change: string; running: boolean }[];
  publishChecks: { label: string; result: string }[];
  settings: { paused: boolean; workingDays: boolean; notifyOwner: boolean; retention: string; identity: string };
  /** Choices for the step inspector. */
  options: {
    triggers: string[];
    aiTasks: string[];
    assistants: string[];
    agents: WfAgentOption[];
    systems: string[];
    runsAs: string[];
    designations: string[];
    tests: string[];
    channels: string[];
  };
}

/** Body of POST /admin/v1/workflows/{workflowId}/steps. `at` is "root" or "<condition id>.yes|no". */
export interface WfStepAdd {
  at: string;
  index: number;
  type: WfStepType;
}

/** Body of PATCH /admin/v1/workflows/{workflowId}/steps/{stepId}. */
export type WfStepUpdate = Partial<Omit<WfStep, "id" | "t" | "yes" | "no">>;

/** Body of PATCH /admin/v1/workflows/{workflowId}. */
export interface WorkflowSettingsUpdate {
  paused?: boolean;
  workingDays?: boolean;
  notifyOwner?: boolean;
  retention?: string;
  sla?: string;
}

export interface WfTestResult {
  steps: { name: string; type: WfStepType; result: string }[];
  passed: boolean;
  summary: string;
}

/** Body of POST /admin/v1/workflows/{workflowId}/actions/transfer. */
export interface WfTransfer {
  ownerId: string;
}

export interface WfRunDetail extends WfRunRow {
  stats: Stat[];
  /** link: where the step's record is, e.g. its trace or agent run. */
  timeline: { name: string; type: string; state: "done" | "cur" | "bad" | "todo"; detail: string; link: { label: string; to: string } | null }[];
  taskId: string | null;
  canStop: boolean;
  canRemind: boolean;
  canRetry: boolean;
}
