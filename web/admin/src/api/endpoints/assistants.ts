// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Assistants endpoints. Layer: weave (see each endpoint for exceptions).
import { defineEndpoint } from "../endpoint";
import type { ListResponse, ActionResult, ActionRequest } from "../types/common";
import type {
  AssistantGuardrailsView,
  AssistantKnowledgeRow,
  AssistantKnowledgeView,
  AssistantOverviewView,
  AssistantPromptsRow,
  AssistantPromptsView,
  AssistantRolloutSettings,
  AssistantRolloutView,
  AssistantTestsView,
  AssistantToolsRow,
  AssistantToolsView,
  LibraryRow,
  LibrarySettings,
  LibrarySummary,
  OwnersCanChangeRow,
  OwnersSummary,
  PublishedOwnersRow,
  StaffRow,
  StaffSettings,
  StaffSummary,
  WaitingRow,
} from "../types/assistants";

export const getLibrarySummary = defineEndpoint<LibrarySummary>({
  id: "assistants.getLibrarySummary",
  method: "GET",
  path: "/admin/v1/assistants/summary",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Assistants › Library.",
  response: "LibrarySummary",
  mock: "assistants/library.summary.json",
  usedBy: ["/assistants"],
});

export const updateLibrarySettings = defineEndpoint<LibrarySettings, Partial<LibrarySettings>>({
  id: "assistants.updateLibrarySettings",
  method: "PATCH",
  path: "/admin/v1/assistants/settings",
  layer: "weave",
  kind: "update",
  summary: "Change one or more settings on Assistants › Library. Send only the fields that changed.",
  response: "LibrarySettings",
  request: "Partial<LibrarySettings>",
  mock: "assistants/library.summary.json",
  usedBy: ["/assistants"],
});

export const listLibrary = defineEndpoint<ListResponse<LibraryRow>>({
  id: "assistants.listLibrary",
  method: "GET",
  path: "/admin/v1/assistants",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "Library" table on Assistants › Library.',
  response: "ListResponse<LibraryRow>",
  mock: "assistants/library.list.json",
  usedBy: ["/assistants"],
});

export const createAssistant = defineEndpoint<ActionResult, ActionRequest>({
  id: "assistants.createAssistant",
  method: "POST",
  path: "/admin/v1/assistants/actions/new-assistant",
  layer: "weave",
  kind: "action",
  summary: '"New assistant" on Assistants › Library.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/assistants"],
});

export const getStaffSummary = defineEndpoint<StaffSummary>({
  id: "assistants.getStaffSummary",
  method: "GET",
  path: "/admin/v1/assistants/staff/summary",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Assistants › Staff-built.",
  response: "StaffSummary",
  mock: "assistants/staff.summary.json",
  usedBy: ["/assistants/staff"],
});

export const updateStaffSettings = defineEndpoint<StaffSettings, Partial<StaffSettings>>({
  id: "assistants.updateStaffSettings",
  method: "PATCH",
  path: "/admin/v1/assistants/staff/settings",
  layer: "weave",
  kind: "update",
  summary: "Change one or more settings on Assistants › Staff-built. Send only the fields that changed.",
  response: "StaffSettings",
  request: "Partial<StaffSettings>",
  mock: "assistants/staff.summary.json",
  usedBy: ["/assistants/staff"],
});

export const listStaff = defineEndpoint<ListResponse<StaffRow>>({
  id: "assistants.listStaff",
  method: "GET",
  path: "/admin/v1/assistants/staff",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "Staff-built" table on Assistants › Staff-built.',
  response: "ListResponse<StaffRow>",
  mock: "assistants/staff.list.json",
  usedBy: ["/assistants/staff"],
});

export const getOwnersSummary = defineEndpoint<OwnersSummary>({
  id: "assistants.getOwnersSummary",
  method: "GET",
  path: "/admin/v1/assistants/owners/summary",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Assistants › Owner changes.",
  response: "OwnersSummary",
  mock: "assistants/owners.summary.json",
  usedBy: ["/assistants/owners"],
});

export const listWaiting = defineEndpoint<ListResponse<WaitingRow>>({
  id: "assistants.listWaiting",
  method: "GET",
  path: "/admin/v1/assistants/owners/waiting",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "Waiting for IT" table on Assistants › Owner changes.',
  response: "ListResponse<WaitingRow>",
  mock: "assistants/owners.waiting.json",
  usedBy: ["/assistants/owners"],
});

export const listPublishedOwners = defineEndpoint<ListResponse<PublishedOwnersRow>>({
  id: "assistants.listPublishedOwners",
  method: "GET",
  path: "/admin/v1/assistants/owners/published-owners",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "Published by owners" table on Assistants › Owner changes.',
  response: "ListResponse<PublishedOwnersRow>",
  mock: "assistants/owners.published-owners.json",
  usedBy: ["/assistants/owners"],
});

export const listOwnersCanChange = defineEndpoint<ListResponse<OwnersCanChangeRow>>({
  id: "assistants.listOwnersCanChange",
  method: "GET",
  path: "/admin/v1/assistants/owners/owners-can-change",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "What owners can change" table on Assistants › Owner changes.',
  response: "ListResponse<OwnersCanChangeRow>",
  mock: "assistants/owners.owners-can-change.json",
  usedBy: ["/assistants/owners"],
});

export const updateOwnersCanChange = defineEndpoint<OwnersCanChangeRow, Partial<OwnersCanChangeRow>, { id: string }>({
  id: "assistants.updateOwnersCanChange",
  method: "PATCH",
  path: "/admin/v1/assistants/owners/owners-can-change/{id}",
  layer: "weave",
  kind: "update",
  summary: 'Change a row of the "What owners can change" table (the toggles and choices in its cells).',
  response: "OwnersCanChangeRow",
  request: "Partial<OwnersCanChangeRow>",
  pathParams: ["id"],
  mock: "assistants/owners.owners-can-change.json",
  usedBy: ["/assistants/owners"],
});

export const declineWaiting = defineEndpoint<ActionResult, ActionRequest, { id: string }>({
  id: "assistants.declineWaiting",
  method: "POST",
  path: "/admin/v1/assistants/owners/waiting/{id}/actions/decline",
  layer: "weave",
  kind: "action",
  summary: '"Decline" on Assistants › Owner changes (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["id"],
  usedBy: ["/assistants/owners"],
});

export const approveWaiting = defineEndpoint<ActionResult, ActionRequest, { id: string }>({
  id: "assistants.approveWaiting",
  method: "POST",
  path: "/admin/v1/assistants/owners/waiting/{id}/actions/approve",
  layer: "weave",
  kind: "action",
  summary: '"Approve" on Assistants › Owner changes (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["id"],
  usedBy: ["/assistants/owners"],
});

export const getAssistantOverview = defineEndpoint<AssistantOverviewView, undefined, { assistantId: string }>({
  id: "assistants.getAssistantOverview",
  method: "GET",
  path: "/admin/v1/assistants/{assistantId}",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Assistant › overview.",
  response: "AssistantOverviewView",
  pathParams: ["assistantId"],
  mock: "assistants/assistant-overview.summary.json",
  usedBy: ["/assistant/:id"],
});

export const saveDraft = defineEndpoint<ActionResult, ActionRequest, { assistantId: string }>({
  id: "assistants.saveDraft",
  method: "POST",
  path: "/admin/v1/assistants/{assistantId}/actions/save-draft",
  layer: "weave",
  kind: "action",
  summary: '"Save draft" on Assistant › overview.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["assistantId"],
  usedBy: ["/assistant/:id"],
});

export const changeOwner = defineEndpoint<ActionResult, ActionRequest, { assistantId: string }>({
  id: "assistants.changeOwner",
  method: "POST",
  path: "/admin/v1/assistants/{assistantId}/actions/change-owner",
  layer: "weave",
  kind: "action",
  summary: '"Change owner" on Assistant › overview.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["assistantId"],
  usedBy: ["/assistant/:id"],
});

export const getAssistantPrompts = defineEndpoint<AssistantPromptsView, undefined, { assistantId: string }>({
  id: "assistants.getAssistantPrompts",
  method: "GET",
  path: "/admin/v1/assistants/{assistantId}/prompts",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Assistant › prompts.",
  response: "AssistantPromptsView",
  pathParams: ["assistantId"],
  mock: "assistants/assistant-prompts.summary.json",
  usedBy: ["/assistant/:id/prompts"],
});

export const listAssistantPrompts = defineEndpoint<
  ListResponse<AssistantPromptsRow>,
  undefined,
  { assistantId: string }
>({
  id: "assistants.listAssistantPrompts",
  method: "GET",
  path: "/admin/v1/assistants/{assistantId}/prompts/prompts",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "assistant-prompts" table on Assistant › prompts.',
  response: "ListResponse<AssistantPromptsRow>",
  pathParams: ["assistantId"],
  mock: "assistants/assistant-prompts.prompts.json",
  usedBy: ["/assistant/:id/prompts"],
});

export const testPromotePrompt = defineEndpoint<ActionResult, ActionRequest, { assistantId: string; id: string }>({
  id: "assistants.testPromotePrompt",
  method: "POST",
  path: "/admin/v1/assistants/{assistantId}/prompts/prompts/{id}/actions/test-promote",
  layer: "weave",
  kind: "action",
  summary: '"Test & promote" on Assistant › prompts (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["assistantId", "id"],
  usedBy: ["/assistant/:id/prompts"],
});

export const rollBackPrompt = defineEndpoint<ActionResult, ActionRequest, { assistantId: string; id: string }>({
  id: "assistants.rollBackPrompt",
  method: "POST",
  path: "/admin/v1/assistants/{assistantId}/prompts/prompts/{id}/actions/roll-back",
  layer: "weave",
  kind: "action",
  summary: '"Roll back" on Assistant › prompts (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["assistantId", "id"],
  usedBy: ["/assistant/:id/prompts"],
});

export const getAssistantKnowledge = defineEndpoint<AssistantKnowledgeView, undefined, { assistantId: string }>({
  id: "assistants.getAssistantKnowledge",
  method: "GET",
  path: "/admin/v1/assistants/{assistantId}/knowledge",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Assistant › knowledge.",
  response: "AssistantKnowledgeView",
  pathParams: ["assistantId"],
  mock: "assistants/assistant-knowledge.summary.json",
  usedBy: ["/assistant/:id/knowledge"],
});

export const listAssistantKnowledge = defineEndpoint<
  ListResponse<AssistantKnowledgeRow>,
  undefined,
  { assistantId: string }
>({
  id: "assistants.listAssistantKnowledge",
  method: "GET",
  path: "/admin/v1/assistants/{assistantId}/knowledge/knowledge",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "assistant-knowledge" table on Assistant › knowledge.',
  response: "ListResponse<AssistantKnowledgeRow>",
  pathParams: ["assistantId"],
  mock: "assistants/assistant-knowledge.knowledge.json",
  usedBy: ["/assistant/:id/knowledge"],
});

export const updateKnowledge = defineEndpoint<
  AssistantKnowledgeRow,
  Partial<AssistantKnowledgeRow>,
  { assistantId: string; id: string }
>({
  id: "assistants.updateKnowledge",
  method: "PATCH",
  path: "/admin/v1/assistants/{assistantId}/knowledge/knowledge/{id}",
  layer: "weave",
  kind: "update",
  summary: 'Change a row of the "assistant-knowledge" table (the toggles and choices in its cells).',
  response: "AssistantKnowledgeRow",
  request: "Partial<AssistantKnowledgeRow>",
  pathParams: ["assistantId", "id"],
  mock: "assistants/assistant-knowledge.knowledge.json",
  usedBy: ["/assistant/:id/knowledge"],
});

export const getAssistantTools = defineEndpoint<AssistantToolsView, undefined, { assistantId: string }>({
  id: "assistants.getAssistantTools",
  method: "GET",
  path: "/admin/v1/assistants/{assistantId}/tools",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Assistant › tools.",
  response: "AssistantToolsView",
  pathParams: ["assistantId"],
  mock: "assistants/assistant-tools.summary.json",
  usedBy: ["/assistant/:id/tools"],
});

export const listAssistantTools = defineEndpoint<ListResponse<AssistantToolsRow>, undefined, { assistantId: string }>({
  id: "assistants.listAssistantTools",
  method: "GET",
  path: "/admin/v1/assistants/{assistantId}/tools/tools",
  layer: "weave",
  kind: "list",
  summary: 'Rows of the "assistant-tools" table on Assistant › tools.',
  response: "ListResponse<AssistantToolsRow>",
  pathParams: ["assistantId"],
  mock: "assistants/assistant-tools.tools.json",
  usedBy: ["/assistant/:id/tools"],
});

export const updateTool = defineEndpoint<
  AssistantToolsRow,
  Partial<AssistantToolsRow>,
  { assistantId: string; id: string }
>({
  id: "assistants.updateTool",
  method: "PATCH",
  path: "/admin/v1/assistants/{assistantId}/tools/tools/{id}",
  layer: "weave",
  kind: "update",
  summary: 'Change a row of the "assistant-tools" table (the toggles and choices in its cells).',
  response: "AssistantToolsRow",
  request: "Partial<AssistantToolsRow>",
  pathParams: ["assistantId", "id"],
  mock: "assistants/assistant-tools.tools.json",
  usedBy: ["/assistant/:id/tools"],
});

export const getAssistantGuardrails = defineEndpoint<AssistantGuardrailsView, undefined, { assistantId: string }>({
  id: "assistants.getAssistantGuardrails",
  method: "GET",
  path: "/admin/v1/assistants/{assistantId}/guardrails",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Assistant › guardrails.",
  response: "AssistantGuardrailsView",
  pathParams: ["assistantId"],
  mock: "assistants/assistant-guardrails.summary.json",
  usedBy: ["/assistant/:id/guardrails"],
});

export const getAssistantTests = defineEndpoint<AssistantTestsView, undefined, { assistantId: string }>({
  id: "assistants.getAssistantTests",
  method: "GET",
  path: "/admin/v1/assistants/{assistantId}/tests",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Assistant › tests.",
  response: "AssistantTestsView",
  pathParams: ["assistantId"],
  mock: "assistants/assistant-tests.summary.json",
  usedBy: ["/assistant/:id/tests"],
});

export const runTestsNow = defineEndpoint<ActionResult, ActionRequest, { assistantId: string }>({
  id: "assistants.runTestsNow",
  method: "POST",
  path: "/admin/v1/assistants/{assistantId}/tests/actions/run-tests-now",
  layer: "weave",
  kind: "action",
  summary: '"Run tests now" on Assistant › tests.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["assistantId"],
  usedBy: ["/assistant/:id/tests"],
});

export const getAssistantRollout = defineEndpoint<AssistantRolloutView, undefined, { assistantId: string }>({
  id: "assistants.getAssistantRollout",
  method: "GET",
  path: "/admin/v1/assistants/{assistantId}/rollout",
  layer: "weave",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Assistant › rollout.",
  response: "AssistantRolloutView",
  pathParams: ["assistantId"],
  mock: "assistants/assistant-rollout.summary.json",
  usedBy: ["/assistant/:id/rollout"],
});

export const updateAssistantSettings = defineEndpoint<
  AssistantRolloutSettings,
  Partial<AssistantRolloutSettings>,
  { assistantId: string }
>({
  id: "assistants.updateAssistantSettings",
  method: "PATCH",
  path: "/admin/v1/assistants/{assistantId}/rollout/settings",
  layer: "weave",
  kind: "update",
  summary: "Change one or more settings on Assistant › rollout. Send only the fields that changed.",
  response: "AssistantRolloutSettings",
  request: "Partial<AssistantRolloutSettings>",
  pathParams: ["assistantId"],
  mock: "assistants/assistant-rollout.summary.json",
  usedBy: ["/assistant/:id/rollout"],
});

export const promoteNextStage = defineEndpoint<ActionResult, ActionRequest, { assistantId: string }>({
  id: "assistants.promoteNextStage",
  method: "POST",
  path: "/admin/v1/assistants/{assistantId}/rollout/actions/promote-next-stage",
  layer: "weave",
  kind: "action",
  summary: '"Promote to next stage" on Assistant › rollout.',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["assistantId"],
  usedBy: ["/assistant/:id/rollout"],
});
