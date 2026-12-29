// Plain-language labels and status tones for ingestion states and failure reasons (admin.yaml).
import type { FailureReason, IngestionFailure, IngestionState, IngestionStatus } from "../../api/live/ingestions";

type Tone = "ok" | "warn" | "err" | "pri" | "mut";

export const stateLabel: Record<IngestionState, { label: string; tone: Tone }> = {
  pending: { label: "Waiting", tone: "mut" },
  running: { label: "Reading", tone: "pri" },
  succeeded: { label: "Ready", tone: "ok" },
  failed: { label: "Failed, will retry", tone: "warn" },
  quarantined: { label: "Needs review", tone: "err" },
  held: { label: "Held for review", tone: "warn" },
};

const reasonLabel: Record<FailureReason, string> = {
  unsupported_type: "File type not supported",
  empty_document: "No text found",
  corrupt: "File is damaged",
  encrypted: "File is password-protected",
  too_large: "File is too large",
  undecodable: "Text could not be decoded",
  injection_suspected: "Hidden instructions suspected",
  extraction_failed: "Text extraction failed",
  dependency_unavailable: "A service was down",
  malware_found: "Virus scan blocked the file",
  scanner_unavailable: "Virus scanner was down",
  signatures_stale: "Virus scanner is out of date",
  type_not_allowed: "File type not accepted",
  type_mismatch: "File name and content do not match",
  macros_present: "File has macros or scripts",
  too_many_pages: "Too many pages",
  archive_not_supported: "Archives are not accepted",
  no_text_found: "No readable text on the pages",
  low_quality: "Text could not be read reliably",
  timeout: "Reading took too long",
  personal_data: "Personal data found: held for the owner's review",
};

/** A job waiting for its virus scan is stored as a failure to try again; nothing has gone wrong. */
export const isScanning = (job: IngestionStatus): boolean =>
  job.state === "failed" && job.failures.some((f) => f.retryable && f.detail_code === "scan_pending");

export const jobLabel = (job: IngestionStatus): { label: string; tone: Tone } =>
  isScanning(job) ? { label: "Virus scan", tone: "pri" } : stateLabel[job.state];

// The contract asks for this: a reason this build does not know is still shown, never blank.
export const failureText = (f: IngestionFailure): string =>
  (reasonLabel as Record<string, string | undefined>)[f.reason] ?? "Could not be read";

/** A failure code on its own (a collection document's `note`): its label, or the code when unknown. */
export const reasonText = (code: string): string =>
  (reasonLabel as Record<string, string | undefined>)[code] ?? code;
