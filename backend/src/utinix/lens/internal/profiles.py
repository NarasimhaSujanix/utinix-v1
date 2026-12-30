"""The two ingestion profiles: one pipeline, two sets of settings.

Chat and Knowledge run the same stages over the same code. What differs is a handful of
numbers and choices, and they all live here so the difference can be read in one place:

=====================  ==============================  ====================================
                       chat                            knowledge
=====================  ==============================  ====================================
Optimised for          time to first answer            quality of every chunk
File size              25 MiB                          no limit (for now)
Pages                  50                              no limit (for now)
Filename               required, checked               checked when given
Encrypted PDF          refused at the gate             left to the parser (owner passwords)
Deadline               60 s, then a typed `timeout`    900 s, then a retry
Layout parser          skipped (Docling is slow)       used when enabled
OCR order              line OCR, vision model on fail  vision model, line OCR on fail
Chunks                 page-bounded                    clauses joined across page breaks
VLM table digits       not cross-checked               cross-checked against line OCR
A page nobody can read refuses the file                a few are left out, and marked
=====================  ==============================  ====================================

"No limit" on Knowledge removes the caps on the file's own size and page count. The bomb guards
(what a small archive or image may expand to) stay on in both profiles: they are not size
limits, and an operator's 2 GiB tariff order never trips them. A deployment that wants other
numbers builds its own settings with `dataclasses.replace`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from utinix.lens.internal.detect import (
    DOCX_MEDIA_TYPE,
    PDF_MEDIA_TYPE,
    PPTX_MEDIA_TYPE,
    XLSX_MEDIA_TYPE,
)
from utinix.lens.internal.intake import JPEG_MEDIA_TYPE, PNG_MEDIA_TYPE, IntakePolicy
from utinix.lens.internal.model import PageRoute

_MIB: Final = 1024 * 1024

PIPELINE_VERSION: Final = "lens-2.3.0"
"""Stamped on every document the pipeline produces (`DocumentMeta.pipeline_version`) and part
of the idempotency key. Bump it when a change alters what is stored for the same bytes: the
chunker, the normaliser, the OCR adapters, the structure rules."""

CHAT_MAX_BYTES: Final = 25 * _MIB
CHAT_MAX_PAGES: Final = 50
CHAT_MAX_CHUNKS: Final = 2000
"""What a chat can store for one file (`vault.ports.MAX_CHAT_FILE_CHUNKS`, #575)."""

_DOCUMENT_TYPES: Final = frozenset(
    {
        PDF_MEDIA_TYPE,
        DOCX_MEDIA_TYPE,
        PPTX_MEDIA_TYPE,
        XLSX_MEDIA_TYPE,
        "text/plain",
        "text/markdown",
        "text/csv",
        "text/tab-separated-values",
        PNG_MEDIA_TYPE,
        JPEG_MEDIA_TYPE,
    }
)
# Knowledge also takes the formats only an operator's own systems produce. HTML, JSON and XML
# from an end user in a chat are far more often a mistake or a probe than a document.
_OPERATOR_TYPES: Final = frozenset({"text/html", "application/json", "application/xml"})


class Profile(StrEnum):
    """Which lane a job runs in."""

    CHAT = "chat"
    KNOWLEDGE = "knowledge"


@dataclass(frozen=True, slots=True)
class ProfileSettings:
    """Everything that differs between the lanes."""

    profile: Profile
    intake: IntakePolicy
    deadline_seconds: float
    # Chat: someone is waiting, so running out of time is the answer ("timeout", terminal).
    # Knowledge: nobody is waiting, so it is a retryable fault like any slow dependency.
    deadline_is_terminal: bool
    # Added to the deadline for each page OCR has to read. Knowledge takes scans of any length,
    # and a fixed deadline would fail a long one on every retry. Chat's answer is the deadline.
    ocr_seconds_per_page: float
    # Parser names (`NamedExtractor.parser_name`) this lane never uses.
    excluded_parsers: frozenset[str]
    # OCR routes in the order tried for a page with no usable text layer; empty means no OCR.
    ocr_ladder: tuple[PageRoute, ...]
    # None is no cap. A cap bounds the model time one upload can claim.
    max_ocr_pages: int | None
    join_pages: bool
    cross_check_digits: bool
    # What a table whose digits the two readers disagree on does to the document. False: it is
    # refused (`low_quality`, `digit_mismatch`). True: it is read to the end and kept out of
    # search as "held", with the place of each such table, for an owner to accept or reject.
    # The pipeline holds only where a held store is deployed; without one it refuses as before.
    # Without `cross_check_digits` nothing is compared, so there is nothing to hold.
    hold_on_digit_mismatch: bool = False
    # The largest share of a document's pages that may be left out because no reader could read
    # them. Each is marked in the file's Read Quality report. 0 refuses the file for one such
    # page. The pipeline leaves pages out only where a report is kept; without one the gap
    # would be invisible, so it refuses.
    max_unread_share: float = 0.0
    # The longest the lane spends reading pictures embedded in a slide deck or a Word file;
    # None is no limit. Pictures left when it runs out are not read. Chat sets it so a deck
    # full of photos cannot use up the minute its text was read in; `max_ocr_pages` bounds how
    # many pictures are read as well.
    picture_seconds: float | None = None
    # The most passages one file may become; None is no cap. More is refused before any of them
    # is embedded, so a huge sheet does not use up the lane's time for nothing.
    max_chunks: int | None = None

    def __post_init__(self) -> None:
        if not (math.isfinite(self.deadline_seconds) and self.deadline_seconds > 0):
            raise ValueError("profile settings: the deadline must be finite and positive")
        if not (math.isfinite(self.ocr_seconds_per_page) and self.ocr_seconds_per_page >= 0):
            raise ValueError("profile settings: the OCR allowance must be finite, not negative")
        if PageRoute.NATIVE in self.ocr_ladder or len(set(self.ocr_ladder)) != len(self.ocr_ladder):
            raise ValueError("profile settings: the OCR ladder lists each OCR route at most once")
        if self.max_ocr_pages is not None and self.max_ocr_pages < 1:
            raise ValueError("profile settings: max_ocr_pages must be positive or None")
        if not 0 <= self.max_unread_share < 1:
            raise ValueError("profile settings: max_unread_share is a share, and not all of it")
        if self.picture_seconds is not None and not (
            math.isfinite(self.picture_seconds) and self.picture_seconds > 0
        ):
            raise ValueError("profile settings: picture_seconds must be positive or None")
        if self.max_chunks is not None and self.max_chunks < 1:
            raise ValueError("profile settings: max_chunks must be positive or None")


CHAT: Final = ProfileSettings(
    profile=Profile.CHAT,
    intake=IntakePolicy(
        allowed_media_types=_DOCUMENT_TYPES,
        max_bytes=CHAT_MAX_BYTES,
        max_pages=CHAT_MAX_PAGES,
        require_filename=True,
        refuse_pdf_encryption=True,
    ),
    deadline_seconds=60.0,
    deadline_is_terminal=True,
    ocr_seconds_per_page=0.0,
    excluded_parsers=frozenset({"docling"}),
    ocr_ladder=(PageRoute.OCR_LITE, PageRoute.OCR_VLM),
    max_ocr_pages=CHAT_MAX_PAGES,
    join_pages=False,
    cross_check_digits=False,
    picture_seconds=25.0,
    max_chunks=CHAT_MAX_CHUNKS,
)

KNOWLEDGE: Final = ProfileSettings(
    profile=Profile.KNOWLEDGE,
    intake=IntakePolicy(
        allowed_media_types=_DOCUMENT_TYPES | _OPERATOR_TYPES,
        max_bytes=None,
        max_pages=None,
        require_filename=False,
        refuse_pdf_encryption=False,
    ),
    deadline_seconds=900.0,
    deadline_is_terminal=False,
    ocr_seconds_per_page=20.0,
    excluded_parsers=frozenset(),
    ocr_ladder=(PageRoute.OCR_VLM, PageRoute.OCR_LITE),
    max_ocr_pages=None,
    join_pages=True,
    cross_check_digits=True,
    hold_on_digit_mismatch=True,
    max_unread_share=0.2,
)

_DEFAULTS: Final = {Profile.CHAT: CHAT, Profile.KNOWLEDGE: KNOWLEDGE}


def default_settings(profile: Profile) -> ProfileSettings:
    """The built-in settings of `profile`."""
    return _DEFAULTS[profile]


def idempotency_key(sha256: str, profile: Profile, pipeline_version: str = PIPELINE_VERSION) -> str:
    """The key under which one file's ingestion is done once: its bytes, lane and pipeline.

    The same bytes in the other lane, or under a newer pipeline, are a different piece of work.
    The hash is of the file, so the key says nothing about who uploaded it or what it is called.
    """
    if len(sha256) != 64 or any(ch not in "0123456789abcdef" for ch in sha256):
        raise ValueError("idempotency key: sha256 must be 64 lowercase hex digits")
    return f"{sha256}:{profile.value}:{pipeline_version}"
