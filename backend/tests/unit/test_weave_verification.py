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


# -------------------------------------------------- #77: broader normalisation of the verifier


def test_verify_citations_folds_zwj_zwnj_and_soft_hyphen() -> None:
    """Zero-width joiners and soft hyphens inside either side must not fail the verify."""
    chunk = [_chunk(text="The fixed charge is Rs 30 per kW.")]
    with_zwj = [
        Citation(ref=1, chunk_id="c1", quote="The fi\u200dxed char\u200cge is Rs 30 per kW")
    ]
    with_shy = [Citation(ref=1, chunk_id="c1", quote="The fixed charge is Rs\u00ad 30 per kW")]
    assert verify_citations(with_zwj, chunk).ok
    assert verify_citations(with_shy, chunk).ok


def test_verify_citations_folds_nfkc_ligatures() -> None:
    """``ﬁ`` ligatures from PDF extraction must match the model's ``fi``."""
    chunk = "The \ufb01xed charge is Rs 30 per kW."  # 'ﬁ' ligature
    quote = "The fixed charge is Rs 30 per kW"
    assert verify_citations([Citation(ref=1, chunk_id="c1", quote=quote)], [_chunk(text=chunk)]).ok


def test_verify_citations_strips_markdown_emphasis_from_chunk_body() -> None:
    """A chunker that left bold/italic markers in the body must not refuse a correct quote."""
    chunk = "The **fixed charge** is _Rs 30_ per kW."
    quote = "The fixed charge is Rs 30 per kW"
    assert verify_citations([Citation(ref=1, chunk_id="c1", quote=quote)], [_chunk(text=chunk)]).ok


def test_verify_citations_folds_danda_to_period() -> None:
    """Devanagari danda (``।``) is matched by a model that uses ``.`` and vice versa."""
    chunk_with_danda = "मीटर छेड़छाड़ पर तीन गुना शुल्क लगाया जाता है।"
    quote_with_period = "मीटर छेड़छाड़ पर तीन गुना शुल्क लगाया जाता है."
    assert verify_citations(
        [Citation(ref=1, chunk_id="c1", quote=quote_with_period)],
        [_chunk(text=chunk_with_danda)],
    ).ok


def test_verify_citations_strips_trailing_punctuation_on_the_quote() -> None:
    """The model's trailing period must not break a match against a chunk that joined on."""
    chunk = "The fixed charge is Rs 30 per kW for domestic category"
    quote_with_period = "The fixed charge is Rs 30 per kW."
    assert verify_citations(
        [Citation(ref=1, chunk_id="c1", quote=quote_with_period)],
        [_chunk(text=chunk)],
    ).ok


def test_verify_citations_folds_case_on_the_first_letter_of_the_quote() -> None:
    """A quote from mid-sentence often capitalises; the chunk's running text does not."""
    chunk = "Clause 4.2: the fixed charge is Rs 30 per kW."
    quote_capitalised = "The fixed charge is Rs 30 per kW"
    assert verify_citations(
        [Citation(ref=1, chunk_id="c1", quote=quote_capitalised)],
        [_chunk(text=chunk)],
    ).ok


def test_verify_citations_strips_list_markers_at_line_start() -> None:
    """Bullet/number list markers on the chunk's line must not fail a quote that drops them."""
    chunk = "- The fixed charge is Rs 30 per kW.\n- The variable charge is per unit."
    quote = "The fixed charge is Rs 30 per kW"
    assert verify_citations([Citation(ref=1, chunk_id="c1", quote=quote)], [_chunk(text=chunk)]).ok


#
# #510 item 3 — table-row quotes. EX-02 ("Compare all the leave types") retrieves the
# comparison table from the HR Leave Rules chunk; the model quotes one or more whole
# rows and, before this PR, verify failed with ``invalid_citation`` on both attempts.
# These regressions cover the real shapes the model emits against a chunk shaped like
# ``utinix_synth.corpus.templates.hr._comparison_table`` output.
#

_EX_02_TABLE_CHUNK = (
    "A table of leave entitlements by staff category:\n"
    "\n"
    "| Leave type | Regular staff | Contract staff | Entitlement | Accumulation |\n"
    "|---|---|---|---|---|\n"
    "| Earned Leave (EL) | Yes | No | 30 days a year | Up to 300 days |\n"
    "| Casual Leave (CL) | Yes | No | 12 days in a calendar year | Not accumulated |\n"
    "| Maternity Leave (ML) | Yes | Yes | 180 days per occasion | Not accumulated |\n"
)


def test_verify_citations_accepts_one_whole_table_row_as_quote() -> None:
    """EX-02: the model quotes a single row of the comparison table."""
    quote = "| Earned Leave (EL) | Yes | No | 30 days a year | Up to 300 days |"
    assert verify_citations(
        [Citation(ref=1, chunk_id="c1", quote=quote)],
        [_chunk(text=_EX_02_TABLE_CHUNK)],
    ).ok


def test_verify_citations_accepts_two_adjacent_table_rows_as_one_quote() -> None:
    """EX-02: the model quotes two rows that sit next to each other in the chunk."""
    quote = (
        "| Earned Leave (EL) | Yes | No | 30 days a year | Up to 300 days |\n"
        "| Casual Leave (CL) | Yes | No | 12 days in a calendar year | Not accumulated |"
    )
    assert verify_citations(
        [Citation(ref=1, chunk_id="c1", quote=quote)],
        [_chunk(text=_EX_02_TABLE_CHUNK)],
    ).ok


def test_verify_citations_rejects_non_adjacent_table_rows_as_one_quote() -> None:
    """A quote must not fabricate adjacency: rows 1 and 3 with row 2 between them is a
    verify fail, not a silent pass — the model cannot sew together an answer by dropping
    an intermediate row (I-4)."""
    quote = (
        "| Earned Leave (EL) | Yes | No | 30 days a year | Up to 300 days |\n"
        "| Maternity Leave (ML) | Yes | Yes | 180 days per occasion | Not accumulated |"
    )
    assert not verify_citations(
        [Citation(ref=1, chunk_id="c1", quote=quote)],
        [_chunk(text=_EX_02_TABLE_CHUNK)],
    ).ok


def test_verify_citations_accepts_table_row_quote_without_outer_pipes() -> None:
    """Some models emit the row's cell text without the outer ``|``; after pipe-to-space
    normalisation the content is the same, so verify must still accept."""
    quote = "Earned Leave (EL) | Yes | No | 30 days a year | Up to 300 days"
    assert verify_citations(
        [Citation(ref=1, chunk_id="c1", quote=quote)],
        [_chunk(text=_EX_02_TABLE_CHUNK)],
    ).ok


def test_verify_citations_treats_backslash_escaped_pipe_as_a_plain_pipe() -> None:
    """CommonMark allows ``\\|`` inside a table cell for a literal pipe; the verifier
    must strip the backslash so a quote without the escape still matches."""
    chunk_text = "| Note | Escape a pipe as \\| in the cell | See §4 |"
    quote = "| Note | Escape a pipe as | in the cell | See §4 |"
    assert verify_citations(
        [Citation(ref=1, chunk_id="c1", quote=quote)],
        [_chunk(text=chunk_text)],
    ).ok


def test_verify_citations_reports_invalid_refs_for_mixed_valid_and_invalid() -> None:
    """``verify_citations`` reports WHICH refs failed, so the FSM can drop uncited ones (#77)."""
    evidence = [
        _chunk(chunk_id="c1", text="Fixed charge is Rs 30."),
        _chunk(chunk_id="c2", text="Clause 7.3 names the rebate."),
    ]
    citations = [
        Citation(ref=1, chunk_id="c1", quote="Fixed charge is Rs 30"),
        Citation(ref=2, chunk_id="c2", quote="rebate is unconditional"),  # not in c2
    ]
    result = verify_citations(citations, evidence)
    assert result.ok is False
    assert result.invalid_refs == (2,)
