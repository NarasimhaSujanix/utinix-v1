// Request and response shapes for the Guardrails endpoints (layer: shield).
// Modelled on the utinix-admin mockup; owned by hand. Names and numbers are illustrative.
import type { BreakdownItem, MaturityLevel, Stat } from "./common";

export type CheckStage = "input" | "retrieval" | "dialog" | "tool" | "output";
export type GuardDecision = "Pass" | "Redact" | "Retry" | "Block";

/** One guardrail on the path of every request. `pending` is a change waiting for sign-off. */
export interface CheckRow {
  id: string;
  stage: CheckStage;
  name: string;
  catches: string;
  onFailure: string;
  mode: "Enforce" | "Monitor";
  last24h: number;
  rule: string;
  tests: number;
  pending: string | null;
}

export interface ChecksView {
  items: CheckRow[];
  failureOptions: string[];
  languages: string[];
}

/** A proposed change to a check. It goes to Proof, then to a second admin (four eyes). */
export interface CheckChange {
  mode: "Enforce" | "Monitor";
  onFailure: string;
  sensitivity: number;
  languages: string[];
}

export interface PolicyChangeRow {
  id: string;
  when: string;
  what: string;
  change: string;
  by: string;
  status: "Waiting for sign-off" | "Approved" | "Rejected";
}

export interface DecisionRow {
  id: string;
  time: string;
  request: string;
  assistant: string;
  askedFrom: string;
  check: string;
  decision: GuardDecision;
  reason: string;
  rule: string;
}

export interface GuardrailsOverview {
  stats: Stat[];
  stages: { stage: CheckStage; label: string; note: string; checks: { name: string; mode: "Enforce" | "Monitor"; last24h: number }[] }[];
  latest: DecisionRow[];
  today: BreakdownItem[];
}

export interface DecisionsView {
  items: DecisionRow[];
  counts: Record<"All" | GuardDecision, number>;
}

export interface DecisionDetail {
  decision: DecisionRow;
  checks: { stage: CheckStage; name: string; decision: GuardDecision }[];
}

export interface PiiRow {
  id: string;
  identifier: string;
  detection: string;
  inPrompts: string;
  inAnswers: string;
  inLogs: string;
  example: string;
  custom: boolean;
}

export interface PiiMaskRequest {
  text: string;
}

export interface PiiMaskResult {
  masked: string;
  found: { identifier: string; count: number }[];
}

export interface PiiPatternCreate {
  name: string;
  pattern: string;
  inPrompts: string;
  inAnswers: string;
  inLogs: string;
}

export interface TopicRail {
  id: string;
  assistant: string;
  allowed: string[];
  blocked: string[];
  refusal: string;
  pending: boolean;
}

export interface TopicRailUpdate {
  allowed: string[];
  blocked: string[];
  refusal: string;
}

export interface AssistantPolicyRow {
  id: string;
  assistant: string;
  version: string;
  reviewedBy: string;
  lastChange: string;
  redTeam: string;
  status: "Approved" | "In review";
  changedBy: string;
}

export interface PolicyFile {
  row: AssistantPolicyRow;
  file: string;
  removed: string;
  added: string;
  canApprove: boolean;
  approveNote: string;
}

export interface RedteamSuite {
  id: string;
  name: string;
  owasp: string;
  questions: number;
  stopped: number;
  lastRun: string;
  running: boolean;
}

export interface RedteamView {
  stats: Stat[];
  suites: RedteamSuite[];
  failures: { area: string; what: string; fix: string }[];
}

export interface RedteamRun {
  suiteId?: string;
}

export interface RedteamQuestions {
  suiteId: string;
  questions: string[];
  expected: "Block" | "Refuse politely" | "Redact";
}

export interface MaturityView {
  levels: MaturityLevel[];
  answers: { text: string; on: boolean }[];
  indicative: string;
  next: string[];
}

export interface MaturityAnswer {
  index: number;
  on: boolean;
}
