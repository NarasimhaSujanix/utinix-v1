// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Request and response shapes for the Agents endpoints (layer: weave).
import type { Stat, BreakdownItem, KeyValue, ListItem } from "./common";

/** Everything Agents › Overview shows apart from its tables. */
export interface OverviewSummary {
  stats: Stat[];
  agentsAutonomyLevel: BreakdownItem[];
}

/** A row of the "Running now" table on Agents › Overview. */
export interface RunningNowRow {
  id: string;
  run: string;
  runLink: string;
  agent: string;
  currentStep: string;
  currentStepStatus?: string;
  progressPct: number;
}

/** A row of the "Agent registry" table on Agents › Agent registry. */
export interface RegistryRow {
  id: string;
  agent: string;
  agentNote: string;
  department: string;
  owner: string;
  autonomy: string;
  runs30d: string;
  cleanRuns: string;
  status: string;
  to: string;
}

/** A row of the "Runs & kill switch" table on Agents › Runs & kill switch. */
export interface RunsRow {
  id: string;
  run: string;
  runLink: string;
  agent: string;
  started: string;
  trigger: string;
  step: string;
  cost: string;
  status: string;
  to: string;
}

/** A row of the "Approvals" table on Agents › Approvals. */
export interface ApprovalsRow {
  id: string;
  run: string;
  runLink: string;
  agent: string;
  changeWaiting: string;
  system: string;
  mustApprove: string;
  waiting: string;
  waitingTrend?: "up" | "down";
}

/** Editable settings on Agents › Autonomy policy. */
export interface PolicySettings {
  steps: string;
  time: string;
  modelCost: string;
  recordsChanged: string;
}

/** Everything Agents › Autonomy policy shows apart from its tables. */
export interface PolicySummary {
  neverAllowedAnyLevel: ListItem[];
  settings: PolicySettings;
}

/** A row of the "Autonomy policy" table on Agents › Autonomy policy. */
export interface PolicyRow {
  id: string;
  level: string;
  agentMayDo: string;
  beforeAgentReaches: string;
}

/** A row of the "Highest level per department" table on Agents › Autonomy policy. */
export interface HighestLevelPerDepartmentRow {
  id: string;
  department: string;
  l1: boolean;
  l2: boolean;
  l3: boolean;
  l4: boolean;
}

/** A row of the "Tool permissions" table on Agents › Tool permissions. */
export interface ToolsRow {
  id: string;
  system: string;
  level1: string;
  level2: string;
  level3: string;
  level4: string;
}

/** A row of the "Agent audit" table on Agents › Agent audit. */
export interface AuditRow {
  id: string;
  time: string;
  run: string;
  runLink: string;
  agent: string;
  step: string;
  system: string;
  as: string;
  result: string;
}

/** Everything Agent run › overview shows apart from its tables. */
export interface AgentrunOverviewView {
  title?: string;
  subtitle?: string;
  stats?: Stat[];
}

/** A row of the "agentrun-overview" table on Agent run › overview. */
export interface AgentrunOverviewRow {
  id: string;
  name?: string;
  step?: string;
  system?: string;
  result?: string;
  time?: string;
  detail?: string;
}

/** Editable settings on Agent › overview. */
export interface AgentOverviewSettings {
  l1Suggest?: boolean;
  l2ApproveEachAction?: boolean;
  l3ApprovePlan?: boolean;
  l4ScheduledWithinLimits?: boolean;
}

/** Everything Agent › overview shows apart from its tables. */
export interface AgentOverviewView {
  title?: string;
  subtitle?: string;
  items?: ListItem[];
  text?: string;
  releaseCheck?: BreakdownItem[];
  text2?: string;
  last30DaysDetails?: KeyValue[];
  settings?: AgentOverviewSettings;
}

/** A row of the "Recent runs" table on Agent › overview. */
export interface AgentRecentRunsRow {
  id: string;
  run?: string;
  runLink?: string;
  started?: string;
  step?: string;
  status?: string;
}
