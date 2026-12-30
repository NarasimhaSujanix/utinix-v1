"""The failure vocabulary for ingestion.

A failure is always typed. Nothing here carries document text, a filename or an identifier
value: a `detail_code` is a short stable slug chosen from a closed set, so a failure can be
logged, counted and surfaced in an API response without breaking invariant I-1. `pages` holds
page numbers only (which pages of the file could not be read), never what is on them.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

MAX_FAILED_PAGES = 200
"""How many page numbers one failure carries. A 5,000-page scan that fails throughout is
reported by its first pages; the count beyond that adds nothing an owner can act on."""


class FailureReason(StrEnum):
    """Why a document did not become chunks.

    Every reason is terminal (a refusal: the same bytes will fail the same way, so it is never
    retried) except the three in `RETRYABLE_REASONS`, which mean something the job depends on
    was not ready and the job should be run again unchanged.

    The first nine are the original vocabulary. The rest are the refusal reasons of the
    two-lane plan (section 5.3); each needs a user message in the chat and admin UIs.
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

    # Safety gate (intake, type check, malware scan).
    MALWARE_FOUND = "malware_found"
    SCANNER_UNAVAILABLE = "scanner_unavailable"
    SIGNATURES_STALE = "signatures_stale"
    TYPE_NOT_ALLOWED = "type_not_allowed"
    TYPE_MISMATCH = "type_mismatch"
    MACROS_PRESENT = "macros_present"
    TOO_MANY_PAGES = "too_many_pages"
    ARCHIVE_NOT_SUPPORTED = "archive_not_supported"
    # Extraction and the quality gate.
    NO_TEXT_FOUND = "no_text_found"
    LOW_QUALITY = "low_quality"
    TIMEOUT = "timeout"
    # A held document, not a refusal: Shield masked personal data in it and its collection
    # holds such documents for the owner's review (`personal_data_review`, AD-KN-02).
    PERSONAL_DATA = "personal_data"


RETRYABLE_REASONS = frozenset(
    {
        FailureReason.DEPENDENCY_UNAVAILABLE,
        # The scanner being down or its signatures being old says nothing about the file: the
        # job waits and runs again. It never proceeds unscanned (fail closed).
        FailureReason.SCANNER_UNAVAILABLE,
        FailureReason.SIGNATURES_STALE,
    }
)
"""Reasons that describe the system, not the file. Everything else is a refusal."""


def _pages(pages: tuple[int, ...]) -> tuple[int, ...]:
    """Distinct page numbers in order, capped. Anything that is not a positive int is a bug in
    the caller, and is refused here so that no other value can ride along in a failure."""
    if any(isinstance(page, bool) or page < 1 for page in pages):
        msg = "failure pages must be positive page numbers"
        raise ValueError(msg)
    return tuple(sorted(set(pages)))[:MAX_FAILED_PAGES]


@dataclass(frozen=True, slots=True)
class FailureRecord:
    """The typed outcome attached to a failed job."""

    reason: FailureReason
    detail_code: str = ""
    retryable: bool = False
    pages: tuple[int, ...] = ()
    """The pages that failed (1-based), when the failure is about particular pages."""


class IngestionError(Exception):
    """Raised by a stage that cannot proceed. Carries a reason, never content."""

    reason: FailureReason
    detail_code: str
    pages: tuple[int, ...]

    def __init__(
        self, reason: FailureReason, detail_code: str = "", *, pages: tuple[int, ...] = ()
    ) -> None:
        super().__init__(f"{reason.value}:{detail_code}" if detail_code else reason.value)
        self.reason = reason
        self.detail_code = detail_code
        self.pages = _pages(pages)

    def as_record(self, *, retryable: bool = False) -> FailureRecord:
        return FailureRecord(
            reason=self.reason,
            detail_code=self.detail_code,
            retryable=retryable,
            pages=self.pages,
        )
