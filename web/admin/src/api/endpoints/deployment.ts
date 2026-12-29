// Deployment endpoints (layer: bedrock). Modelled on the utinix-admin mockup; owned by hand.
// Nothing here reaches OT/SCADA (I-7); air-gap changes wait for a second security admin.
import { defineEndpoint } from "../endpoint";
import type { ActionRequest, ActionResult, ListResponse } from "../types/common";
import type { BackupsView, EnvironmentView, NetworkView, ProvenanceRow, SecretsView, UpdateRow } from "../types/deployment";

export const getEnvironment = defineEndpoint<EnvironmentView>({
  id: "deployment.getEnvironment",
  method: "GET",
  path: "/admin/v1/deployment/environment",
  layer: "bedrock",
  kind: "get",
  summary: "Sizing tier, availability, network zone, installed bundle, sites, encryption and the health of each platform layer.",
  response: "EnvironmentView",
  usedBy: ["/deployment/environment"],
});

export const getNetwork = defineEndpoint<NetworkView>({
  id: "deployment.getNetwork",
  method: "GET",
  path: "/admin/v1/deployment/network",
  layer: "bedrock",
  kind: "get",
  summary: "Air-gap state, the firewall position and the allowed flows.",
  response: "NetworkView",
  usedBy: ["/deployment/network"],
});

export const listUpdates = defineEndpoint<ListResponse<UpdateRow>>({
  id: "deployment.listUpdates",
  method: "GET",
  path: "/admin/v1/deployment/updates",
  layer: "bedrock",
  kind: "list",
  summary: "Signed update bundles, their signature check, contents and where each is installed.",
  response: "ListResponse<UpdateRow>",
  usedBy: ["/deployment/updates"],
});

export const listSecrets = defineEndpoint<SecretsView>({
  id: "deployment.listSecrets",
  method: "GET",
  path: "/admin/v1/deployment/secrets",
  layer: "bedrock",
  kind: "list",
  summary: "Encryption keys and connector credentials held in your own vault, and the rotation policy.",
  response: "SecretsView",
  usedBy: ["/deployment/keys"],
});

export const listProvenance = defineEndpoint<ListResponse<ProvenanceRow>>({
  id: "deployment.listProvenance",
  method: "GET",
  path: "/admin/v1/deployment/provenance",
  layer: "bedrock",
  kind: "list",
  summary: "Every component and model with its licence, source, checksum and scan date.",
  response: "ListResponse<ProvenanceRow>",
  usedBy: ["/deployment/provenance"],
});

export const exportProvenance = defineEndpoint<ActionResult, ActionRequest>({
  id: "deployment.exportProvenance",
  method: "POST",
  path: "/admin/v1/deployment/provenance/actions/export",
  layer: "bedrock",
  kind: "action",
  summary: "Export the provenance register as CSV and signed PDF.",
  response: "ActionResult",
  request: "ActionRequest",
  usedBy: ["/deployment/provenance"],
});

export const getBackups = defineEndpoint<BackupsView>({
  id: "deployment.getBackups",
  method: "GET",
  path: "/admin/v1/deployment/backups",
  layer: "bedrock",
  kind: "get",
  summary: "Backup schedule, recovery point and time, recent backups and restore tests, and any drill scheduled.",
  response: "BackupsView",
  usedBy: ["/deployment/backup"],
});
