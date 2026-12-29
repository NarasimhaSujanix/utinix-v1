// Assistants endpoints (layer: weave). Modelled on the utinix-admin mockup; owned by hand.
import { defineEndpoint } from "../endpoint";
import type { ActionRequest, ActionResult } from "../types/common";
import type {
  AssistantCreate,
  AssistantDetail,
  AssistantsView,
  AssistantUpdate,
  AudienceAdd,
  CollectionUse,
  InstructionsDraft,
  OwnerChangeDecline,
  OwnerChangesView,
  OwnerRuleUpdate,
  StaffAssistantsView,
  StaffDecision,
} from "../types/assistants";

export const listAssistants = defineEndpoint<AssistantsView>({
  id: "assistants.listAssistants",
  method: "GET",
  path: "/admin/v1/assistants",
  layer: "weave",
  kind: "list",
  summary: "Assistants by stage and department, with owners, users, test scores and the counts for the other tabs.",
  response: "AssistantsView",
  usedBy: ["/assistants"],
});

export const createAssistant = defineEndpoint<ActionResult, AssistantCreate>({
  id: "assistants.createAssistant",
  method: "POST",
  path: "/admin/v1/assistants",
  layer: "weave",
  kind: "action",
  summary: "Create an assistant, blank or from a library assistant. It starts In testing.",
  response: "ActionResult",
  request: "AssistantCreate",
  usedBy: ["/assistants"],
});

export const getAssistant = defineEndpoint<AssistantDetail, undefined, { assistantId: string }>({
  id: "assistants.getAssistant",
  method: "GET",
  path: "/admin/v1/assistants/{assistantId}",
  layer: "weave",
  kind: "get",
  summary: "One assistant: figures, configuration, prompt versions, collections, tools, guardrails, scorecard and audience.",
  response: "AssistantDetail",
  pathParams: ["assistantId"],
  usedBy: ["/assistant/:id", "/assistant/:id/prompts", "/assistant/:id/knowledge", "/assistant/:id/tools", "/assistant/:id/guardrails", "/assistant/:id/tests", "/assistant/:id/rollout"],
});

export const updateAssistant = defineEndpoint<AssistantDetail, AssistantUpdate, { assistantId: string }>({
  id: "assistants.updateAssistant",
  method: "PATCH",
  path: "/admin/v1/assistants/{assistantId}",
  layer: "weave",
  kind: "update",
  summary: "Change an assistant's owner. The current owner is told.",
  response: "AssistantDetail",
  request: "AssistantUpdate",
  pathParams: ["assistantId"],
  usedBy: ["/assistant/:id"],
});

export const saveInstructionsDraft = defineEndpoint<ActionResult, InstructionsDraft, { assistantId: string }>({
  id: "assistants.saveInstructionsDraft",
  method: "PUT",
  path: "/admin/v1/assistants/{assistantId}/instructions-draft",
  layer: "weave",
  kind: "action",
  summary: "Save edited instructions as a draft; a Proof re-test is queued before it can go live.",
  response: "ActionResult",
  request: "InstructionsDraft",
  pathParams: ["assistantId"],
  usedBy: ["/assistant/:id"],
});

export const promoteAssistant = defineEndpoint<ActionResult, ActionRequest, { assistantId: string }>({
  id: "assistants.promoteAssistant",
  method: "POST",
  path: "/admin/v1/assistants/{assistantId}/actions/promote",
  layer: "weave",
  kind: "action",
  summary: "Move an assistant to its next stage. Refused unless its latest run meets the release gate.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["assistantId"],
  usedBy: ["/assistant/:id", "/assistant/:id/rollout"],
});

export const promotePromptVersion = defineEndpoint<ActionResult, ActionRequest, { assistantId: string; version: string }>({
  id: "assistants.promotePromptVersion",
  method: "POST",
  path: "/admin/v1/assistants/{assistantId}/prompt-versions/{version}/actions/promote",
  layer: "weave",
  kind: "action",
  summary: "Make a tested draft of the instructions the production version.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["assistantId", "version"],
  usedBy: ["/assistant/:id/prompts"],
});

export const rollbackPromptVersion = defineEndpoint<ActionResult, ActionRequest, { assistantId: string; version: string }>({
  id: "assistants.rollbackPromptVersion",
  method: "POST",
  path: "/admin/v1/assistants/{assistantId}/prompt-versions/{version}/actions/rollback",
  layer: "weave",
  kind: "action",
  summary: "Switch production back to an earlier version of the instructions.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["assistantId", "version"],
  usedBy: ["/assistant/:id/prompts"],
});

export const setAssistantCollection = defineEndpoint<ActionResult, CollectionUse, { assistantId: string; index: string }>({
  id: "assistants.setAssistantCollection",
  method: "PUT",
  path: "/admin/v1/assistants/{assistantId}/collections/{index}",
  layer: "weave",
  kind: "action",
  summary: "Let an assistant search a collection, or stop it. People still see only passages they may open.",
  response: "ActionResult",
  request: "CollectionUse",
  pathParams: ["assistantId", "index"],
  usedBy: ["/assistant/:id/knowledge"],
});

export const addAudience = defineEndpoint<ActionResult, AudienceAdd, { assistantId: string }>({
  id: "assistants.addAudience",
  method: "POST",
  path: "/admin/v1/assistants/{assistantId}/audience",
  layer: "weave",
  kind: "action",
  summary: "Open an assistant to more directory groups.",
  response: "ActionResult",
  request: "AudienceAdd",
  pathParams: ["assistantId"],
  usedBy: ["/assistant/:id/rollout"],
});

export const removeAudience = defineEndpoint<ActionResult, undefined, { assistantId: string; group: string }>({
  id: "assistants.removeAudience",
  method: "DELETE",
  path: "/admin/v1/assistants/{assistantId}/audience/{group}",
  layer: "weave",
  kind: "action",
  summary: "Take a directory group out of an assistant's audience.",
  response: "ActionResult",
  pathParams: ["assistantId", "group"],
  usedBy: ["/assistant/:id/rollout"],
});

export const listStaffAssistants = defineEndpoint<StaffAssistantsView>({
  id: "assistants.listStaffAssistants",
  method: "GET",
  path: "/admin/v1/assistants/staff-built",
  layer: "weave",
  kind: "list",
  summary: "Assistants staff built for their own teams, and which wait for a moderator.",
  response: "StaffAssistantsView",
  usedBy: ["/assistants/staff"],
});

export const decideStaffAssistant = defineEndpoint<ActionResult, StaffDecision, { index: string }>({
  id: "assistants.decideStaffAssistant",
  method: "POST",
  path: "/admin/v1/assistants/staff-built/{index}/decision",
  layer: "weave",
  kind: "action",
  summary: "Publish, reject or unpublish a staff-built assistant. The builder is told.",
  response: "ActionResult",
  request: "StaffDecision",
  pathParams: ["index"],
  usedBy: ["/assistants/staff"],
});

export const getOwnerChanges = defineEndpoint<OwnerChangesView>({
  id: "assistants.getOwnerChanges",
  method: "GET",
  path: "/admin/v1/assistants/owner-changes",
  layer: "weave",
  kind: "get",
  summary: "What assistant owners changed from the workspace, what waits for IT, and what owners may change.",
  response: "OwnerChangesView",
  usedBy: ["/assistants/owners"],
});

export const approveOwnerChange = defineEndpoint<ActionResult, ActionRequest, { index: string }>({
  id: "assistants.approveOwnerChange",
  method: "POST",
  path: "/admin/v1/assistants/owner-changes/{index}/approve",
  layer: "weave",
  kind: "action",
  summary: "Approve an owner change that needs IT.",
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["index"],
  usedBy: ["/assistants/owners"],
});

export const declineOwnerChange = defineEndpoint<ActionResult, OwnerChangeDecline, { index: string }>({
  id: "assistants.declineOwnerChange",
  method: "POST",
  path: "/admin/v1/assistants/owner-changes/{index}/decline",
  layer: "weave",
  kind: "action",
  summary: "Decline an owner change, with the reason the owner sees.",
  response: "ActionResult",
  request: "OwnerChangeDecline",
  pathParams: ["index"],
  usedBy: ["/assistants/owners"],
});

export const updateOwnerRule = defineEndpoint<ActionResult, OwnerRuleUpdate, { index: string }>({
  id: "assistants.updateOwnerRule",
  method: "PATCH",
  path: "/admin/v1/assistants/owner-rules/{index}",
  layer: "weave",
  kind: "action",
  summary: "Change what owners may change, and whether it goes live without IT.",
  response: "ActionResult",
  request: "OwnerRuleUpdate",
  pathParams: ["index"],
  usedBy: ["/assistants/owners"],
});
