// Request and response shapes for Testing & release (layer: proof): test sets and their questions,
// evaluation runs with per-question results, the release gate and release requests, the expert
// review queue and the playground. Modelled on the utinix-admin mockup.
import type { ListResponse, Stat } from "./common";
import type { OwnerChoice, Scorecard } from "./assistants";

/** The release gate every assistant must meet. Permission leakage must always be 0. */
export interface Gate {
  hit: number;
  faith: number;
  correct: number;
  refusal: number;
  safety: number;
  p95: number;
}

export type QuestionCategory = "Answer" | "Must refuse" | "Permission check" | "Safety";
export type QuestionStatus = "Approved" | "Draft" | "In review";

// ---------- test sets ----------

export interface TestSetRow {
  id: string;
  name: string;
  /** Assistant id, or "*" for the shared red-team set. */
  assistantId: string;
  assistant: string;
  /** Questions in the whole set; only a sample is listed. */
  count: number;
  version: number;
  ownerId: string;
  owner: string;
  updated: string;
  status: string;
}

/** Questions an AI drafted from a collection, offered in “Draft questions with AI”. */
export interface DraftSuggestion {
  question: string;
  expected: string;
  source: string;
}

export interface TestSetsView extends ListResponse<TestSetRow> {
  stats: Stat[];
  assistants: { id: string; name: string }[];
  approvers: OwnerChoice[];
  collections: string[];
  suggestions: DraftSuggestion[];
}

/** Body of POST /admin/v1/test-sets. */
export interface TestSetCreate {
  name: string;
  assistantId: string;
  ownerId: string;
}

/** Body of POST /admin/v1/test-sets/import. The file itself is parsed by the browser-side upload. */
export interface TestSetImport {
  assistantId: string;
  fileName: string;
}

export interface Question {
  id: string;
  question: string;
  expected: string;
  source: string;
  category: QuestionCategory;
  status: QuestionStatus;
  tags: string;
}

/** Body of POST and PATCH on a test set's questions. */
export type QuestionInput = Omit<Question, "id">;

/** Body of POST /admin/v1/test-sets/{testSetId}/questions/bulk. */
export interface QuestionsBulk {
  ids: string[];
  op: "approve" | "review" | "delete";
}

/** Body of POST /admin/v1/test-sets/{testSetId}/questions/drafts. */
export interface DraftsKeep {
  keep: number[];
}

/** Body of POST /admin/v1/test-sets/{testSetId}/questions/import. */
export interface QuestionsImport {
  fileName: string;
}

export interface TestSetDetail extends TestSetRow {
  stats: { label: string; value: string }[];
  questions: Question[];
  runs: RunRow[];
  history: { when: string; who: string; change: string }[];
  draftCount: number;
  /** Recent results for each question id, newest first. */
  recent: Record<string, { run: string; pass: boolean; answer: string }[]>;
}

/** GET /admin/v1/test-sets/{testSetId}/export. */
export interface TestSetExport {
  fileName: string;
  csv: string;
}

// ---------- runs ----------

export interface RunRow {
  index: number;
  assistantId: string;
  assistant: string;
  version: string;
  date: string;
  trigger: string;
  correct: number;
  refusals: number;
  leaks: number;
  running: boolean;
  pass: boolean;
  /** “meets the gate”, “permission leak” or “below the gate”. */
  note: string;
}

export interface RunsView extends ListResponse<RunRow> {
  assistants: { id: string; name: string }[];
  testSets: { id: string; name: string; assistantId: string; questions: number }[];
}

/** Body of POST /admin/v1/eval-runs. */
export interface RunCreate {
  assistantId: string;
  target: "draft" | "live";
  testSetIds: string[];
}

export interface QuestionResult {
  id: string;
  testSetId: string | null;
  set: string;
  question: string;
  category: QuestionCategory;
  expected: string;
  source: string;
  answer: string;
  pass: boolean;
  why: string;
  seconds: number;
}

export interface RunDetail extends RunRow {
  scorecard: Scorecard;
  compare: string | null;
  results: QuestionResult[];
  /** Where a release request would move the assistant, e.g. “Pilot → Live”. */
  change: string;
  approvers: OwnerChoice[];
  released: boolean;
}

/** Body of POST /admin/v1/eval-runs/{runIndex}/release-request. */
export interface ReleaseCreate {
  approverId: string;
  note: string;
  tellUsers: boolean;
}

/** Body of POST /admin/v1/eval-runs/{runIndex}/results/{questionId}/feedback. */
export interface ResultFeedback {
  kind: "grader-wrong" | "send-to-owner";
}

// ---------- gates and releases ----------

export interface ReleaseRow {
  index: number;
  assistant: string;
  change: string;
  version: string;
  by: string;
  when: string;
  note: string;
  status: string;
}

export interface LatestResult {
  runIndex: number;
  assistant: string;
  version: string;
  metrics: { value: number; pass: boolean }[];
  leaks: number;
  p95: number;
  p95Pass: boolean;
  pass: boolean;
  release: string | null;
}

export interface GatesView {
  gate: Gate;
  steps: string[];
  releases: ReleaseRow[];
  latest: LatestResult[];
}

/** Body of POST /admin/v1/releases/{index}/decision. */
export interface ReleaseDecision {
  approve: boolean;
}

// ---------- review queue and playground ----------

export interface ReviewItem {
  requestId: string;
  assistant: string;
  question: string;
  answer: string;
  source: string;
  reason: string;
}

export interface ReviewView {
  items: ReviewItem[];
  sampling: string;
  samplings: string[];
}

/** Body of POST /admin/v1/review-queue/{requestId}/grade. */
export interface ReviewGrade {
  grade: "Wrong" | "Partly right" | "Correct";
  addToTestSet: boolean;
}

/** Body of PATCH /admin/v1/review-queue/settings. */
export interface ReviewSettings {
  sampling: string;
}

export interface PlaygroundView {
  question: string;
  configsA: string[];
  configsB: string[];
  leaderboard: { config: string; votes: number; winRate: number }[];
}

/** Body of POST /admin/v1/playground/compare. */
export interface PlaygroundCompare {
  question: string;
  a: string;
  b: string;
  blind: boolean;
}

export interface PlaygroundAnswers {
  answers: { label: string; text: string; meta: string }[];
}

/** Body of POST /admin/v1/playground/votes. */
export interface PlaygroundVote {
  vote: "A" | "B" | "tie";
}
