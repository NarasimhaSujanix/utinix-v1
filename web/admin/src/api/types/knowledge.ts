// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Request and response shapes for the Knowledge endpoints (layer: vault).
import type { ListResponse, Stat } from "./common";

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


// ---- Collections, end to end (prototype p7): the list, the new-collection wizard, and one
// collection with its documents, sources, reading quality, syncs, access and settings.

export type SourceKind = "upload" | "sharepoint" | "gdrive" | "share" | "eoffice" | "web" | "dms" | "snow" | "other";

export interface CollectionRow {
  id: string;
  name: string;
  department: string;
  ownerId: string;
  owner: string;
  docs: number;
  sensitivity: string;
  source: { kind: SourceKind; name: string };
  moreSources: number;
  refresh: string;
  lastSync: string;
  /** True while the first read is still running. */
  reading: boolean;
}

export interface CollectionsView extends ListResponse<CollectionRow> {
  stats: Stat[];
}

export interface SourceType {
  kind: SourceKind;
  label: string;
  description: string;
  /** "Connector ready", "Not connected", or "" for uploads and web pages. */
  connector: string;
}

/** What the new-collection wizard offers. */
export interface CollectionWizard {
  sourceTypes: SourceType[];
  departments: string[];
  owners: { id: string; name: string; department: string }[];
  groups: { name: string; members: number }[];
  fileTypes: string[];
  sensitivities: string[];
  piiRules: string[];
  profiles: string[];
  effectiveFrom: string[];
  schedules: string[];
  sharepointSites: string[];
  sharepointLibraries: string[];
  driveFolders: string[];
  eofficeCategories: string[];
  sampleFiles: string[];
}

/** Body of POST /admin/v1/collections/source-tests. */
export interface SourceTest {
  kind: SourceKind;
  path: string;
}

export interface SourceTestResult {
  ok: boolean;
  message: string;
  files: number;
}

/** Body of POST /admin/v1/connectors/google-drive/actions/connect. Done once by an admin. */
export interface DriveConnect {
  method: "service-account" | "admin-consent";
  domain: string;
  adminEmail: string;
}

export interface NewSource {
  kind: SourceKind;
  path: string;
  files: number;
}

/** Body of POST /admin/v1/collections. */
export interface CollectionCreate {
  name: string;
  description: string;
  department: string;
  ownerId: string;
  sources: NewSource[];
  uploads: string[];
  fileTypes: string[];
  exclude: string;
  access: "Mirror source" | "Groups" | "Named people";
  groups: string[];
  sensitivity: string;
  pii: string;
  ownerUploads: boolean;
  profile: string;
  effectiveFrom: string;
  schedule: string;
}

export interface CollectionSource {
  index: number;
  kind: SourceKind;
  label: string;
  path: string;
  schedule: string;
  last: string;
  status: string;
  files: number;
  permissions: string;
  signsInAs: string;
  /** When the read-only account's credentials next change, e.g. "Certificate valid to 30 Jun 2027"; empty for uploads. */
  credentials: string;
  changeDetection: string;
}

export interface CollectionDoc {
  index: number;
  name: string;
  type: string;
  path: string;
  version: string;
  status: string;
  effective: string;
  pages: number;
  quality: number;
  tables: number;
  note: string;
  /** Who added it from the workspace, when someone did. */
  addedBy: string;
}

export interface FirstRead {
  pct: number;
  total: number;
  stages: { label: string; count: number }[];
  clean: string;
  tables: number;
  lowPages: number;
  held: number;
  failed: number;
}

export interface CollectionDetail {
  id: string;
  name: string;
  department: string;
  ownerId: string;
  owner: string;
  description: string;
  sensitivity: string;
  access: string;
  groups: string[];
  pii: string;
  ownerUploads: boolean;
  profile: string;
  versions: string;
  refresh: string;
  stats: Stat[];
  firstRead: FirstRead | null;
  sources: CollectionSource[];
  documents: CollectionDoc[];
  syncs: { when: string; source: string; added: number; changed: number; removed: number; failed: number; took: string }[];
  /** Assistants that search this collection. */
  usedBy: { id: string; name: string }[];
  quality: {
    stats: Stat[];
    bars: { label: string; value: string; pct: number }[];
    low: { index: number; document: string; pages: string; problem: string; fix: string }[];
    kinds: { kind: string; documents: number; clean: number; tables: number }[];
    scripts: string[];
  };
}

/** Body of POST /admin/v1/collections/{collectionId}/documents. */
export interface DocumentsUpload {
  files: string[];
  effective?: string;
}

/** Body of POST /admin/v1/collections/{collectionId}/sources. */
export interface SourceAdd {
  kind: SourceKind;
}

/** Body of PATCH /admin/v1/collections/{collectionId}/sources/{sourceIndex}. */
export interface SourceUpdate {
  path?: string;
  schedule?: string;
  paused?: boolean;
}

/** Body of POST /admin/v1/collections/{collectionId}/documents/{docIndex}/actions. */
export interface DocumentAction {
  action: "approve" | "reject" | "mask" | "supersede" | "reread";
}

/** Body of POST /admin/v1/collections/{collectionId}/quality/{itemIndex}/actions. */
export interface QualityAction {
  action: "accept" | "fix";
}

/** Body of PATCH /admin/v1/collections/{collectionId}. */
export interface CollectionUpdate {
  access?: string;
  pii?: string;
  profile?: string;
  refresh?: string;
  ownerUploads?: boolean;
}

// ---------- knowledge sources (Knowledge › Sources) ----------

/** A system collections copy documents from, connected once with a read-only account. */
export type KnowledgeSourceKind = "sharepoint" | "gdrive" | "share" | "eoffice" | "dms" | "snow" | "web";

export interface KnowledgeSource {
  kind: KnowledgeSourceKind | "upload";
  name: string;
  about: string;
  connected: boolean;
  /** The read-only account, e.g. "DSPDCL\svc-utinix-read"; empty when not connected. */
  readsWith: string;
  /** What the account is, e.g. "Active Directory account". */
  account: string;
  /** What it may read. */
  scope: string;
  /** Whether each file's permissions are read too, so people only find what they could open. */
  readsPermissions: boolean;
  /** Where the credentials live and when they rotate. The secret itself is never returned. */
  credentials: string;
  lastTest: string;
  collections: { id: string; name: string; documents: number }[];
}

export interface KnowledgeSourcesView {
  items: KnowledgeSource[];
  /** Systems that can still be connected. */
  available: { kind: KnowledgeSourceKind; name: string; about: string }[];
}

/**
 * Body of POST .../knowledge/sources/{kind}/actions/test and PUT .../knowledge/sources/{kind}.
 * `secret` (password, client secret or key) is write-only: it goes straight to the secrets vault.
 */
export interface KnowledgeSourceConnect {
  address: string;
  account: string;
  secret?: string;
  readPermissions: boolean;
}

/** One passage a test search found, in rank order. */
export interface RetrievalHit {
  source: string;
  score: number;
  /** "Current", "Replaced – excluded", "Hidden: sensitive", or empty. */
  note: string;
  /** False when the passage is left out of answers (superseded, sensitive or not permitted). */
  included: boolean;
}

/** Result of POST /admin/v1/knowledge/retrieval/actions/search: what the person would get. */
export interface RetrievalTestResult {
  ok: boolean;
  message: string;
  as: string;
  hits: RetrievalHit[];
}
