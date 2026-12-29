// Request and response shapes for connectors and their tools (layer: relay). Modelled on the
// utinix-admin mockup of 22 Dec 2026 (conn.js, p18.js); owned by hand. Names and numbers are illustrative.
//
// IT connects a system once. Utinix discovers its operations and makes one tool per operation,
// sorted by kind: Read (on), Write (on, the person confirms first), Risky (off until IT turns it on).
// IT then gives a connector to an assistant, an agent, all staff, a group or a person, with all
// tools or selected tools. Every call runs as the person asking (I-2), and writes still go through
// an approved ActionRequest (I-8).
import type { Stat } from "./common";

export type ToolKind = "read" | "write" | "risky";

/** user: each person's own sign-in is passed through. service: one vault account, limited to the person's office and department. */
export type ConnectorIdentity = "user" | "service";

/** What happens to tools Utinix finds later: wait for review, or turn new read tools on. */
export type NewToolsRule = "review" | "auto-read";

/**
 * Who a connector is given to. `assistant:<id>`, `agent:<id>`, `all` (all staff),
 * `group:<name>` or `user:<id>`. Groups and people get the tools in their own chats.
 */
export type GrantTarget = string;

export interface Tool {
  id: string;
  connectorId: string;
  name: string;
  does: string;
  kind: ToolKind;
  on: boolean;
  /** Writes: the person confirms before it runs. Risky tools always ask. */
  confirm: boolean;
  /** Level 3 and 4 agents may run this write without asking their owner, within the daily limit. */
  unattended: boolean;
  /** Calls per person per day. */
  limit: number;
  /** Fields hidden before the model sees the result, on top of the guardrails. */
  masked: string[];
  /** Set while a newly found tool waits for review, e.g. "Added by the server on Dec 18". */
  fresh: string | null;
  /** Plain words for what happens when it is called. */
  rule: string;
}

export interface ConnectorSummary {
  id: string;
  name: string;
  short: string;
  category: string;
  identity: ConnectorIdentity;
  identityLabel: string;
  custom: boolean;
  /** A custom server submitted but not yet reviewed: it cannot be given to anyone. */
  pending: boolean;
  health: string;
}

/** A row on Integrations › Connectors. Systems that make no tools (sign-in, knowledge sources, log export) are listed too. */
export interface ConnectorListRow {
  id: string;
  name: string;
  short: string;
  /** The connector page to open; null for systems that make no tools. */
  connectorId: string | null;
  /** Set for systems that make no tools: the old installed-connector panel opens instead. */
  installedId: string | null;
  mcp: boolean;
  tools: string;
  hasNewTools: boolean;
  runsAs: string;
  givenTo: string;
  health: string;
}

export interface ConnectorsView {
  stats: Stat[];
  /** Tools found since the last review, still off. */
  newTools: { count: number; connectors: string[] };
  items: ConnectorListRow[];
}

export interface GrantedTool {
  id: string;
  name: string;
  kind: ToolKind;
  on: boolean;
  /** What happens when this target calls it, e.g. "Asks Priya first" for an agent. */
  rule: string;
}

/** One connector given to one target. */
export interface GrantRow {
  to: GrantTarget;
  /** The assistant, agent, group or person, or "All staff". */
  label: string;
  /** Department of a group; status of an assistant; level of an agent. */
  note: string;
  people: number;
  connector: ConnectorSummary;
  all: boolean;
  tools: GrantedTool[];
  /** Selected tools IT has since switched off. */
  offCount: number;
}

export interface ConnectorView {
  connector: ConnectorSummary & {
    how: string;
    address: string;
    credentials: string;
    callsToday: number;
    newTools: NewToolsRule;
    lastCheck: string;
    usage: string;
  };
  tools: Tool[];
  assistants: GrantRow[];
  people: GrantRow[];
  agents: GrantRow[];
  /** Set when the same system is also read into collections, with its own read-only account. */
  knowledgeSource: { readsWith: string; collections: string[] } | null;
  /** A shared account given with all tools to a large group. */
  sharedRisk: string | null;
}

export interface ConnectorUpdate {
  identity?: ConnectorIdentity;
  newTools?: NewToolsRule;
}

export interface ToolUpdate {
  on?: boolean;
  confirm?: boolean;
  unattended?: boolean;
  limit?: number;
  masked?: string[];
}

export interface ToolListRow extends Tool {
  connectorName: string;
  givenTo: string;
}

export interface ToolsView {
  items: ToolListRow[];
  connectors: string[];
}

/** Grants for one target: an assistant's or agent's connectors, or what a group or person has in their own chats. */
export interface GrantsView {
  to: GrantTarget;
  label: string;
  items: GrantRow[];
  /** For a group: connectors every member also has from All staff. */
  fromAllStaff: string[];
}

export interface GrantSet {
  to: GrantTarget;
  connectorId: string;
  /** "all" includes tools IT turns on later. */
  tools: "all" | string[];
}

export interface GrantRemove {
  to: GrantTarget;
  connectorId: string;
}

export interface GiveChoice {
  to: GrantTarget;
  label: string;
}

/** Everything the "Give a connector" dialog needs, for ?connectorId= and ?to= as chosen so far. */
export interface GiveOptions {
  connectors: { id: string; name: string }[];
  assistants: GiveChoice[];
  people: { group: string; options: GiveChoice[] }[];
  /** Tools of the chosen connector, and which the current grant (if any) includes. */
  tools: (GrantedTool & { given: boolean })[];
  existing: { all: boolean; count: number } | null;
  warning: string | null;
  note: string | null;
}

export interface ConnectRequest {
  name: string;
  category: string;
  /** https address inside the network. */
  address: string;
  identity: ConnectorIdentity;
  newTools: NewToolsRule;
  /** A custom MCP server: every tool starts off until reviewed. */
  custom: boolean;
}

export interface ConnectResult {
  connectorId: string;
  tools: Tool[];
  message: string;
}

/** Finish connecting: which of the discovered tools to switch on. */
export interface ToolsOn {
  on: string[];
}

export interface AgentConnectorsView {
  agents: { id: string; name: string; level: number; owner: string; connectors: string }[];
  writes: { id: string; connectorId: string; name: string; connector: string; limit: number; unattended: boolean }[];
}

/** Connectors a person has: in their own chats (and why), inside assistants they use, and given to them directly. */
export interface PersonConnectors {
  own: { connector: string; tools: string[]; via: string[] }[];
  inAssistants: { assistantId: string; assistant: string; connectors: string }[];
  direct: { connectorId: string; connector: string }[];
}
