// Plain-language labels and status tones for ingestion states and failure reasons (admin.yaml).
import type { FailureReason, IngestionFailure, IngestionState } from "../../api/live/ingestions";

type Tone = "ok" | "warn" | "err" | "pri" | "mut";

export const stateLabel: Record<IngestionState, { label: string; tone: Tone }> = {
  pending: { label: "Waiting", tone: "mut" },
  running: { label: "Reading", tone: "pri" },
  succeeded: { label: "Ready", tone: "ok" },
  failed: { label: "Failed, will retry", tone: "warn" },
  quarantined: { label: "Needs review", tone: "err" },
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
};

export const failureText = (f: IngestionFailure) => reasonLabel[f.reason];
