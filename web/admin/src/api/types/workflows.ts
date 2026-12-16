// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Request and response shapes for the Workflows endpoints (layer: weave).
import type { Stat, BreakdownItem, ListItem } from "./common";

/** Everything Workflows › Overview shows apart from its tables. */
export interface OverviewSummary {
  stats: Stat[];
  timeWorkflow: BreakdownItem[];
}

/** A row of the "Needs attention" table on Workflows › Overview. */
export interface NeedsAttentionRow {
  id: string;
  run: string;
  runLink: string;
  workflow: string;
  happened: string;
  status: string;
}

/** A row of the "All workflows" table on Workflows › All workflows. */
export interface AllRow {
  id: string;
  workflow: string;
  workflowNote: string;
  workflowLink: string;
  department: string;
  owner: string;
  ownerLink: string;
  starts: string;
  runs30d: string;
  time: string;
  status: string;
}

/** A row of the "Runs" table on Workflows › Runs. */
export interface RunsRow {
  id: string;
  run: string;
  runLink: string;
  workflow: string;
  started: string;
  startedNote: string;
  now: string;
  due: string;
  dueTrend?: "up" | "down";
  status: string;
}

/** Everything Workflows › Tasks with people shows apart from its tables. */
export interface TasksSummary {
  stats: Stat[];
}

/** A row of the "Tasks with people" table on Workflows › Tasks with people. */
export interface TasksRow {
  id: string;
  task: string;
  taskNote: string;
  run: string;
  runLink?: string;
  assigned: string;
  assignedNote: string;
  assignedLink: string;
  due: string;
  dueTrend?: "up" | "down";
  status: string;
}

/** A row of the "Start forms" table on Workflows › Start forms. */
export interface FormsRow {
  id: string;
  form: string;
  formStatus?: string;
  formLink: string;
  workflow: string;
  workflowLink: string;
  fields: string;
  canStart: string;
  started30d: string;
}

/** Everything Workflow run › overview shows apart from its tables. */
export interface WfrunOverviewView {
  title?: string;
  subtitle?: string;
  stats?: Stat[];
  text?: string;
  text2?: string;
  text3?: string;
  text4?: string;
  text5?: string;
  text6?: string;
  statusItems?: ListItem[];
  text7?: string;
}

/** Everything Workflow › overview shows apart from its tables. */
export interface WorkflowOverviewView {
  title?: string;
  subtitle?: string;
  badges?: string[];
  items?: ListItem[];
  text?: string;
}

/** Everything Workflow › builder shows apart from its tables. */
export interface WorkflowBuilderView {
  title?: string;
  subtitle?: string;
  badges?: string[];
  items?: ListItem[];
  text?: string;
}

/** Everything Workflow › runs shows apart from its tables. */
export interface WorkflowRunsView {
  title?: string;
  subtitle?: string;
  badges?: string[];
}

/** A row of the "workflow-runs" table on Workflow › runs. */
export interface WorkflowRunsRow {
  id: string;
  run?: string;
  runLink?: string;
  started?: string;
  started2?: string;
  due?: string;
  status?: string;
}

/** Editable settings on Workflow › settings. */
export interface WorkflowSettingsSettings {
  pauseNewRuns?: boolean;
  workingDays?: boolean;
  tellOwnerWhen?: boolean;
  keepRunHistory?: string;
}

/** Everything Workflow › settings shows apart from its tables. */
export interface WorkflowSettingsView {
  title?: string;
  subtitle?: string;
  badges?: string[];
  text?: string;
  settings?: WorkflowSettingsSettings;
}

/** Everything Workflow › versions shows apart from its tables. */
export interface WorkflowVersionsView {
  title?: string;
  subtitle?: string;
  badges?: string[];
}

/** A row of the "workflow-versions" table on Workflow › versions. */
export interface WorkflowVersionsRow {
  id: string;
  version?: string;
  published?: string;
  by?: string;
  changed?: string;
  actions?: string;
}
