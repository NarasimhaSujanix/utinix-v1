"""Unit tests for CH-32 quote verification and refusal decisions."""

from __future__ import annotations

from utinix.weave.api import (
    Citation,
    EvidenceChunk,
    GroundedAnswer,
    RefusalType,
    decide_answer,
    verify_citations,
)


def _chunk(chunk_id: str = "c1", text: str = "") -> EvidenceChunk:
    return EvidenceChunk(
        chunk_id=chunk_id,
        text=text,
        document_version_id="doc-v1",
        clause_id="clause-1",
        title="Test Policy",
        doc_id="doc-test",
    )


def test_evidence_chunk_carries_citation_metadata() -> None:
    chunk = EvidenceChunk(
        chunk_id="c1",
        text="Maternity leave is 180 days.",
        document_version_id="hr-v3",
        clause_id="§4.1",
        title="HR Policy v3",
        doc_id="doc_hr3",
        page=4,
        score=0.72,
    )
    assert chunk.document_version_id == "hr-v3"
    assert chunk.clause_id == "§4.1"
    assert chunk.title == "HR Policy v3"
    assert chunk.doc_id == "doc_hr3"
    assert chunk.page == 4


def test_verify_citations_accepts_exact_quote() -> None:
    evidence = [_chunk(text="Maternity leave is 180 days for eligible staff.")]
    citations = [Citation(ref=1, chunk_id="c1", quote="180 days for eligible staff")]

    result = verify_citations(citations, evidence)

    assert result.ok is True
    assert result.invalid_refs == ()


def test_verify_citations_rejects_quote_not_in_chunk() -> None:
    evidence = [_chunk(text="Maternity leave is 180 days.")]
    citations = [Citation(ref=1, chunk_id="c1", quote="90 days")]

    result = verify_citations(citations, evidence)

    assert result.ok is False
    assert result.reason == "invalid_citation"
    assert result.invalid_refs == (1,)


def test_verify_citations_rejects_missing_chunk_fail_closed() -> None:
    evidence = [_chunk(text="Maternity leave is 180 days.")]
    citations = [Citation(ref=1, chunk_id="missing", quote="180 days")]

    result = verify_citations(citations, evidence)

    assert result.ok is False
    assert result.invalid_refs == (1,)


def test_decide_answer_refuses_when_no_permitted_evidence() -> None:
    answer = GroundedAnswer(answer="It is 180 days.", citations=())

    decision = decide_answer(
        answer=answer,
        evidence=[],
        lane="policy",
        has_permitted_evidence=False,
    )

    assert decision.outcome == "refused"
    assert decision.refusal_type == RefusalType.NOT_PERMITTED


def test_decide_answer_refuses_when_not_found() -> None:
    answer = GroundedAnswer(answer="It is 180 days.", citations=())
    evidence = [_chunk(text="Unrelated text.")]

    decision = decide_answer(
        answer=answer,
        evidence=evidence,
        lane="policy",
        has_permitted_evidence=True,
    )

    assert decision.outcome == "refused"
    assert decision.refusal_type == RefusalType.NOT_FOUND


def test_verify_citations_accepts_bom_in_chunk() -> None:
    from .fixtures.unicode_quotes import BOM_CHUNK, BOM_QUOTE  # noqa: PLC0415

    result = verify_citations(
        [Citation(ref=1, chunk_id="c1", quote=BOM_QUOTE)],
        [_chunk(text=BOM_CHUNK)],
    )
    assert result.ok is True


def test_verify_citations_accepts_nbsp_in_chunk() -> None:
    from .fixtures.unicode_quotes import NBSP_CHUNK, NBSP_QUOTE  # noqa: PLC0415

    result = verify_citations(
        [Citation(ref=1, chunk_id="c1", quote=NBSP_QUOTE)],
        [_chunk(text=NBSP_CHUNK)],
    )
    assert result.ok is True


def test_verify_citations_accepts_curly_quotes_in_chunk() -> None:
    from .fixtures.unicode_quotes import CURLY_CHUNK, CURLY_QUOTE  # noqa: PLC0415

    result = verify_citations(
        [Citation(ref=1, chunk_id="c1", quote=CURLY_QUOTE)],
        [_chunk(text=CURLY_CHUNK)],
    )
    assert result.ok is True


def test_verify_citations_accepts_endash_in_chunk() -> None:
    from .fixtures.unicode_quotes import ENDASH_CHUNK, ENDASH_QUOTE  # noqa: PLC0415

    result = verify_citations(
        [Citation(ref=1, chunk_id="c1", quote=ENDASH_QUOTE)],
        [_chunk(text=ENDASH_CHUNK)],
    )
    assert result.ok is True


def test_decide_answer_answers_only_with_verified_citation() -> None:
    evidence = [_chunk(text="Maternity leave is 180 days for eligible staff.")]
    answer = GroundedAnswer(
        answer="Eligible staff get 180 days of maternity leave. [1]",
        citations=(Citation(ref=1, chunk_id="c1", quote="180 days for eligible staff"),),
    )

    decision = decide_answer(
        answer=answer,
        evidence=evidence,
        lane="policy",
        has_permitted_evidence=True,
    )

    assert decision.outcome == "answered"
    assert decision.refusal_type is None
