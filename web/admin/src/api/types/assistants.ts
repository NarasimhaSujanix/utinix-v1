// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Request and response shapes for the Assistants endpoints (layer: weave).
import type { Stat, KeyValue, ListItem } from "./common";

/** Editable settings on Assistants › Library. */
export interface LibrarySettings {
  n2020: string;
  n20202: string;
}

/** Everything Assistants › Library shows apart from its tables. */
export interface LibrarySummary {
  settings: LibrarySettings;
}

/** A row of the "Library" table on Assistants › Library. */
export interface LibraryRow {
  id: string;
  assistant: string;
  assistantNote: string;
  department: string;
  owner: string;
  ownerLink: string;
  lastChanged: string;
  users30d: string;
  testScore: string;
  status: string;
  to: string;
}

/** Editable settings on Assistants › Staff-built. */
export interface StaffSettings {
  requireApprovalPublish: boolean;
  runSharedRedTeam: boolean;
}

/** Everything Assistants › Staff-built shows apart from its tables. */
export interface StaffSummary {
  stats: Stat[];
  settings: StaffSettings;
}

/** A row of the "Staff-built" table on Assistants › Staff-built. */
export interface StaffRow {
  id: string;
  assistant: string;
  built: string;
  shared: string;
  knowledge: string;
  tools: string;
  uses: string;
  status: string;
}

/** Everything Assistants › Owner changes shows apart from its tables. */
export interface OwnersSummary {
  stats: Stat[];
}

/** A row of the "Waiting for IT" table on Assistants › Owner changes. */
export interface WaitingRow {
  id: string;
  assistant: string;
  assistantLink: string;
  owner: string;
  ownerLink: string;
  change: string;
  changeNote: string;
  kind: string;
}

/** A row of the "Published by owners" table on Assistants › Owner changes. */
export interface PublishedOwnersRow {
  id: string;
  assistant: string;
  assistantLink: string;
  owner: string;
  ownerLink: string;
  change: string;
  changeNote: string;
  releaseCheck: string;
  when: string;
}

/** A row of the "What owners can change" table on Assistants › Owner changes. */
export interface OwnersCanChangeRow {
  id: string;
  change: string;
  ownerCanMake: boolean;
  goesLiveWithout?: boolean;
}

/** Everything Assistant › overview shows apart from its tables. */
export interface AssistantOverviewView {
  title?: string;
  subtitle?: string;
  badges?: string[];
  stats?: Stat[];
  configurationDetails?: KeyValue[];
  ownerItems?: ListItem[];
  text?: string;
  recentOwnerChangesItems?: ListItem[];
}

/** Everything Assistant › prompts shows apart from its tables. */
export interface AssistantPromptsView {
  title?: string;
  subtitle?: string;
  badges?: string[];
  text?: string;
}

/** A row of the "assistant-prompts" table on Assistant › prompts. */
export interface AssistantPromptsRow {
  id: string;
  version?: string;
  label?: string;
  author?: string;
  date?: string;
  change?: string;
  testScore?: string;
}

/** Everything Assistant › knowledge shows apart from its tables. */
export interface AssistantKnowledgeView {
  title?: string;
  subtitle?: string;
  badges?: string[];
  text?: string;
}

/** A row of the "assistant-knowledge" table on Assistant › knowledge. */
export interface AssistantKnowledgeRow {
  id: string;
  collection?: string;
  collectionLink?: string;
  documents?: string;
  owner?: string;
  ownerLink?: string;
  verifiedCurrent?: string;
  use?: boolean;
}

/** Everything Assistant › tools shows apart from its tables. */
export interface AssistantToolsView {
  title?: string;
  subtitle?: string;
  badges?: string[];
  text?: string;
}

/** A row of the "assistant-tools" table on Assistant › tools. */
export interface AssistantToolsRow {
  id: string;
  tool?: string;
  system?: string;
  systemLink?: string;
  kind?: string;
  permission?: string;
  on?: boolean;
}

/** Everything Assistant › guardrails shows apart from its tables. */
export interface AssistantGuardrailsView {
  title?: string;
  subtitle?: string;
  badges?: string[];
  checksAppliedItems?: ListItem[];
  text?: string;
  text2?: string;
}

/** Everything Assistant › tests shows apart from its tables. */
export interface AssistantTestsView {
  title?: string;
  subtitle?: string;
  badges?: string[];
  scorecardTenderBidAssistant?: string;
  text?: string;
  text2?: string;
  scorecardTenderBidAssistant2?: ListItem[];
  text3?: string;
  text4?: string;
  scorecardTenderBidAssistant3?: ListItem[];
  text5?: string;
  text6?: string;
  scorecardTenderBidAssistant4?: ListItem[];
  text7?: string;
  text8?: string;
  scorecardTenderBidAssistant5?: ListItem[];
  text9?: string;
  text10?: string;
  scorecardTenderBidAssistant6?: ListItem[];
  text11?: string;
  text12?: string;
  text13?: string;
}

/** Editable settings on Assistant › rollout. */
export interface AssistantRolloutSettings {
  commercialCo?: boolean;
  commercialDiv4?: boolean;
  hrCo?: boolean;
  hrContract?: boolean;
  oMDiv2?: boolean;
  oMField?: boolean;
  revenueCircle2?: boolean;
  financeCo?: boolean;
}

/** Everything Assistant › rollout shows apart from its tables. */
export interface AssistantRolloutView {
  title?: string;
  subtitle?: string;
  badges?: string[];
  stageItems?: ListItem[];
  text?: string;
  settings?: AssistantRolloutSettings;
}
