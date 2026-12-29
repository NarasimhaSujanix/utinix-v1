// Request and response shapes for the Agents endpoints (layer: weave, with relay for tool
// permissions): the registry, autonomy policy, runs and the kill switch, approvals and audit.
// Modelled on the utinix-admin mockup.
import type { ListResponse, Stat } from "./common";

/** 1 Suggest · 2 Approve each action · 3 Approve the plan · 4 Scheduled, within limits. */
export type AutonomyLevel = 1 | 2 | 3 | 4;

export interface AgentRow {
  id: string;
  name: string;
  department: string;
  ownerId: string;
  owner: string;
  level: AutonomyLevel;
  levelLabel: string;
  trigger: string;
  status: string;
  runs: number;
  /** Runs that finished within limits, percent; 0 when never run. */
  clean: number;
  cost: number;
  tools: string;
}

export interface AgentRunRow {
  id: string;
  agentId: string;
  agent: string;
  started: string;
  trigger: string;
  step: string;
  progress: number;
  status: string;
  cost: number;
}

export interface AgentsOverview {
  stats: Stat[];
  running: AgentRunRow[];
  levels: { label: string; pct: number; count: string }[];
  stopped: AgentRunRow[];
  rules: string[];
  departments: string[];
}

export interface AgentsView extends ListResponse<AgentRow> {
  statuses: string[];
}

export interface AgentDetail extends AgentRow {
  /** The highest level this agent's department allows. */
  maxLevel: AutonomyLevel;
  levels: { level: AutonomyLevel; label: string }[];
  checks: { label: string; pct: number }[];
  recent: AgentRunRow[];
  runsAs: string;
  blockedReason: string | null;
}

/** Body of POST /admin/v1/agents/{agentId}/actions. */
export interface AgentAction {
  action: "approve" | "send-back" | "pause" | "resume" | "stop-runs" | "explain" | "set-level";
  level?: AutonomyLevel;
}

export interface AgentPolicyView {
  levels: { level: AutonomyLevel; label: string; may: string; before: string }[];
  departments: { department: string; max: AutonomyLevel }[];
  limits: { steps: number; minutes: number; cost: number; secondApprover: number };
  never: string[];
}

/** Body of PATCH /admin/v1/agents/policy. */
export interface AgentPolicyUpdate {
  departments?: Record<string, number>;
  limits?: Partial<AgentPolicyView["limits"]>;
}

export interface AgentRunsView extends ListResponse<AgentRunRow> {
  departments: string[];
}

export interface AgentRunDetail extends AgentRunRow {
  runsAs: string;
  active: boolean;
  stats: Stat[];
  steps: { step: string; system: string; result: string; time: string; detail: string }[];
}

/** Body of POST /admin/v1/agents/actions/stop-department. */
export interface StopDepartment {
  department: string;
}

/** Body of POST /admin/v1/agents/actions/stop-all. Needs a second security admin. */
export interface StopAll {
  reason: string;
}

export interface AgentApproval {
  runId: string;
  agent: string;
  change: string;
  system: string;
  approvers: string;
  waiting: string;
  overdue: boolean;
}

export interface AgentAuditRow {
  time: string;
  runId: string;
  agent: string;
  step: string;
  system: string;
  as: string;
  result: string;
}
