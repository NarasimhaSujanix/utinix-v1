"""The normalized document model: what every extractor must return."""

from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from utinix.lens.internal.failures import FailureReason, FailureRecord, IngestionError
from utinix.lens.internal.model import (
    Block,
    BlockKind,
    DocumentMeta,
    MaskedDocument,
    ParsedDocument,
    Span,
    as_masked,
)


def _meta(media_type: str = "text/plain") -> DocumentMeta:
    return DocumentMeta(title="t", media_type=media_type)


def _para(text: str, path: tuple[str, ...] = ()) -> Block:
    return Block(kind=BlockKind.PARAGRAPH, text=text, path=path)


def test_text_joins_blocks_with_a_blank_line() -> None:
    doc = ParsedDocument(meta=_meta(), blocks=(_para("alpha"), _para("beta")))
    assert doc.text() == "alpha\n\nbeta"


def test_is_empty_is_true_for_no_blocks_and_for_whitespace_only() -> None:
    assert ParsedDocument(meta=_meta(), blocks=()).is_empty()
    assert ParsedDocument(meta=_meta(), blocks=(_para("   \n\t"),)).is_empty()


def test_is_empty_is_false_when_any_block_has_text() -> None:
    assert not ParsedDocument(meta=_meta(), blocks=(_para("  "), _para("x"))).is_empty()


def test_documents_are_frozen() -> None:
    doc = ParsedDocument(meta=_meta(), blocks=())
    with pytest.raises(FrozenInstanceError):
        # B010 ignored: writing a constant attribute is exactly what must be refused here,
        # and setattr keeps pyright from rejecting a knowingly-illegal assignment.
        setattr(doc, "blocks", ())  # noqa: B010


def test_span_rejects_a_reversed_range() -> None:
    with pytest.raises(ValueError, match="span"):
        Span(start=5, end=2)


def test_span_allows_an_empty_range() -> None:
    assert Span(start=3, end=3).end == 3


def test_masked_document_carries_its_redaction_count_and_text() -> None:
    masked = as_masked(
        meta=_meta(), blocks=(_para("alpha"), _para("[REDACTED]")), redaction_count=1
    )
    assert masked.text() == "alpha\n\n[REDACTED]"
    assert masked.redaction_count == 1


def test_a_masked_document_cannot_be_built_without_going_through_as_masked() -> None:
    """The provenance guard is what makes "did this go through Shield?" a type/runtime fact.

    Construct it the way an unmasked document would be cast into the masked type - directly,
    with no provenance token - and it must refuse (invariant I-6).
    """
    with pytest.raises(TypeError, match="as_masked"):
        MaskedDocument(meta=_meta(), blocks=(_para("1234 5678 9012"),), redaction_count=0)


def test_ingestion_error_carries_a_reason_and_no_document_text() -> None:
    error = IngestionError(FailureReason.UNDECODABLE, detail_code="cp1252_failed")
    assert error.reason is FailureReason.UNDECODABLE
    assert error.detail_code == "cp1252_failed"


def test_a_failure_record_defaults_to_terminal_not_retryable() -> None:
    assert not FailureRecord(reason=FailureReason.CORRUPT).retryable


def test_parsed_document_pages_default_to_empty() -> None:
    assert ParsedDocument(meta=_meta()).pages == ()
