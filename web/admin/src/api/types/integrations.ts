// Request and response shapes for the Integrations endpoints (layer: relay).
// Modelled on the utinix-admin mockup; owned by hand. Names and numbers are illustrative.
// The tool library shapes live in ./assistants.
import type { KeyValue } from "./common";

export type ConnectorKind = "Sign-in" | "Search" | "Lookup" | "Actions" | "Channel" | "Notify" | "Export";

export interface InstalledRow {
  id: string;
  name: string;
  category: string;
  kinds: ConnectorKind[];
  health: string;
  sync: string;
  runsAs: string;
  /** "Approval" when writes wait for a person; otherwise read-only. */
  writes: string;
}


export interface ConnectorDetail {
  row: InstalledRow;
  problem: string | null;
  details: KeyValue[];
  availableTo: string[];
}

export interface ConnectorAction {
  action: "renew" | "test" | "disable" | "enable";
}

export interface CatalogItem {
  name: string;
  kinds: ConnectorKind[];
  installed: boolean;
}

export interface CatalogCategory {
  name: string;
  count: number;
  description: string;
  items: CatalogItem[];
}

export interface CatalogView {
  total: number;
  categories: CatalogCategory[];
  shown: number;
}

/** Writes always wait for approval; that cannot be turned off here. */
export interface ConnectorInstall {
  name: string;
  category: string;
  address: string;
  credentials: string;
  availableTo: string;
}

export interface ApprovalItem {
  id: string;
  requestedBy: string;
  assistant: string;
  action: string;
  system: string;
  preview: string;
  when: string;
}

/** The requester can never approve their own action (I-8). */
export interface ApprovalDecision {
  decision: "approve" | "reject";
}

export interface ChannelRow {
  id: string;
  name: string;
  how: string;
  assistants: string;
  users: number;
  status: string;
}

export interface ChannelsView {
  items: ChannelRow[];
  lowBandwidth: boolean;
  assistantChoices: string[];
}

export interface ChannelsSettings {
  lowBandwidth: boolean;
}

export interface ChannelUpdate {
  assistants: string[];
  languages: string;
}

export interface AutomationRow {
  id: string;
  portal: string;
  flow: string;
  ladder: number;
  runs: number;
  success: number | null;
  approver: string;
  status: string;
}

export interface AutomationView {
  ladder: string[];
  items: AutomationRow[];
}

export interface ProcedureRecord {
  portal: string;
  flow: string;
  steps: string;
}

export interface McpServerRow {
  id: string;
  name: string;
  address: string;
  tools: number;
  health: string;
  review: string;
  availableTo: string;
  /** The connector page, once the server is connected. */
  connectorId: string | null;
}

export interface McpServerDetail {
  row: McpServerRow;
  tools: { name: string; kind: ConnectorKind; permission: string }[];
}


export interface McpReview {
  decision: "approve" | "reject" | "rescan";
}
