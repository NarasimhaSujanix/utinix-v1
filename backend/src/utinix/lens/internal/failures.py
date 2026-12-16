"""The failure vocabulary for ingestion.

A failure is always typed. Nothing here carries document text, a filename or an identifier
value: a `detail_code` is a short stable slug chosen from a closed set, so a failure can be
logged, counted and surfaced in an API response without breaking invariant I-1.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class FailureReason(StrEnum):
    """Why a document did not become chunks.

    Every reason is terminal (quarantine the document for human review) except
    `DEPENDENCY_UNAVAILABLE`, which means a downstream service was down and the job
    should be retried unchanged.
    """

    UNSUPPORTED_TYPE = "unsupported_type"
    EMPTY_DOCUMENT = "empty_document"
    CORRUPT = "corrupt"
    ENCRYPTED = "encrypted"
    TOO_LARGE = "too_large"
    UNDECODABLE = "undecodable"
    INJECTION_SUSPECTED = "injection_suspected"
    EXTRACTION_FAILED = "extraction_failed"
    DEPENDENCY_UNAVAILABLE = "dependency_unavailable"


@dataclass(frozen=True, slots=True)
class FailureRecord:
    """The typed outcome attached to a failed job."""

    reason: FailureReason
    detail_code: str = ""
    retryable: bool = False


class IngestionError(Exception):
    """Raised by a stage that cannot proceed. Carries a reason, never content."""

    reason: FailureReason
    detail_code: str

    def __init__(self, reason: FailureReason, detail_code: str = "") -> None:
        super().__init__(f"{reason.value}:{detail_code}" if detail_code else reason.value)
        self.reason = reason
        self.detail_code = detail_code

    def as_record(self, *, retryable: bool = False) -> FailureRecord:
        return FailureRecord(reason=self.reason, detail_code=self.detail_code, retryable=retryable)
