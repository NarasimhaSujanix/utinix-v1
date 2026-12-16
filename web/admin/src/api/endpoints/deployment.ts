// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Deployment endpoints. Layer: bedrock (see each endpoint for exceptions).
import { defineEndpoint } from "../endpoint";
import type { ListResponse, ActionResult, ActionRequest } from "../types/common";
import type {
  AllowedFlowsRow,
  BackupRow,
  BackupSummary,
  EnvironmentSummary,
  KeysRow,
  KeysSettings,
  KeysSummary,
  NetworkSettings,
  NetworkSummary,
  PlatformLayersRow,
  ProvenanceRow,
  UpdatesRow,
} from "../types/deployment";

export const getEnvironmentSummary = defineEndpoint<EnvironmentSummary>({
  id: "deployment.getEnvironmentSummary",
  method: "GET",
  path: "/admin/v1/deployment/environment/summary",
  layer: "bedrock",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Deployment › Environment.",
  response: "EnvironmentSummary",
  mock: "deployment/environment.summary.json",
  usedBy: ["/deployment/environment"],
});

export const listPlatformLayers = defineEndpoint<ListResponse<PlatformLayersRow>>({
  id: "deployment.listPlatformLayers",
  method: "GET",
  path: "/admin/v1/deployment/environment/platform-layers",
  layer: "bedrock",
  kind: "list",
  summary: 'Rows of the "Platform layers" table on Deployment › Environment.',
  response: "ListResponse<PlatformLayersRow>",
  mock: "deployment/environment.platform-layers.json",
  usedBy: ["/deployment/environment"],
});

export const getNetworkSummary = defineEndpoint<NetworkSummary>({
  id: "deployment.getNetworkSummary",
  method: "GET",
  path: "/admin/v1/deployment/network/summary",
  layer: "bedrock",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Deployment › Network zone.",
  response: "NetworkSummary",
  mock: "deployment/network.summary.json",
  usedBy: ["/deployment/network"],
});

export const updateNetworkSettings = defineEndpoint<NetworkSettings, Partial<NetworkSettings>>({
  id: "deployment.updateNetworkSettings",
  method: "PATCH",
  path: "/admin/v1/deployment/network/settings",
  layer: "bedrock",
  kind: "update",
  summary: "Change one or more settings on Deployment › Network zone. Send only the fields that changed.",
  response: "NetworkSettings",
  request: "Partial<NetworkSettings>",
  mock: "deployment/network.summary.json",
  usedBy: ["/deployment/network"],
});

export const listAllowedFlows = defineEndpoint<ListResponse<AllowedFlowsRow>>({
  id: "deployment.listAllowedFlows",
  method: "GET",
  path: "/admin/v1/deployment/network/allowed-flows",
  layer: "bedrock",
  kind: "list",
  summary: 'Rows of the "Allowed flows" table on Deployment › Network zone.',
  response: "ListResponse<AllowedFlowsRow>",
  mock: "deployment/network.allowed-flows.json",
  usedBy: ["/deployment/network"],
});

export const listUpdates = defineEndpoint<ListResponse<UpdatesRow>>({
  id: "deployment.listUpdates",
  method: "GET",
  path: "/admin/v1/deployment/updates",
  layer: "bedrock",
  kind: "list",
  summary: 'Rows of the "Updates" table on Deployment › Updates.',
  response: "ListResponse<UpdatesRow>",
  mock: "deployment/updates.list.json",
  usedBy: ["/deployment/updates"],
});

export const uploadOfflineBundle = defineEndpoint<ActionResult, ActionRequest>({
  id: "deployment.uploadOfflineBundle",
  method: "POST",
  path: "/admin/v1/deployment/updates/actions/upload-offline-bundle",
  layer: "bedrock",
  kind: "action",
  summary: '"Upload offline bundle" on Deployment › Updates.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/deployment/updates"],
});

export const promoteUpdate = defineEndpoint<ActionResult, ActionRequest, { id: string }>({
  id: "deployment.promoteUpdate",
  method: "POST",
  path: "/admin/v1/deployment/updates/{id}/actions/promote",
  layer: "bedrock",
  kind: "action",
  summary: '"Promote" on Deployment › Updates (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["id"],
  usedBy: ["/deployment/updates"],
});

export const getKeysSummary = defineEndpoint<KeysSummary>({
  id: "deployment.getKeysSummary",
  method: "GET",
  path: "/admin/v1/deployment/keys/summary",
  layer: "bedrock",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Deployment › Keys & secrets.",
  response: "KeysSummary",
  mock: "deployment/keys.summary.json",
  usedBy: ["/deployment/keys"],
});

export const updateKeysSettings = defineEndpoint<KeysSettings, Partial<KeysSettings>>({
  id: "deployment.updateKeysSettings",
  method: "PATCH",
  path: "/admin/v1/deployment/keys/settings",
  layer: "bedrock",
  kind: "update",
  summary: "Change one or more settings on Deployment › Keys & secrets. Send only the fields that changed.",
  response: "KeysSettings",
  request: "Partial<KeysSettings>",
  mock: "deployment/keys.summary.json",
  usedBy: ["/deployment/keys"],
});

export const listKeys = defineEndpoint<ListResponse<KeysRow>>({
  id: "deployment.listKeys",
  method: "GET",
  path: "/admin/v1/deployment/keys",
  layer: "bedrock",
  kind: "list",
  summary: 'Rows of the "Keys & secrets" table on Deployment › Keys & secrets.',
  response: "ListResponse<KeysRow>",
  mock: "deployment/keys.list.json",
  usedBy: ["/deployment/keys"],
});

export const rotateKey = defineEndpoint<ActionResult, ActionRequest, { id: string }>({
  id: "deployment.rotateKey",
  method: "POST",
  path: "/admin/v1/deployment/keys/{id}/actions/rotate",
  layer: "bedrock",
  kind: "action",
  summary: '"Rotate" on Deployment › Keys & secrets (one row).',
  response: "ActionResult",
  request: "ActionRequest",
  pathParams: ["id"],
  usedBy: ["/deployment/keys"],
});

export const listProvenance = defineEndpoint<ListResponse<ProvenanceRow>>({
  id: "deployment.listProvenance",
  method: "GET",
  path: "/admin/v1/deployment/provenance",
  layer: "bedrock",
  kind: "list",
  summary: 'Rows of the "Provenance register" table on Deployment › Provenance register.',
  response: "ListResponse<ProvenanceRow>",
  mock: "deployment/provenance.list.json",
  usedBy: ["/deployment/provenance"],
});

export const exportRegister = defineEndpoint<ActionResult, ActionRequest>({
  id: "deployment.exportRegister",
  method: "POST",
  path: "/admin/v1/deployment/provenance/actions/export-register",
  layer: "bedrock",
  kind: "action",
  summary: '"Export register" on Deployment › Provenance register.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/deployment/provenance"],
});

export const getBackupSummary = defineEndpoint<BackupSummary>({
  id: "deployment.getBackupSummary",
  method: "GET",
  path: "/admin/v1/deployment/backup/summary",
  layer: "bedrock",
  kind: "get",
  summary: "Figures, charts, lists and settings shown on Deployment › Backup & DR.",
  response: "BackupSummary",
  mock: "deployment/backup.summary.json",
  usedBy: ["/deployment/backup"],
});

export const listBackup = defineEndpoint<ListResponse<BackupRow>>({
  id: "deployment.listBackup",
  method: "GET",
  path: "/admin/v1/deployment/backup",
  layer: "bedrock",
  kind: "list",
  summary: 'Rows of the "Backup & DR" table on Deployment › Backup & DR.',
  response: "ListResponse<BackupRow>",
  mock: "deployment/backup.list.json",
  usedBy: ["/deployment/backup"],
});

export const runFailoverDrill = defineEndpoint<ActionResult, ActionRequest>({
  id: "deployment.runFailoverDrill",
  method: "POST",
  path: "/admin/v1/deployment/backup/actions/run-failover-drill",
  layer: "bedrock",
  kind: "action",
  summary: '"Run failover drill" on Deployment › Backup & DR.',
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/deployment/backup"],
});
