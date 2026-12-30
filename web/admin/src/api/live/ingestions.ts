// The /admin/v1/ingestions routes, the first admin endpoints the backend serves (Lens, AD-KN-13).
// Unlike src/api/endpoints, these are not in the mock registry: they always reach the real API.
// Types mirror contracts/openapi/admin.yaml by hand until `make contracts` generates the client
// into @utinix/shared (web/AGENTS.md); keep them in step with the YAML.
import { apiFetch, buildPath } from "../client";

export type IngestionState =
  | "pending"
  | "running"
  | "succeeded"
  | "failed"
  | "quarantined"
  | "held";

export type FailureReason =
  | "unsupported_type" | "empty_document" | "corrupt" | "encrypted" | "too_large"
  | "undecodable" | "injection_suspected" | "extraction_failed" | "dependency_unavailable"
  | "malware_found" | "scanner_unavailable" | "signatures_stale" | "type_not_allowed"
  | "type_mismatch" | "macros_present" | "too_many_pages" | "archive_not_supported"
  | "no_text_found" | "low_quality" | "timeout" | "personal_data";

export interface IngestionRequest {
  collection_id: string;
  /** A stored object's id: `object_ref` from POST /admin/v1/uploads, or `utinix lens add`. */
  object_ref: string;
  doc_family_id?: string | null;
  filename?: string | null;
  /** ISO dates, `YYYY-MM-DD`. */
  effective_from?: string | null;
  effective_to?: string | null;
}

export interface IngestionAccepted { job_id: string; state: IngestionState }

export interface IngestionFailure {
  reason: FailureReason;
  /** A short stable slug, never document content (I-1). */
  detail_code?: string;
  retryable: boolean;
  /** The 1-based pages the failure is about; for a held document, the pages of its doubtful tables. */
  pages?: number[];
}

export interface IngestionStatus {
  job_id: string;
  collection_id: string;
  state: IngestionState;
  chunk_count: number;
  failures: IngestionFailure[];
}

export interface QuarantineList { items: IngestionStatus[] }

export interface HeldList { items: IngestionStatus[] }

/** One table whose numbers two OCR readers did not agree on: a place and counts, never a value (I-1). */
export interface HeldFinding {
  page: number;
  /** Left, top, right, bottom of the table, each a fraction of the page. */
  bbox: [number, number, number, number];
  numbers: number;
  missing: number;
  extra: number;
  substitutions: number;
  unfinished: boolean;
}

export interface HeldFindings {
  job_id: string;
  state: IngestionState;
  /** Present once a knowledge owner decided the held job. Who decided is in the audit trail. */
  decision?: "accepted" | "rejected";
  /** ISO date-time. */
  decided_at?: string;
  findings: HeldFinding[];
}

/** `idempotencyKey` stays the same for one draft, so a retry never queues the document twice. */
export const createIngestion = (body: IngestionRequest, idempotencyKey: string) =>
  apiFetch<IngestionAccepted>("POST", "/admin/v1/ingestions", { body, idempotencyKey });

export const getIngestion = (jobId: string) =>
  apiFetch<IngestionStatus>("GET", buildPath("/admin/v1/ingestions/{job_id}", { job_id: jobId }));

/** `limit` is 1 to 200. Auditors may read this list; only knowledge owners and admins may ingest. */
export const listQuarantined = (limit: number) =>
  apiFetch<QuarantineList>("GET", "/admin/v1/ingestions/quarantine", { query: { limit } });

/** `limit` is 1 to 200. Read by the roles that read the quarantine list. */
export const listHeld = (limit: number) =>
  apiFetch<HeldList>("GET", "/admin/v1/ingestions/held", { query: { limit } });

/** Empty `findings` for a job that was never held. */
export const getIngestionFindings = (jobId: string) =>
  apiFetch<HeldFindings>("GET", buildPath("/admin/v1/ingestions/{job_id}/findings", { job_id: jobId }));

/**
 * Knowledge owners only. The server takes who decided from the session (I-2). A 409 `ApiError` has
 * `code` `not_held`, `version_superseded` or `window_ended`; a 403 may be `self_approval`.
 */
export const acceptHeldIngestion = (jobId: string) =>
  apiFetch<IngestionStatus>("POST", buildPath("/admin/v1/ingestions/{job_id}/accept", { job_id: jobId }));

/** Knowledge owners only. The draft is discarded; a 409 `ApiError` has `code` `not_held`. */
export const rejectHeldIngestion = (jobId: string) =>
  apiFetch<IngestionStatus>("POST", buildPath("/admin/v1/ingestions/{job_id}/reject", { job_id: jobId }));

/** Polling stops once the worker is not holding the job. `failed` may be retried by the worker. */
export const isSettled = (state: IngestionState) => state !== "pending" && state !== "running";
