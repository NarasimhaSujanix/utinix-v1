// Request and response shapes for the Deployment endpoints (layer: bedrock).
// Modelled on the utinix-admin mockup; owned by hand. Names and numbers are illustrative.
import type { KeyValue, Stat } from "./common";

export interface EnvironmentView {
  stats: Stat[];
  sites: { name: string; note: string; health: string }[];
  encryption: KeyValue[];
  layers: { id: string; layer: string; does: string; version: string; instances: number; health: string }[];
}

/** Air-gap changes need a second security admin, so a request waits before it takes effect. */
export interface NetworkView {
  airGap: "Off" | "On" | "Waiting for second approver";
  flows: { id: string; from: string; to: string; ports: string; rule: string }[];
}


export interface UpdateRow {
  id: string;
  bundle: string;
  released: string;
  signature: string;
  contents: string;
  status: string;
}


export interface SecretRow {
  id: string;
  name: string;
  type: string;
  usedBy: string;
  lastRotated: string;
  expired: boolean;
}

export interface SecretsView {
  items: SecretRow[];
  autoRotate: boolean;
}

export interface ProvenanceRow {
  id: string;
  component: string;
  version: string;
  licence: string;
  source: string;
  checksum: string;
  scanned: string;
}

export interface BackupsView {
  stats: Stat[];
  items: { id: string; backup: string; started: string; size: string; where: string; result: string }[];
  drill: string | null;
}
