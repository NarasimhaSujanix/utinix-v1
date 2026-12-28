"""The golden retrieval cases are sound, and the scorer counts only passages with the answer."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from utinix_synth.corpus.registry import build_documents
from utinix_synth.recall import (
    Case,
    Passage,
    corpus_clauses,
    evidence,
    leaked,
    load_cases,
    problems,
    rank_of,
    recall,
)
from utinix_synth.world import build_world

EVALS = Path(__file__).resolve().parents[3] / "evals"
DOCS = build_documents(build_world())
CLAUSES = corpus_clauses(DOCS)
CASES = load_cases(EVALS / "golden")


def _case(**changes: object) -> Case:
    fields: dict[str, object] = {
        "id": "f1_policy-9999",
        "stratum": "answerable",
        "lang": "en",
        "question": "How many casual leave days?",
        "groups": frozenset({"all-staff"}),
        "as_of": date(2026, 12, 15),
        "points": ("not more than 5 days at a time",),
        "gold": ("hr-leave-rules@2#6",),
        "forbidden": (),
    }
    return Case(**{**fields, **changes})  # pyright: ignore[reportArgumentType] - test overrides


def test_every_golden_line_follows_the_schema() -> None:
    schema = json.loads((EVALS / "schema/golden-case.schema.json").read_text(encoding="utf-8"))
    validator: Any = Draft202012Validator(  # jsonschema's stubs leave is_valid untyped
        schema, format_checker=FormatChecker()
    )
    for path in sorted((EVALS / "golden").glob("*/*.jsonl")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            row = json.loads(line)
            assert validator.is_valid(row), f"{path.name}:{number} breaks the schema"
            assert row["family"] == path.parent.name


def test_case_ids_and_questions_are_unique() -> None:
    assert len({c.id for c in CASES}) == len(CASES)
    assert len({(c.question, c.as_of, c.groups) for c in CASES}) == len(CASES)


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_a_case_is_sound(case: Case) -> None:
    assert problems(case, DOCS, CLAUSES) == []


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"gold": ("hr-leave-rules@2#99",)}, "no such clause"),
        ({"points": ("ninety days",)}, "no answer point is in"),
        ({"gold": ("hr-leave-rules@1#6",)}, "is not in force"),
        ({"groups": frozenset({"vigilance"})}, "may not read"),
        ({"gold": (), "points": ()}, "no gold clause"),
        (
            {"stratum": "not_permitted", "gold": (), "forbidden": ("hr-leave-rules@2#6",)},
            "the asker may read",
        ),
    ],
)
def test_an_unsound_case_is_reported(changes: dict[str, object], message: str) -> None:
    assert any(message in p for p in problems(_case(**changes), DOCS, CLAUSES))


def test_a_clause_is_found_once_all_its_evidence_is_seen_in_its_own_version() -> None:
    ref = "hr-leave-rules@2#6"
    clause = CLAUSES[ref]
    points = evidence(_case(points=("Lapses on 31 December", "not more than 5 days")), CLAUSES)[ref]
    crumb = ("HR Leave Rules 2024", "6. Casual Leave (CL)")
    lapses, days = "It lapses on  31\nDecember.", "At a time, not more than 5 days."
    passages = [
        Passage("hr-leave-rules@1", f"{lapses} {days}", crumb),  # the superseded version
        Passage("hr-leave-rules@2", f"{lapses} {days}", ("5. Earned Leave (EL)",)),  # elsewhere
        Passage("hr-leave-rules@2", lapses, crumb),
        Passage("hr-leave-rules@2", f"6. Casual Leave (CL) {days}"),  # heading in the text
    ]
    assert rank_of(ref, clause, points, passages) == 4
    assert rank_of(ref, clause, points, passages[:3]) is None
    with pytest.raises(ValueError, match="needs evidence"):
        rank_of(ref, clause, (), passages)


def test_recall_is_the_share_of_gold_clauses_within_k() -> None:
    assert recall([1, 21], 20) == 0.5
    assert recall([20, None], 20) == 0.5
    assert recall([1, 2], 20) == 1.0
    with pytest.raises(ValueError, match="at least one"):
        recall([], 20)


def test_a_barred_document_is_named() -> None:
    case = _case(forbidden=("hr-leave-rules@1#6",))
    assert leaked(case, [Passage("hr-leave-rules@1", "anything")]) == ["hr-leave-rules@1"]
    assert leaked(case, [Passage("hr-leave-rules@2", "anything")]) == []
