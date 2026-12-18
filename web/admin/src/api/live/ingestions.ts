// The /admin/v1/ingestions routes, the first admin endpoints the backend serves (Lens, AD-KN-13).
// Unlike src/api/endpoints, these are not in the mock registry: they always reach the real API.
// Types mirror contracts/openapi/admin.yaml by hand until `make contracts` generates the client
// into @utinix/shared (web/AGENTS.md); keep them in step with the YAML.
import { apiFetch, buildPath } from "../client";

export type IngestionState = "pending" | "running" | "succeeded" | "failed" | "quarantined";

export type FailureReason =
  | "unsupported_type" | "empty_document" | "corrupt" | "encrypted" | "too_large"
  | "undecodable" | "injection_suspected" | "extraction_failed" | "dependency_unavailable";

export interface IngestionRequest {
  collection_id: string;
  /** A stored object's id. Upload is not in the contract yet; `utinix lens add` creates one. */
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
}

export interface IngestionStatus {
  job_id: string;
  collection_id: string;
  state: IngestionState;
  chunk_count: number;
  failures: IngestionFailure[];
}

export interface QuarantineList { items: IngestionStatus[] }

/** `idempotencyKey` stays the same for one draft, so a retry never queues the document twice. */
export const createIngestion = (body: IngestionRequest, idempotencyKey: string) =>
  apiFetch<IngestionAccepted>("POST", "/admin/v1/ingestions", { body, idempotencyKey });

export const getIngestion = (jobId: string) =>
  apiFetch<IngestionStatus>("GET", buildPath("/admin/v1/ingestions/{job_id}", { job_id: jobId }));

/** `limit` is 1 to 200. Auditors may read this list; only knowledge owners and admins may ingest. */
export const listQuarantined = (limit: number) =>
  apiFetch<QuarantineList>("GET", "/admin/v1/ingestions/quarantine", { query: { limit } });

/** Polling stops once the worker is not holding the job. `failed` may be retried by the worker. */
export const isSettled = (state: IngestionState) => state !== "pending" && state !== "running";
