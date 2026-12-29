// Request and response shapes for the Assistants endpoints (layer: weave). Connectors given to an
// assistant are in ./connectors. Modelled on the utinix-admin mockup.
import type { KeyValue, ListResponse, Stat } from "./common";

export type AssistantStage = "Live" | "Pilot" | "In testing" | "Not started";

/** A person who can own an assistant. */
export interface OwnerChoice {
  id: string;
  name: string;
  department: string;
}

/** One assistant in the library. */
export interface AssistantRow {
  id: string;
  name: string;
  description: string;
  department: string;
  ownerId: string;
  owner: string;
  changed: string;
  /** People who used it in the last 30 days; 0 when not in use. */
  users: number;
  /** Correct on its test set, percent; 0 when never tested. */
  score: number;
  status: AssistantStage;
  version: number;
}

/** Assistants › Library, with the stage counts, filters and the figures for the other tabs. */
export interface AssistantsView extends ListResponse<AssistantRow> {
  stages: { stage: AssistantStage; count: number; note: string }[];
  departments: string[];
  owners: OwnerChoice[];
  /** Library assistants not yet started, which a new assistant can start from. */
  templates: string[];
  staffBuilt: number;
  ownerChangesWaiting: number;
}

/** Body of POST /admin/v1/assistants. from is a template name, or empty for a blank assistant. */
export interface AssistantCreate {
  from: string;
  name: string;
  department: string;
  ownerId: string;
}

/** The release-gate scorecard of an assistant's latest test run. */
export interface Scorecard {
  version: string;
  date: string;
  metrics: { label: string; value: number; gate: number; pass: boolean }[];
  leaks: number;
  p95: number;
  p95Gate: number;
  pass: boolean;
  /** One sentence, such as “HR Policy: 94% correct, 0 permission leaks, ready for the next stage.” */
  summary: string;
  signedOffBy: string;
}

export interface PromptVersion {
  version: string;
  label: "production" | "staging" | "";
  author: string;
  date: string;
  change: string;
  score: number | null;
}

/** A collection the assistant may search. index is the collection's position in Knowledge. */
export interface AssistantCollection {
  index: number;
  name: string;
  documents: number;
  owner: string;
  ownerId: string;
  verified: number;
  /** Who can find it, e.g. "All staff" or "Confidential · 1 group + 2 named". */
  who: string;
  /** Departments of those groups, e.g. "Commercial, Customer Care +3 more"; empty for all staff. */
  whoDepartments: string;
  used: boolean;
}

export interface OwnerChange {
  index: number;
  assistantId: string;
  assistant: string;
  ownerId: string;
  owner: string;
  when: string;
  change: string;
  kind: string;
  status: string;
  check: string;
}

/** Everything one assistant's tabs show. */
export interface AssistantDetail extends AssistantRow {
  stats: Stat[];
  config: (KeyValue & { to?: string })[];
  instructions: string;
  agents: { id: string; name: string; status: string }[];
  ownerChanges: OwnerChange[];
  owners: OwnerChoice[];
  prompts: PromptVersion[];
  /** The draft's added instruction, shown as a diff against production. */
  promptDiff: { from: string; to: string; lines: { text: string; added: boolean }[] };
  collections: AssistantCollection[];
  checks: { name: string; mode: string }[];
  topics: { allowed: string; refuse: string };
  scorecard: Scorecard | null;
  testSetId: string | null;
  audience: { group: string; members: number; department: string }[];
  audiencePeople: number;
  groupsByDepartment: { department: string; groups: { name: string; members: number; office: string; added: boolean }[] }[];
  /** The stage a promotion would move to; null when already live. */
  nextStage: AssistantStage | null;
}

/** Body of PATCH /admin/v1/assistants/{assistantId}. */
export interface AssistantUpdate {
  ownerId?: string;
}

/** Body of PUT /admin/v1/assistants/{assistantId}/instructions-draft. */
export interface InstructionsDraft {
  instructions: string;
}

/** Body of PUT /admin/v1/assistants/{assistantId}/collections/{index}. */
export interface CollectionUse {
  used: boolean;
}

/** Body of POST /admin/v1/assistants/{assistantId}/audience. */
export interface AudienceAdd {
  groups: string[];
}

// ---------- staff-built and owner changes ----------

export interface StaffAssistant {
  index: number;
  name: string;
  builderId: string;
  builder: string;
  sharedWith: string;
  uses: number;
  status: string;
  knowledge: string;
  tools: string;
}

export interface StaffAssistantsView extends ListResponse<StaffAssistant> {
  stats: Stat[];
}

/** Body of POST /admin/v1/assistants/staff-built/{index}/decision. */
export interface StaffDecision {
  status: "Published" | "Rejected" | "Private";
}

export interface OwnerRule {
  index: number;
  change: string;
  owner: boolean;
  withoutIt: boolean;
}

export interface OwnerChangesView {
  stats: Stat[];
  waiting: OwnerChange[];
  published: OwnerChange[];
  rules: OwnerRule[];
}

/** Body of POST /admin/v1/assistants/owner-changes/{index}/decline. */
export interface OwnerChangeDecline {
  reason: string;
}

/** Body of PATCH /admin/v1/assistants/owner-rules/{index}. */
export interface OwnerRuleUpdate {
  owner?: boolean;
  withoutIt?: boolean;
}
