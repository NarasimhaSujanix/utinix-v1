// The /admin/v1/read-quality routes (Lens, KN-06). Like ./ingestions they always reach the real
// API. Types mirror contracts/openapi/admin.yaml by hand until the client is generated.
import { apiFetch, buildPath } from "../client";
import type { IngestionAccepted, IngestionStatus } from "./ingestions";

export type ReadProblem =
  | "not_read" | "script_not_read" | "unsure" | "table_numbers" | "table_unchecked" | "picture_not_read";

export type ReadKind = "typed" | "scanned" | "spreadsheet" | "document";

export interface ReadQualityCollection {
  collection_id: string;
  name: string;
  documents: number;
  /** Percent, rounded down. Absent when nothing in the collection has a reading. */
  quality?: number;
  parts: number;
  clean: number;
  tables: number;
  tables_clean: number;
  to_check: number;
}

export interface ReadConcern {
  /** Absent when the file has no pages to name. */
  page?: number;
  problem: ReadProblem;
}

/** How sure the readers were, in counts and codes: never a word of the document (I-1). */
export interface Reading {
  /** The job that read the file; the one to accept. */
  job_id: string;
  kind: ReadKind;
  pages?: number;
  quality: number;
  parts: number;
  clean: number;
  tables: number;
  tables_clean: number;
  scripts: string[];
  concerns: ReadConcern[];
  accepted_at?: string;
}

export interface ReadQualityDocument {
  /** The document's newest job. */
  job: IngestionStatus;
  title?: string;
  /** The newest file's name, masked at upload. */
  file_name?: string;
  version_no?: number;
  in_force: boolean;
  reading?: Reading;
}

/** Every key starts with "readQuality": an owner's answer makes all of them stale. */
export const readQualityKeys = {
  all: ["readQuality"] as const,
  collections: ["readQuality", "collections"] as const,
  documents: (collectionId: string) => ["readQuality", "documents", collectionId] as const,
};

export const listReadQuality = () =>
  apiFetch<{ items: ReadQualityCollection[] }>("GET", "/admin/v1/read-quality/collections");

/** `limit` is 1 to 500. */
export const getCollectionReadQuality = (collectionId: string, limit: number) =>
  apiFetch<{ items: ReadQualityDocument[] }>(
    "GET",
    buildPath("/admin/v1/read-quality/collections/{collection_id}", { collection_id: collectionId }),
    { query: { limit } },
  );

/** Knowledge owners and platform admins only. `jobId` is the reading's. */
export const acceptReading = (jobId: string) =>
  apiFetch<undefined>("POST", buildPath("/admin/v1/read-quality/jobs/{job_id}/accept", { job_id: jobId }));

/**
 * Knowledge owners and platform admins only. People search the old passages until the new reading
 * has succeeded. A 409 `ApiError` has `code` `document_busy` or `version_ended`.
 */
export const rereadDocument = (jobId: string) =>
  apiFetch<IngestionAccepted>("POST", buildPath("/admin/v1/read-quality/jobs/{job_id}/reread", { job_id: jobId }));
