// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Request and response shapes for the Knowledge endpoints (layer: vault).
import type { Stat, BreakdownItem, KeyValue, ListItem } from "./common";

/** Everything Knowledge › Collections shows apart from its tables. */
export interface CollectionsSummary {
  stats: Stat[];
}

/** A row of the "Collections" table on Knowledge › Collections. */
export interface CollectionsRow {
  id: string;
  collection: string;
  collectionStatus?: string;
  department: string;
  owner: string;
  docs: string;
  source: string;
  refresh: string;
  status: string;
  to: string;
}

/** A row of the "Content gaps" table on Knowledge › Content gaps. */
export interface GapsRow {
  id: string;
  questionTheme: string;
  assistant: string;
  asked: string;
  likelyCause: string;
  owner: string;
}

/** Editable settings on Knowledge › Search settings. */
export interface RetrievalSettings {
  balanceMeaningVsExact: number;
  passageSize: string;
  passagesRetrievedKept: string;
  searchModel: string;
  reRanker: string;
  rankDocumentsMarkedCurrent: boolean;
  preferNewerCirculars: boolean;
  excludeReplacedDocumentsAnswers: boolean;
  searchEnglishHindiBengali: boolean;
  sayNotFoundBelow: string;
  as: string;
  question: string;
}

/** Everything Knowledge › Search settings shows apart from its tables. */
export interface RetrievalSummary {
  settings: RetrievalSettings;
}

/** Editable settings on Knowledge › Sensitive content. */
export interface SensitiveSettings {
  aadhaarPanDocumentsShared: boolean;
  salaryPayDataOutside: boolean;
  boardPapersOutsideSecretariat: boolean;
  bulkConsumerDataMore: boolean;
  bankDetailsVendorDocuments: boolean;
}

/** Everything Knowledge › Sensitive content shows apart from its tables. */
export interface SensitiveSummary {
  stats: Stat[];
  settings: SensitiveSettings;
}

/** A row of the "Sensitive content" table on Knowledge › Sensitive content. */
export interface SensitiveRow {
  id: string;
  document: string;
  collection: string;
  wasFound: string;
  shared: string;
  risk: string;
  status: string;
}

/** Editable settings on Knowledge › new. */
export interface NewSettings {
  name: string;
  whatIsInIt: string;
  department: string;
  knowledgeOwner: string;
}

/** Everything Knowledge › new shows apart from its tables. */
export interface NewSummary {
  settings: NewSettings;
}

/** Everything Collection › overview shows apart from its tables. */
export interface CollectionOverviewView {
  title?: string;
  subtitle?: string;
  stats?: Stat[];
  text?: string;
  text2?: string;
  readingQuality?: BreakdownItem[];
  readingQualityItems?: ListItem[];
  aboutDetails?: KeyValue[];
  text3?: string;
  text4?: string;
  text5?: string;
  text6?: string;
}

/** A row of the "Waiting for review" table on Collection › overview. */
export interface CollectionWaitingReviewRow {
  id: string;
  document?: string;
  documentStatus?: string;
  why?: string;
}

/** Editable settings on Collection › documents. */
export interface CollectionDocumentsSettings {
  indexedNeedsReviewHeld?: string;
}

/** Everything Collection › documents shows apart from its tables. */
export interface CollectionDocumentsView {
  title?: string;
  subtitle?: string;
  settings?: CollectionDocumentsSettings;
}

/** A row of the "collection-documents" table on Collection › documents. */
export interface CollectionDocumentsRow {
  id: string;
  document?: string;
  documentNote?: string;
  documentStatus?: string;
  whereCame?: string;
  version?: string;
  effective?: string;
  pages?: string;
  readQuality?: string;
  readQualityPct?: number;
  status?: string;
}

/** Everything Collection › sources shows apart from its tables. */
export interface CollectionSourcesView {
  title?: string;
  subtitle?: string;
  text?: string;
  detailsDetails?: KeyValue[];
}

/** Everything Collection › quality shows apart from its tables. */
export interface CollectionQualityView {
  title?: string;
  subtitle?: string;
  text?: string;
  stats?: Stat[];
  scriptsFoundItems?: ListItem[];
  labelsEveryPassageItems?: ListItem[];
  text2?: string;
}

/** A row of the "Pages that need attention" table on Collection › quality. */
export interface CollectionPagesThatNeedAttentionRow {
  id: string;
  document?: string;
  pages?: string;
  problem?: string;
}

/** A row of the "By kind of document" table on Collection › quality. */
export interface CollectionKindDocumentRow {
  id: string;
  kind?: string;
  documents?: string;
  readCleanly?: string;
  readCleanlyPct?: number;
  tablesRecovered?: string;
  tablesRecoveredPct?: number;
}

/** Everything Collection › syncs shows apart from its tables. */
export interface CollectionSyncsView {
  title?: string;
  subtitle?: string;
}

/** A row of the "collection-syncs" table on Collection › syncs. */
export interface CollectionSyncsRow {
  id: string;
  when?: string;
  source?: string;
  added?: string;
  changed?: string;
  removed?: string;
  failed?: string;
  failedTrend?: "up" | "down";
  took?: string;
}

/** Editable settings on Collection › access. */
export interface CollectionAccessSettings {
  mirrorEachSourcePermissions?: boolean;
  mirrorEachSourcePermissions2?: boolean;
  mirrorEachSourcePermissions3?: boolean;
  personalData?: string;
  assistantOwnersCanAdd?: boolean;
}

/** Everything Collection › access shows apart from its tables. */
export interface CollectionAccessView {
  title?: string;
  subtitle?: string;
  personalDataSensitivityItems?: ListItem[];
  settings?: CollectionAccessSettings;
}

/** Editable settings on Collection › settings. */
export interface CollectionSettingsSettings {
  readingProfile?: string;
  refresh?: string;
}

/** Everything Collection › settings shows apart from its tables. */
export interface CollectionSettingsView {
  title?: string;
  subtitle?: string;
  text?: string;
  text2?: string;
  text3?: string;
  text4?: string;
  settings?: CollectionSettingsSettings;
}
