// Deployment (prototype p3): environment, network zone and air-gap, signed update bundles, keys
// and secrets, provenance and backups, answered from the shared demo model.
import type { ActionResult, ListResponse } from "../../api/types/common";
import type { BackupsView, EnvironmentView, NetworkView, ProvenanceRow, SecretsView, UpdateRow } from "../../api/types/deployment";
import { D } from "../model/db";
import { slug, type Computed } from "./types";

type ComponentTuple = [string, string, string];
type FlowTuple = [string, string, string, string];
/** bundle, released, signature, contents, status */
type UpdateTuple = [string, string, string, string, string];
type ProvTuple = [string, string, string, string, string, string];

const ok = (message: string): ActionResult => ({ ok: true, message });
const updates = () => D.updates as UpdateTuple[];

const INSTANCES = [3, 2, 2, 2, 3, 1, 3, 2, 1, 2, 2, 1, 2, 1];

const getEnvironment: Computed = (): EnvironmentView => ({
  stats: [
    { label: "Sizing tier · active + standby", value: "Enterprise", tone: "pri", icon: "server" },
    { label: "Availability, 90 days", value: "99.96%", tone: "ok", icon: "check" },
    { label: "No route to SCADA or ADMS", value: "IT zone", tone: "sec", icon: "lock" },
    { label: "Installed bundle", value: updates().filter((u) => u[4] === "Installed").map((u) => u[0]).sort().at(-1) ?? "—", tone: "warn", icon: "dl" },
  ],
  sites: [
    { name: "Primary data centre", note: "India · 3 app nodes, 3 GPU servers, database cluster", health: "Healthy" },
    { name: "Standby site", note: "India · warm standby, replicated every 5 min", health: "Healthy" },
  ],
  encryption: [
    { label: "In transit", value: "TLS 1.3 everywhere" },
    { label: "At rest", value: "AES-256, keys held by you" },
    { label: "Key store", value: "Your HSM-backed vault" },
  ],
  layers: (D.components as ComponentTuple[]).map((c, i) => ({ id: slug(c[0]), layer: c[0], does: c[1], version: c[2], instances: INSTANCES[i] ?? 1, health: i === 6 ? "Busy" : "Healthy" })),
});

const airGap: NetworkView["airGap"] = "Off";

const getNetwork: Computed = (): NetworkView => ({ airGap, flows: (D.fw as FlowTuple[]).map((f, i) => ({ id: `f${String(i)}`, from: f[0], to: f[1], ports: f[2], rule: f[3] })) });


const listUpdates: Computed = (): ListResponse<UpdateRow> => {
  const items = updates().map((u) => ({ id: slug(u[0]), bundle: u[0], released: u[1], signature: u[2], contents: u[3], status: u[4] }));
  return { items, total: items.length };
};



const SECRETS: [string, string, string, string][] = [
  ["Database encryption key", "Encryption key", "Vault, Pulse", "Oct 1"],
  ["Gateway signing key", "Signing key", "Conduit", "Nov 15"],
  ["SAP IS-U service token", "Credential", "Relay", "Dec 11 (expired)"],
  ["ServiceNow OAuth client", "Credential", "Relay", "Nov 30"],
  ["SMS gateway API credential", "Credential", "Relay", "Sep 12"],
  ["Backup encryption key", "Encryption key", "Bedrock", "Oct 1"],
];
const secretsState = { autoRotate: true };

const listSecrets: Computed = (): SecretsView => ({
  items: SECRETS.map((s) => ({ id: slug(s[0]), name: s[0], type: s[1], usedBy: s[2], lastRotated: s[3], expired: s[3].includes("expired") })),
  autoRotate: secretsState.autoRotate,
});



const listProvenance: Computed = (): ListResponse<ProvenanceRow> => {
  const items = (D.prov as ProvTuple[]).map((p) => ({ id: slug(p[0]), component: p[0], version: p[1], licence: p[2], source: p[3], checksum: p[4], scanned: p[5] }));
  return { items, total: items.length };
};

const drill: string | null = null;

const getBackups: Computed = (): BackupsView => ({
  stats: [
    { label: "Full backup at 01:00", value: "Nightly", tone: "pri", icon: "archive" },
    { label: "Recovery point (RPO)", value: "5 min", tone: "sec", icon: "retry" },
    { label: "Recovery time (RTO)", value: "30 min", tone: "ok", icon: "clock" },
    { label: "Last restore test", value: "Nov 18", tone: "warn", icon: "check" },
  ],
  items: [
    { id: "b1", backup: "Full", started: "Dec 11 01:00", size: "412 GB", where: "Standby site", result: "Valid" },
    { id: "b2", backup: "Full", started: "Dec 10 01:00", size: "409 GB", where: "Standby site", result: "Valid" },
    { id: "b3", backup: "Restore test", started: "Nov 18 22:00", size: "—", where: "Isolated network", result: "Valid" },
  ],
  drill,
});


export const deploymentHandlers: Record<string, Computed> = {
  "deployment.getEnvironment": getEnvironment,
  "deployment.getNetwork": getNetwork,
  "deployment.listUpdates": listUpdates,
  "deployment.listSecrets": listSecrets,
  "deployment.listProvenance": listProvenance,
  "deployment.exportProvenance": () => ok("Register exported (CSV + signed PDF)"),
  "deployment.getBackups": getBackups,
};
