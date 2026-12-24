"""ADR 0026 / #488: structured answers. Blocks are verified as one body, masked per field, and
sent in order after verify; nothing in a block skips I-4 or I-6."""

from __future__ import annotations

import re

import pytest
from pydantic import ValidationError

from tests.unit._asserts import (
    assert_answered,
    good_chunk,
    make_ports,
    make_request,
    policy_classifier,
    tokens_for,
)
from utinix.api.wiring import answer_format_from_env
from utinix.weave.api import (
    AnswerBlock,
    Answered,
    Lane,
    ListBlock,
    ModelOutput,
    ParagraphBlock,
    Quote,
    TableBlock,
    blocks_text,
)
from utinix.weave.fakes import FakeGenerator, FakeRetriever, FakeSafetyGate
from utinix.weave.internal.events import (
    BlockEvent,
    CitationEvent,
    MessageCompleted,
    TextDelta,
    ToolFinished,
    ToolStarted,
    WeaveEvent,
)
from utinix.weave.internal.fsm import run_chat_answer

_RULES = (
    "3.1 Regular staff may take Earned Leave (30 days a year) and Casual Leave (12 days a "
    "year). 3.4 Earned Leave accumulates up to 300 days."
)


def _blocks_output(
    blocks: list[AnswerBlock],
    *,
    refs: list[int] | None = None,
    followups: list[str] | None = None,
) -> ModelOutput:
    return ModelOutput(
        verdict=Answered(
            kind="answered",
            quotes=[
                Quote(chunk_id="c1", text="Earned Leave (30 days a year)"),
                Quote(chunk_id="c1", text="Casual Leave (12 days a year)"),
            ],
            refs=refs if refs is not None else [3, 5],  # numbered by source label
            blocks=blocks,
            followups=followups or [],
        )
    )


async def _run(
    out: ModelOutput, *, safety: FakeSafetyGate | None = None, outputs: int = 1
) -> tuple[list[WeaveEvent], FakeGenerator]:
    generator = FakeGenerator(token_batches=[tokens_for("one")] * outputs, outputs=[out] * outputs)
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=[good_chunk(chunk_id="c1", text=_RULES)]),
        generator=generator,
        safety=safety,
    )
    req = make_request(lane_override=Lane.POLICY)
    return [e async for e in run_chat_answer(request=req, ports=ports)], generator


def _mask_phones(text: str) -> str:
    return re.sub(r"\b\d{10}\b", "[PHONE]", text)


def _with_notice(text: str) -> str:
    return f"{text}\n\nNote: figures withheld."


class _NoticeGate(FakeSafetyGate):
    """Shield as wired: the notice is added to the whole answer, never to a masked field."""

    def mask_quote(self, quote: str) -> str:
        return quote


def _blocks(events: list[WeaveEvent]) -> list[dict[str, object]]:
    return [e.block for e in events if isinstance(e, BlockEvent)]


@pytest.mark.asyncio
async def test_blocks_go_out_renumbered_as_cite_tokens_after_verify_and_in_order() -> None:
    out = _blocks_output(
        [
            ParagraphBlock(type="paragraph", text="Regular staff get **two** paid leaves [3]."),
            ListBlock(type="list", items=["Earned leave: 30 days [3]", "Casual leave: 12 [5]"]),
        ],
        followups=["Can earned leave be **encashed** [3]?"],
    )

    events, _ = await _run(out)

    assert_answered(events)
    assert _blocks(events) == [
        {"type": "paragraph", "text": "Regular staff get **two** paid leaves [cite ref=1]."},
        {
            "type": "list",
            "ordered": False,
            "items": ["Earned leave: 30 days [cite ref=1]", "Casual leave: 12 [cite ref=2]"],
        },
        {"type": "followups", "items": ["Can earned leave be encashed?"]},
    ]
    kinds = [type(e).__name__ for e in events]
    # The steps trace, then the blocks, their stored text, the citations, the chips, completed.
    assert kinds[-11:] == [
        "ToolStarted",
        "ToolFinished",
        "ToolStarted",
        "ToolFinished",
        "BlockEvent",
        "BlockEvent",
        "TextDelta",
        "CitationEvent",
        "CitationEvent",
        "BlockEvent",
        "MessageCompleted",
    ]
    assert isinstance(events[-1], MessageCompleted)
    assert [e.ref for e in events if isinstance(e, CitationEvent)] == [1, 2]
    assert [e.label for e in events if isinstance(e, ToolStarted)] == [
        "Searched 1 passages",
        "Checked 2 quotes",
    ]
    assert all(e.status == "ok" for e in events if isinstance(e, ToolFinished))
    # The stored text is the blocks as markdown, markers as [n]: a reopened chat reads it back.
    text = "".join(e.text for e in events if isinstance(e, TextDelta))
    assert text == (
        "Regular staff get **two** paid leaves [1].\n\n"
        "- Earned leave: 30 days [1]\n- Casual leave: 12 [2]"
    )


@pytest.mark.asyncio
async def test_a_list_item_only_an_unquoted_source_backs_is_dropped_not_shipped() -> None:
    """The check runs on the joined body, so a marker hidden in a list item counts (I-4): the
    item [9] stands behind has no quote, so it never reaches the wire; the rest does."""
    out = _blocks_output(
        [
            ParagraphBlock(type="paragraph", text="Two paid leaves [3]."),
            ListBlock(type="list", items=["Half pay leave: 20 days [9]"]),
        ]
    )

    events, generator = await _run(out, outputs=2)

    assert generator.stream_calls == 1
    assert _blocks(events) == [{"type": "paragraph", "text": "Two paid leaves [cite ref=1]."}]
    assert "Half pay" not in "".join(e.text for e in events if isinstance(e, TextDelta))


@pytest.mark.asyncio
async def test_a_table_cell_citing_a_quote_that_fails_verification_regenerates() -> None:
    """Spark A, 24 Dec (e2): the model's ``answer`` string cited only [3]; a table cell cited
    [5], whose quote is not in the source. Checking the string dropped quote 5 as an unused
    extra and shipped the cell's marker with no citation behind it (I-4)."""
    out = ModelOutput(
        verdict=Answered(
            kind="answered",
            quotes=[
                Quote(chunk_id="c1", text="Earned Leave (30 days a year)"),
                Quote(chunk_id="c1", text="Half Pay Leave (20 days a year)"),
            ],
            refs=[3, 5],
            answer="Earned leave is 30 days a year [3].",
            blocks=[
                TableBlock(
                    type="table",
                    head=["Leave", "Days a year"],
                    rows=[["Earned", "30 [3]"], ["Half pay", "20 [5]"]],
                )
            ],
        )
    )

    events, generator = await _run(out, outputs=2)

    assert generator.stream_calls == 2
    assert not _blocks(events)
    assert not [e for e in events if isinstance(e, CitationEvent)]


@pytest.mark.asyncio
async def test_an_unquoted_marker_beside_a_quoted_one_is_dropped() -> None:
    """Spark A, 24 Dec (M20): '...qualify [2][6].' with no quote from S6 refused every time."""
    out = _blocks_output([ParagraphBlock(type="paragraph", text="Casual leave is 12 days [5][9].")])

    events, _ = await _run(out)

    assert _blocks(events) == [
        {"type": "paragraph", "text": "Casual leave is 12 days [cite ref=2]."}
    ]


@pytest.mark.asyncio
async def test_a_table_row_only_an_unquoted_source_backs_is_dropped() -> None:
    out = _blocks_output(
        [
            TableBlock(
                type="table",
                head=["Leave", "Days a year"],
                rows=[["Earned", "30 [3]"], ["Half pay", "20 [9]"]],
            )
        ]
    )

    events, _ = await _run(out)

    [table] = _blocks(events)
    assert table["rows"] == [["Earned", "30 [cite ref=1]"]]


@pytest.mark.asyncio
async def test_an_unquoted_claim_inside_a_cited_sentence_still_regenerates() -> None:
    """'Earned [3] and sabbatical [9]': [9] backs its own claim, so it cannot just be dropped."""
    out = _blocks_output(
        [ParagraphBlock(type="paragraph", text="Earned leave [3] and sabbatical leave [9] apply.")]
    )

    events, generator = await _run(out, outputs=2)

    assert generator.stream_calls == 2
    assert not _blocks(events)


@pytest.mark.asyncio
async def test_an_uncited_table_row_gets_the_ref_of_the_quote_holding_its_numbers() -> None:
    out = _blocks_output(
        [
            TableBlock(
                type="table",
                head=["Leave", "Days a year"],
                rows=[["Earned", "30"], ["Casual", "12"], ["Half pay", "20"], ["Total", "many"]],
            )
        ]
    )

    events, _ = await _run(out)

    (table,) = _blocks(events)
    assert table["rows"] == [
        ["Earned", "30 [cite ref=1]"],
        ["Casual", "12 [cite ref=2]"],
        ["Half pay", "20"],  # no verified quote holds 20: never a guessed ref
        ["Total", "many"],  # no number to prove
    ]


@pytest.mark.asyncio
async def test_every_block_field_is_masked_on_its_own() -> None:
    """I-6: Shield's masking runs per field, so a number in a table cell is masked too."""
    out = _blocks_output(
        [
            ParagraphBlock(type="paragraph", text="Call 9876543210 for leave [3]."),
            TableBlock(type="table", head=["Desk"], rows=[["9876543210 [5]"]]),
        ]
    )

    events, _ = await _run(out, safety=FakeSafetyGate(answer_mask=_mask_phones))

    blocks = _blocks(events)
    assert blocks[0]["text"] == "Call [PHONE] for leave [cite ref=1]."
    assert blocks[1]["rows"] == [["[PHONE] [cite ref=2]"]]
    assert "9876543210" not in str(blocks)


@pytest.mark.asyncio
async def test_shield_changing_more_than_masking_ships_its_text_and_no_blocks() -> None:
    """A REDACT notice or rewrite is a whole-answer judgement: the blocks would bypass it."""
    out = _blocks_output([ParagraphBlock(type="paragraph", text="Two paid leaves [3].")])

    events, _ = await _run(out, safety=_NoticeGate(answer_mask=_with_notice))

    assert_answered(events)
    assert not _blocks(events)
    assert not [e for e in events if isinstance(e, ToolStarted)]
    text = "".join(e.text for e in events if isinstance(e, TextDelta))
    assert text.endswith("Note: figures withheld.")


def test_an_answer_needs_a_body_of_text_or_blocks() -> None:
    with pytest.raises(ValidationError):
        Answered(kind="answered", quotes=[Quote(chunk_id="c1", text="x")], refs=[1])


def test_blocks_text_reads_in_order() -> None:
    blocks = [
        ParagraphBlock(type="paragraph", text="Two leaves [1]."),
        ListBlock(type="list", ordered=True, items=["Apply", "Wait"]),
        TableBlock(type="table", head=["A", "B"], rows=[["1", "2"]]),
    ]
    assert blocks_text(blocks) == "Two leaves [1].\n\n1. Apply\n2. Wait\n\nA | B\n1 | 2"


@pytest.mark.parametrize(
    ("value", "expected"),
    [("blocks", "blocks"), (" Blocks ", "blocks"), ("", "string"), ("x", "string")],
)
def test_the_server_switch_defaults_to_the_string_answer(value: str, expected: str) -> None:
    assert answer_format_from_env({"UTINIX_WEAVE_ANSWER_SCHEMA": value}) == expected
    assert answer_format_from_env({}) == "string"


@pytest.mark.asyncio
async def test_a_marker_naming_a_source_label_cites_the_quote_from_that_source() -> None:
    """EX-02 on Spark A: refs [1, 2] but the body cites [3], meaning source S3. The quote
    taken from S3 is quote 2, so [3] becomes [2] instead of the answer being refused."""
    chunks = [
        good_chunk(chunk_id="c1", text="Earned Leave (30 days a year)"),
        good_chunk(chunk_id="c2", text="Unrelated rule."),
        good_chunk(chunk_id="c3", text="Casual Leave (12 days a year)"),
    ]
    out = ModelOutput(
        verdict=Answered(
            kind="answered",
            quotes=[
                Quote(chunk_id="c1", text="Earned Leave (30 days a year)"),
                Quote(chunk_id="c3", text="Casual Leave (12 days a year)"),
            ],
            refs=[1, 2],
            blocks=[ListBlock(type="list", items=["Earned: 30 days [1]", "Casual: 12 days [3]"])],
        )
    )
    generator = FakeGenerator(token_batches=[tokens_for("one")], outputs=[out])
    ports = make_ports(
        classifier=policy_classifier(),
        retriever=FakeRetriever(chunks=chunks),
        generator=generator,
    )

    events = [
        e
        async for e in run_chat_answer(request=make_request(lane_override=Lane.POLICY), ports=ports)
    ]

    assert_answered(events)
    assert generator.stream_calls == 1
    assert _blocks(events)[0]["items"] == [
        "Earned: 30 days [cite ref=1]",
        "Casual: 12 days [cite ref=2]",
    ]
