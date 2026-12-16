// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Request and response shapes for the Deployment endpoints (layer: bedrock).
import type { Stat, KeyValue, ListItem } from "./common";

/** Everything Deployment › Environment shows apart from its tables. */
export interface EnvironmentSummary {
  stats: Stat[];
  sitesItems: ListItem[];
  encryptionDetails: KeyValue[];
}

/** A row of the "Platform layers" table on Deployment › Environment. */
export interface PlatformLayersRow {
  id: string;
  layer: string;
  does: string;
  version: string;
  instances: string;
  health: string;
}

/** Editable settings on Deployment › Network zone. */
export interface NetworkSettings {
  airGapMode: boolean;
}

/** Everything Deployment › Network zone shows apart from its tables. */
export interface NetworkSummary {
  items: ListItem[];
  settings: NetworkSettings;
}

/** A row of the "Allowed flows" table on Deployment › Network zone. */
export interface AllowedFlowsRow {
  id: string;
  from: string;
  to: string;
  ports: string;
  rule: string;
}

/** A row of the "Updates" table on Deployment › Updates. */
export interface UpdatesRow {
  id: string;
  bundle: string;
  released: string;
  signature: string;
  contents: string;
  status: string;
}

/** Editable settings on Deployment › Keys & secrets. */
export interface KeysSettings {
  rotateCredentialsAutomatically: boolean;
  requireTwoPeopleExport: boolean;
}

/** Everything Deployment › Keys & secrets shows apart from its tables. */
export interface KeysSummary {
  settings: KeysSettings;
}

/** A row of the "Keys & secrets" table on Deployment › Keys & secrets. */
export interface KeysRow {
  id: string;
  secret: string;
  type: string;
  used: string;
  lastRotated: string;
}

/** A row of the "Provenance register" table on Deployment › Provenance register. */
export interface ProvenanceRow {
  id: string;
  component: string;
  version: string;
  licence: string;
  source: string;
  checksum: string;
  scanned: string;
}

/** Everything Deployment › Backup & DR shows apart from its tables. */
export interface BackupSummary {
  stats: Stat[];
}

/** A row of the "Backup & DR" table on Deployment › Backup & DR. */
export interface BackupRow {
  id: string;
  backup: string;
  started: string;
  size: string;
  where: string;
  result: string;
}
