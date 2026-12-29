// Testing & release endpoints (layer: proof). Modelled on the utinix-admin mockup; owned by hand.
import { defineEndpoint } from "../endpoint";
import type { ActionRequest, ActionResult } from "../types/common";
import type {
  DraftsKeep,
  Gate,
  GatesView,
  PlaygroundAnswers,
  PlaygroundCompare,
  PlaygroundView,
  PlaygroundVote,
  QuestionInput,
  QuestionsBulk,
  QuestionsImport,
  ReleaseCreate,
  ReleaseDecision,
  ResultFeedback,
  ReviewGrade,
  ReviewSettings,
  ReviewView,
  RunCreate,
  RunDetail,
  RunsView,
  TestSetCreate,
  TestSetDetail,
  TestSetExport,
  TestSetImport,
  TestSetsView,
} from "../types/quality";

export const listTestSets = defineEndpoint<TestSetsView>({
  id: "quality.listTestSets",
  method: "GET",
  path: "/admin/v1/test-sets",
  layer: "proof",
  kind: "list",
  summary: "Test sets with their assistant, size, approver and status, and what the new and AI-draft dialogs offer.",
  response: "TestSetsView",
  usedBy: ["/quality/testsets"],
});

export const createTestSet = defineEndpoint<ActionResult, TestSetCreate>({
  id: "quality.createTestSet",
  method: "POST",
  path: "/admin/v1/test-sets",
  layer: "proof",
  kind: "action",
  summary: "Create an empty test set for an assistant, with its expert approver.",
  response: "ActionResult",
  request: "TestSetCreate",
  usedBy: ["/quality/testsets"],
});

export const importTestSet = defineEndpoint<ActionResult, TestSetImport>({
  id: "quality.importTestSet",
  method: "POST",
  path: "/admin/v1/test-sets/import",
  layer: "proof",
  kind: "action",
  summary: "Import a test set from Excel or CSV. It arrives as a draft.",
  response: "ActionResult",
  request: "TestSetImport",
  usedBy: ["/quality/testsets"],
});

export const getTestSet = defineEndpoint<TestSetDetail, undefined, { testSetId: string }>({
  id: "quality.getTestSet",
  method: "GET",
  path: "/admin/v1/test-sets/{testSetId}",
  layer: "proof",
  kind: "get",
  summary: "One test set: its questions, the runs that used it, and its history.",
  response: "TestSetDetail",
  pathParams: ["testSetId"],
  usedBy: ["/quality/testset/:id"],
});

export const deleteTestSet = defineEndpoint<ActionResult, undefined, { testSetId: string }>({
  id: "quality.deleteTestSet",
  method: "DELETE",
  path: "/admin/v1/test-sets/{testSetId}",
  layer: "proof",
  kind: "action",
  summary: "Delete a test set. Release gates stop using it; past runs keep their results.",
  response: "ActionResult",
  pathParams: ["testSetId"],
  usedBy: ["/quality/testset/:id"],
});

export const exportTestSet = defineEndpoint<TestSetExport, undefined, { testSetId: string }>({
  id: "quality.exportTestSet",
  method: "GET",
  path: "/admin/v1/test-sets/{testSetId}/export",
  layer: "proof",
  kind: "get",
  summary: "The test set's questions as CSV.",
  response: "TestSetExport",
  pathParams: ["testSetId"],
  usedBy: ["/quality/testset/:id"],
});

export const submitTestSet = defineEndpoint<ActionResult, ActionRequest, { testSetId: string }>({
  id: "quality.submitTestSet",
  method: "POST",
  path: "/admin/v1/test-sets/{testSetId}/actions/submit",
  layer: "proof",
  kind: "action",
  summary: "Send every draft question to the expert approver.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["testSetId"],
  usedBy: ["/quality/testset/:id"],
});

export const addQuestion = defineEndpoint<ActionResult, QuestionInput, { testSetId: string }>({
  id: "quality.addQuestion",
  method: "POST",
  path: "/admin/v1/test-sets/{testSetId}/questions",
  layer: "proof",
  kind: "action",
  summary: "Add a question with its expected answer and source.",
  response: "ActionResult",
  request: "QuestionInput",
  pathParams: ["testSetId"],
  usedBy: ["/quality/testset/:id"],
});

export const updateQuestion = defineEndpoint<ActionResult, QuestionInput, { testSetId: string; questionId: string }>({
  id: "quality.updateQuestion",
  method: "PATCH",
  path: "/admin/v1/test-sets/{testSetId}/questions/{questionId}",
  layer: "proof",
  kind: "action",
  summary: "Edit a question. Changing an approved one sends it back for review.",
  response: "ActionResult",
  request: "QuestionInput",
  pathParams: ["testSetId", "questionId"],
  usedBy: ["/quality/testset/:id"],
});

export const deleteQuestion = defineEndpoint<ActionResult, undefined, { testSetId: string; questionId: string }>({
  id: "quality.deleteQuestion",
  method: "DELETE",
  path: "/admin/v1/test-sets/{testSetId}/questions/{questionId}",
  layer: "proof",
  kind: "action",
  summary: "Delete a question from the next version of the test set.",
  response: "ActionResult",
  pathParams: ["testSetId", "questionId"],
  usedBy: ["/quality/testset/:id"],
});

export const duplicateQuestion = defineEndpoint<ActionResult, ActionRequest, { testSetId: string; questionId: string }>({
  id: "quality.duplicateQuestion",
  method: "POST",
  path: "/admin/v1/test-sets/{testSetId}/questions/{questionId}/actions/duplicate",
  layer: "proof",
  kind: "action",
  summary: "Copy a question as a draft.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["testSetId", "questionId"],
  usedBy: ["/quality/testset/:id"],
});

export const bulkQuestions = defineEndpoint<ActionResult, QuestionsBulk, { testSetId: string }>({
  id: "quality.bulkQuestions",
  method: "POST",
  path: "/admin/v1/test-sets/{testSetId}/questions/bulk",
  layer: "proof",
  kind: "action",
  summary: "Approve, send for review or delete several questions.",
  response: "ActionResult",
  request: "QuestionsBulk",
  pathParams: ["testSetId"],
  usedBy: ["/quality/testset/:id"],
});

export const importQuestions = defineEndpoint<ActionResult, QuestionsImport, { testSetId: string }>({
  id: "quality.importQuestions",
  method: "POST",
  path: "/admin/v1/test-sets/{testSetId}/questions/import",
  layer: "proof",
  kind: "action",
  summary: "Import questions from Excel or CSV as drafts.",
  response: "ActionResult",
  request: "QuestionsImport",
  pathParams: ["testSetId"],
  usedBy: ["/quality/testset/:id"],
});

export const draftQuestions = defineEndpoint<ActionResult, DraftsKeep, { testSetId: string }>({
  id: "quality.draftQuestions",
  method: "POST",
  path: "/admin/v1/test-sets/{testSetId}/questions/drafts",
  layer: "proof",
  kind: "action",
  summary: "Add the AI-drafted questions the person kept, as drafts.",
  response: "ActionResult",
  request: "DraftsKeep",
  pathParams: ["testSetId"],
  usedBy: ["/quality/testsets", "/quality/testset/:id"],
});

export const listRuns = defineEndpoint<RunsView>({
  id: "quality.listRuns",
  method: "GET",
  path: "/admin/v1/eval-runs",
  layer: "proof",
  kind: "list",
  summary: "Evaluation runs, newest first, with whether each meets the release gate.",
  response: "RunsView",
  usedBy: ["/quality/runs"],
});

export const startRun = defineEndpoint<ActionResult, RunCreate>({
  id: "quality.startRun",
  method: "POST",
  path: "/admin/v1/eval-runs",
  layer: "proof",
  kind: "action",
  summary: "Start a run on the Proof test runner. The shared red-team set is always included.",
  response: "ActionResult",
  request: "RunCreate",
  usedBy: ["/quality/runs", "/quality/gates"],
});

export const getRun = defineEndpoint<RunDetail, undefined, { runIndex: string }>({
  id: "quality.getRun",
  method: "GET",
  path: "/admin/v1/eval-runs/{runIndex}",
  layer: "proof",
  kind: "get",
  summary: "One run: its scorecard against the gate and every question's result.",
  response: "RunDetail",
  pathParams: ["runIndex"],
  usedBy: ["/quality/run/:id"],
});

export const rerunFailed = defineEndpoint<ActionResult, ActionRequest, { runIndex: string }>({
  id: "quality.rerunFailed",
  method: "POST",
  path: "/admin/v1/eval-runs/{runIndex}/actions/rerun-failed",
  layer: "proof",
  kind: "action",
  summary: "Ask the failed questions again.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["runIndex"],
  usedBy: ["/quality/run/:id"],
});

export const requestRelease = defineEndpoint<ActionResult, ReleaseCreate, { runIndex: string }>({
  id: "quality.requestRelease",
  method: "POST",
  path: "/admin/v1/eval-runs/{runIndex}/release-request",
  layer: "proof",
  kind: "action",
  summary: "Ask a second approver to release the version this run tested. Refused unless it meets the gate.",
  response: "ActionResult",
  request: "ReleaseCreate",
  pathParams: ["runIndex"],
  usedBy: ["/quality/run/:id", "/quality/gates"],
});

export const resultFeedback = defineEndpoint<ActionResult, ResultFeedback, { runIndex: string; questionId: string }>({
  id: "quality.resultFeedback",
  method: "POST",
  path: "/admin/v1/eval-runs/{runIndex}/results/{questionId}/feedback",
  layer: "proof",
  kind: "action",
  summary: "Mark a grade as the grader's mistake, or send a failure to the assistant owner.",
  response: "ActionResult",
  request: "ResultFeedback",
  pathParams: ["runIndex", "questionId"],
  usedBy: ["/quality/run/:id"],
});

export const getGates = defineEndpoint<GatesView>({
  id: "quality.getGates",
  method: "GET",
  path: "/admin/v1/release-gates",
  layer: "proof",
  kind: "get",
  summary: "The release gate, release requests, and the latest result for each assistant.",
  response: "GatesView",
  usedBy: ["/quality/gates"],
});

export const updateGate = defineEndpoint<ActionResult, Partial<Gate>>({
  id: "quality.updateGate",
  method: "PATCH",
  path: "/admin/v1/release-gates",
  layer: "proof",
  kind: "action",
  summary: "Change the gate. Needs a second approver; permission leakage stays at 0.",
  response: "ActionResult",
  request: "Partial<Gate>",
  usedBy: ["/quality/gates"],
});

export const decideRelease = defineEndpoint<ActionResult, ReleaseDecision, { index: string }>({
  id: "quality.decideRelease",
  method: "POST",
  path: "/admin/v1/releases/{index}/decision",
  layer: "proof",
  kind: "action",
  summary: "Approve or reject a release request. Approval moves the assistant to its next stage.",
  response: "ActionResult",
  request: "ReleaseDecision",
  pathParams: ["index"],
  usedBy: ["/quality/gates"],
});

export const getReviewQueue = defineEndpoint<ReviewView>({
  id: "quality.getReviewQueue",
  method: "GET",
  path: "/admin/v1/review-queue",
  layer: "proof",
  kind: "get",
  summary: "Real answers sampled for experts to grade.",
  response: "ReviewView",
  usedBy: ["/quality/review"],
});

export const gradeAnswer = defineEndpoint<ActionResult, ReviewGrade, { requestId: string }>({
  id: "quality.gradeAnswer",
  method: "POST",
  path: "/admin/v1/review-queue/{requestId}/grade",
  layer: "proof",
  kind: "action",
  summary: "Grade an answer; optionally add it to the assistant's test set as a draft.",
  response: "ActionResult",
  request: "ReviewGrade",
  pathParams: ["requestId"],
  usedBy: ["/quality/review"],
});

export const updateReviewSettings = defineEndpoint<ActionResult, ReviewSettings>({
  id: "quality.updateReviewSettings",
  method: "PATCH",
  path: "/admin/v1/review-queue/settings",
  layer: "proof",
  kind: "action",
  summary: "Change how answers are sampled for review.",
  response: "ActionResult",
  request: "ReviewSettings",
  usedBy: ["/quality/review"],
});

export const getPlayground = defineEndpoint<PlaygroundView>({
  id: "quality.getPlayground",
  method: "GET",
  path: "/admin/v1/playground",
  layer: "proof",
  kind: "get",
  summary: "Configurations to compare, and the blind-vote leaderboard.",
  response: "PlaygroundView",
  usedBy: ["/quality/playground"],
});

export const comparePlayground = defineEndpoint<PlaygroundAnswers, PlaygroundCompare>({
  id: "quality.comparePlayground",
  method: "POST",
  path: "/admin/v1/playground/compare",
  layer: "proof",
  kind: "action",
  summary: "Ask one question of two configurations side by side.",
  response: "PlaygroundAnswers",
  request: "PlaygroundCompare",
  usedBy: ["/quality/playground"],
});

export const votePlayground = defineEndpoint<ActionResult, PlaygroundVote>({
  id: "quality.votePlayground",
  method: "POST",
  path: "/admin/v1/playground/votes",
  layer: "proof",
  kind: "action",
  summary: "Record a blind vote.",
  response: "ActionResult",
  request: "PlaygroundVote",
  usedBy: ["/quality/playground"],
});

