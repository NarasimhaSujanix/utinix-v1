// The /admin/v1/collections routes (Vault, AD-KN-01/02/03) and the browser upload (AD-KN-17).
// Like ./ingestions, these are not in the mock registry: they always reach the real API, even with
// mocks on. Types mirror contracts/openapi/admin.yaml by hand until `make contracts` generates the
// client into @utinix/shared (web/AGENTS.md); keep them in step with the YAML.
import { apiFetch, buildPath } from "../client";
import type { Stat } from "../types/common";
import type { CollectionDetail, CollectionDoc, CollectionIncludes, CollectionRow, CollectionWizard, FileTypeOption, SourceType, WizardDepartment } from "../types/knowledge";
import { createIngestion, type IngestionAccepted } from "./ingestions";

export type { CollectionDetail, CollectionDoc, CollectionIncludes, CollectionRow, CollectionWizard, FileTypeOption, SourceType, WizardDepartment };

/** GET /admin/v1/collections. Every row's source is the upload source for now. */
export interface CollectionList {
  items: CollectionRow[];
  stats: Stat[];
}

/** `CollectionCreate.duplicates`. */
export type Duplicates = "Keep one copy" | "Keep all";

/** The value of `CollectionCreate.effectiveFrom` that makes every file need its own date. */
export const PER_FILE_DATE = "I set it per file";

/**
 * Body of POST /admin/v1/collections: only the fields the server acts on. Who is asking comes from
 * the session (I-2), never from the body; `ownerId` names the knowledge owner, and the server
 * checks that person holds the knowledge owner or platform admin role.
 */
export interface NewCollection {
  name: string;
  description: string;
  /** Group names from the wizard's `groups`; at least one. Retrieval filters on these (I-5). */
  groups: string[];
  sensitivity: string;
  /** A department id from `departmentOptions`; null for none. */
  department?: string | null;
  /** The knowledge owner's user id from `owners`; null for the creator. */
  ownerId?: string | null;
  /** Labels from `fileTypeOptions`; at least one. */
  fileTypes?: string[];
  /** Comma-separated glob patterns on the file name. */
  exclude?: string | null;
  maxFileMb?: number;
  duplicates?: Duplicates;
  /** One of the wizard's `piiRules`. */
  pii?: string;
  /** One of the wizard's `profiles`. */
  profile?: string;
  /** One of the wizard's `effectiveFrom`. */
  effectiveFrom?: string;
}

/** A document's state in `CollectionDetail.documents[].status`. `note` carries the failure code. */
export type DocumentStatus = "Live" | "Processing" | "Held" | "Quarantined" | "Failed";

/** 201 from POST /admin/v1/uploads (KnowledgeUpload). */
export interface KnowledgeUpload {
  object_ref: string;
  /** The filename for display, with personal identifiers masked (I-6). */
  name: string;
  media_type: string;
  size_bytes: number;
}

/** What the upload accepts: Lens's Knowledge intake (lens/internal/profiles.py, KNOWLEDGE). */
export const INTAKE_ACCEPT = [
  ".pdf", ".docx", ".pptx", ".xlsx", ".txt", ".md", ".csv", ".tsv", ".png", ".jpg", ".jpeg", ".html", ".htm", ".json", ".xml",
].join(",");

/** While a document is Processing, the collection page asks again this often. */
export const PROCESSING_POLL_MS = 5000;

export const collectionKeys = {
  all: ["collections"] as const,
  list: ["collections", "list"] as const,
  wizard: ["collections", "wizard"] as const,
  detail: (collectionId: string) => ["collections", "detail", collectionId] as const,
};

export const listCollections = () => apiFetch<CollectionList>("GET", "/admin/v1/collections");

export const getCollectionWizard = () => apiFetch<CollectionWizard>("GET", "/admin/v1/collections/wizard");

/**
 * Knowledge owners and platform admins. Problems: 400 a field is not valid (name, groups,
 * department, owner, file types, leave-out patterns), 409 the name is taken, 403 not allowed. `idempotencyKey` stays the same for one draft, so a retry never makes two.
 */
export const createCollection = (body: NewCollection, idempotencyKey: string) =>
  apiFetch<CollectionRow>("POST", "/admin/v1/collections", { body, idempotencyKey });

export const getCollection = (collectionId: string) =>
  apiFetch<CollectionDetail>("GET", buildPath("/admin/v1/collections/{collectionId}", { collectionId }));

/** One file, multipart, in the contract's only part, `file`. Storing the same bytes again returns the same `object_ref`. */
export function uploadFile(file: File): Promise<KnowledgeUpload> {
  const body = new FormData();
  body.append("file", file, file.name);
  return apiFetch<KnowledgeUpload>("POST", "/admin/v1/uploads", { body });
}

/**
 * Adding a file to a collection is two calls: store it, then queue it for reading into the
 * collection. `effectiveFrom` (YYYY-MM-DD) is the file's first day in force; a collection that sets
 * the date per file refuses a file without one (422 `effective_date_required`).
 */
export async function addFileToCollection(collectionId: string, file: File, effectiveFrom?: string): Promise<IngestionAccepted> {
  const stored = await uploadFile(file);
  return createIngestion(
    { collection_id: collectionId, object_ref: stored.object_ref, filename: stored.name, ...(effectiveFrom ? { effective_from: effectiveFrom } : {}) },
    crypto.randomUUID(),
  );
}

/** True while any document is still being read, so the page keeps polling. */
export const anyProcessing = (c: Pick<CollectionDetail, "documents">): boolean =>
  c.documents.some((d) => d.status === "Processing");
