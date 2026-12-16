// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Testing & release endpoints. Layer: proof (see each endpoint for exceptions).
import { defineEndpoint } from "../endpoint";
import type { ListResponse, ActionResult, ActionRequest } from "../types/common";
import type {
  GatesRow,
  GatesSummary,
  LeaderboardBlindVotes30Row,
  PlaygroundSettings,
  PlaygroundSummary,
  ReviewSettings,
  ReviewSummary,
  RunsRow,
  TestsetsRow,
} from "../types/quality";

export const getGatesSummary = defineEndpoint<GatesSummary>({
  id: "quality.getGatesSummary",
  method: "GET",
  path: "/admin/v1/quality/gates/summary",
  layer: "proof",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Testing & release › Release gates.",
  response: "GatesSummary",
  mock: "quality/gates.summary.json",
  usedBy: ["/quality/gates"],
});

export const listGates = defineEndpoint<ListResponse<GatesRow>>({
  id: "quality.listGates",
  method: "GET",
  path: "/admin/v1/quality/gates",
  layer: "proof",
  kind: "list",
  summary: 'Rows of the "Release gates" table on Testing & release › Release gates.',
  response: "ListResponse<GatesRow>",
  mock: "quality/gates.list.json",
  usedBy: ["/quality/gates"],
});

export const editGate = defineEndpoint<ActionResult, ActionRequest>({
  id: "quality.editGate",
  method: "POST",
  path: "/admin/v1/quality/gates/actions/edit-gate",
  layer: "proof",
  kind: "action",
  summary: '"Edit gate" on Testing & release › Release gates.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/quality/gates"],
});

export const listRuns = defineEndpoint<ListResponse<RunsRow>>({
  id: "quality.listRuns",
  method: "GET",
  path: "/admin/v1/quality/runs",
  layer: "proof",
  kind: "list",
  summary: 'Rows of the "Evaluation runs" table on Testing & release › Evaluation runs.',
  response: "ListResponse<RunsRow>",
  mock: "quality/runs.list.json",
  usedBy: ["/quality/runs"],
});

export const startRun = defineEndpoint<ActionResult, ActionRequest>({
  id: "quality.startRun",
  method: "POST",
  path: "/admin/v1/quality/runs/actions/start-run",
  layer: "proof",
  kind: "action",
  summary: '"Start a run" on Testing & release › Evaluation runs.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/quality/runs"],
});

export const listTestsets = defineEndpoint<ListResponse<TestsetsRow>>({
  id: "quality.listTestsets",
  method: "GET",
  path: "/admin/v1/quality/testsets",
  layer: "proof",
  kind: "list",
  summary: 'Rows of the "Test sets" table on Testing & release › Test sets.',
  response: "ListResponse<TestsetsRow>",
  mock: "quality/testsets.list.json",
  usedBy: ["/quality/testsets"],
});

export const draftQuestions = defineEndpoint<ActionResult, ActionRequest>({
  id: "quality.draftQuestions",
  method: "POST",
  path: "/admin/v1/quality/testsets/actions/draft-questions",
  layer: "proof",
  kind: "action",
  summary: '"Draft questions" on Testing & release › Test sets.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/quality/testsets"],
});

export const getReviewSummary = defineEndpoint<ReviewSummary>({
  id: "quality.getReviewSummary",
  method: "GET",
  path: "/admin/v1/quality/review/summary",
  layer: "proof",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Testing & release › Review queue.",
  response: "ReviewSummary",
  mock: "quality/review.summary.json",
  usedBy: ["/quality/review"],
});

export const updateReviewSettings = defineEndpoint<ReviewSettings, Partial<ReviewSettings>>({
  id: "quality.updateReviewSettings",
  method: "PATCH",
  path: "/admin/v1/quality/review/settings",
  layer: "proof",
  kind: "update",
  summary: "Change one or more settings on Testing & release › Review queue. Send only the fields that changed.",
  response: "ReviewSettings",
  request: "Partial<ReviewSettings>",
  mock: "quality/review.summary.json",
  usedBy: ["/quality/review"],
});

export const wrong = defineEndpoint<ActionResult, ActionRequest>({
  id: "quality.wrong",
  method: "POST",
  path: "/admin/v1/quality/review/actions/wrong",
  layer: "proof",
  kind: "action",
  summary: '"Wrong" on Testing & release › Review queue.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/quality/review"],
});

export const partlyRight = defineEndpoint<ActionResult, ActionRequest>({
  id: "quality.partlyRight",
  method: "POST",
  path: "/admin/v1/quality/review/actions/partly-right",
  layer: "proof",
  kind: "action",
  summary: '"Partly right" on Testing & release › Review queue.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/quality/review"],
});

export const correct = defineEndpoint<ActionResult, ActionRequest>({
  id: "quality.correct",
  method: "POST",
  path: "/admin/v1/quality/review/actions/correct",
  layer: "proof",
  kind: "action",
  summary: '"Correct" on Testing & release › Review queue.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/quality/review"],
});

export const getPlaygroundSummary = defineEndpoint<PlaygroundSummary>({
  id: "quality.getPlaygroundSummary",
  method: "GET",
  path: "/admin/v1/quality/playground/summary",
  layer: "proof",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Testing & release › Playground.",
  response: "PlaygroundSummary",
  mock: "quality/playground.summary.json",
  usedBy: ["/quality/playground"],
});

export const updatePlaygroundSettings = defineEndpoint<PlaygroundSettings, Partial<PlaygroundSettings>>({
  id: "quality.updatePlaygroundSettings",
  method: "PATCH",
  path: "/admin/v1/quality/playground/settings",
  layer: "proof",
  kind: "update",
  summary: "Change one or more settings on Testing & release › Playground. Send only the fields that changed.",
  response: "PlaygroundSettings",
  request: "Partial<PlaygroundSettings>",
  mock: "quality/playground.summary.json",
  usedBy: ["/quality/playground"],
});

export const listLeaderboardBlindVotes30 = defineEndpoint<ListResponse<LeaderboardBlindVotes30Row>>({
  id: "quality.listLeaderboardBlindVotes30",
  method: "GET",
  path: "/admin/v1/quality/playground/leaderboard-blind-votes-30",
  layer: "proof",
  kind: "list",
  summary: 'Rows of the "Leaderboard (blind votes, 30 days)" table on Testing & release › Playground.',
  response: "ListResponse<LeaderboardBlindVotes30Row>",
  mock: "quality/playground.leaderboard-blind-votes-30.json",
  usedBy: ["/quality/playground"],
});

export const runBoth = defineEndpoint<ActionResult, ActionRequest>({
  id: "quality.runBoth",
  method: "POST",
  path: "/admin/v1/quality/playground/actions/run-both",
  layer: "proof",
  kind: "action",
  summary: '"Run both" on Testing & release › Playground.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/quality/playground"],
});
