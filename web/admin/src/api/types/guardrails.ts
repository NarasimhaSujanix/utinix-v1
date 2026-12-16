// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Request and response shapes for the Guardrails endpoints (layer: shield).
import type { Stat, BreakdownItem, ListItem, MaturityLevel } from "./common";

/** Everything Guardrails › Overview shows apart from its tables. */
export interface OverviewSummary {
  stats: Stat[];
  inputChecksBadge: string;
  inputChecksItems: ListItem[];
  passageScanBadge: string;
  passageScanItems: ListItem[];
  dialogRailsBadge: string;
  dialogRailsItems: ListItem[];
  toolChecksBadge: string;
  toolChecksItems: ListItem[];
  outputChecksBadge: string;
  outputChecksItems: ListItem[];
  decisionsToday: BreakdownItem[];
}

/** A row of the "Latest decisions" table on Guardrails › Overview. */
export interface LatestDecisionsRow {
  id: string;
  time: string;
  request: string;
  assistant: string;
  asked: string;
  check: string;
  decision: string;
  reason: string;
}

/** A row of the "Checks" table on Guardrails › Checks. */
export interface ChecksRow {
  id: string;
  check: string;
  where: string;
  catches: string;
  failure: string;
  mode: string;
  n24H: string;
  rule: string;
}

/** A row of the "Personal data" table on Guardrails › Personal data. */
export interface PiiRow {
  id: string;
  identifier: string;
  howDetected: string;
  prompts: string;
  answers: string;
  logs: string;
  exampleAfterMasking: string;
}

/** Everything Guardrails › Topic rails shows apart from its tables. */
export interface TopicsSummary {
  hrPolicyAssistantItems: ListItem[];
  hrPolicyAssistantItems2: ListItem[];
  billExplainerItems: ListItem[];
  billExplainerItems2: ListItem[];
  safetySopSearchItems: ListItem[];
  safetySopSearchItems2: ListItem[];
  codeAssistantItems: ListItem[];
  codeAssistantItems2: ListItem[];
}

/** Editable settings on Guardrails › Decision log. */
export interface DecisionsSettings {
  passRedactRetryBlock: string;
}

/** Everything Guardrails › Decision log shows apart from its tables. */
export interface DecisionsSummary {
  settings: DecisionsSettings;
}

/** A row of the "Decision log" table on Guardrails › Decision log. */
export interface DecisionsRow {
  id: string;
  time: string;
  request: string;
  assistant: string;
  asked: string;
  check: string;
  decision: string;
  reason: string;
}

/** A row of the "Assistant policies" table on Guardrails › Assistant policies. */
export interface PoliciesRow {
  id: string;
  assistant: string;
  policyVersion: string;
  reviewed: string;
  lastChange: string;
  redTeam: string;
  status: string;
}

/** Everything Guardrails › Red-team tests shows apart from its tables. */
export interface RedteamSummary {
  stats: Stat[];
  recentFailuresFixItems: ListItem[];
}

/** A row of the "Red-team tests" table on Guardrails › Red-team tests. */
export interface RedteamRow {
  id: string;
  suite: string;
  owaspLlm: string;
  questions: string;
  stopped: string;
  stoppedPct: number;
  lastRun: string;
}

/** Editable settings on Guardrails › Maturity. */
export interface MaturitySettings {
  everyRequestPassesInput: boolean;
  indianIdentifiersMaskedPrompts: boolean;
  toolsRunSignedPerson: boolean;
  everyDecisionLoggedRule: boolean;
  redTeamSuitesRun: boolean;
  driftNewThreatsFeed: boolean;
}

/** Everything Guardrails › Maturity shows apart from its tables. */
export interface MaturitySummary {
  maturityLevels: MaturityLevel[];
  settings: MaturitySettings;
}
