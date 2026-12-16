// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Request and response shapes for the Testing & release endpoints (layer: proof).
import type { ListItem } from "./common";

/** Everything Testing & release › Release gates shows apart from its tables. */
export interface GatesSummary {
  currentGateAssistantsItems: ListItem[];
}

/** A row of the "Release gates" table on Testing & release › Release gates. */
export interface GatesRow {
  id: string;
  assistant: string;
  version: string;
  hit: string;
  faithful: string;
  correct: string;
  refusals: string;
  leaks: string;
  safety: string;
  p95: string;
  gate: string;
}

/** A row of the "Evaluation runs" table on Testing & release › Evaluation runs. */
export interface RunsRow {
  id: string;
  run: string;
  date: string;
  correct: string;
  leaks: string;
  summary: string;
}

/** A row of the "Test sets" table on Testing & release › Test sets. */
export interface TestsetsRow {
  id: string;
  testSet: string;
  assistant: string;
  questions: string;
  approved: string;
  updated: string;
  status: string;
}

/** Editable settings on Testing & release › Review queue. */
export interface ReviewSettings {
  addTestSet: boolean;
  addTestSet2: boolean;
  addTestSet3: boolean;
  addTestSet4: boolean;
}

/** Everything Testing & release › Review queue shows apart from its tables. */
export interface ReviewSummary {
  regulatoryLibraryBadge: string;
  hrPolicyAssistantBadge: string;
  billExplainerBadge: string;
  safetySopSearchBadge: string;
  settings: ReviewSettings;
}

/** Editable settings on Testing & release › Playground. */
export interface PlaygroundSettings {
  question: string;
  a: string;
  b: string;
  blindHideWhichWhich: boolean;
}

/** Everything Testing & release › Playground shows apart from its tables. */
export interface PlaygroundSummary {
  settings: PlaygroundSettings;
}

/** A row of the "Leaderboard (blind votes, 30 days)" table on Testing & release › Playground. */
export interface LeaderboardBlindVotes30Row {
  id: string;
  configuration: string;
  votes: string;
  winRate: string;
  winRatePct: number;
}
