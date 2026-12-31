"""The lane-eval harness runs end-to-end on the FakeGateway (#658).

Pins the shape of the report and that the harness scripts the FakeGateway so a 100%-correct
run scores 100% without hitting a model server. The data file at
``evals/golden/lane/cases.yaml`` is loaded through the same loader the CLI uses, so a broken
case (missing field, unknown lane) fails here too.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
from scripts.lane_eval import (
    DEFAULT_CASES_PATH,
    Case,
    Row,
    load_cases,
    render_report,
    run_case,
    scripted_fake,
    summary,
)

from utinix.api.wiring import GatewayLaneClassifier
from utinix.conduit.fakes import FakeCaller, FakeGateway
from utinix.cortex.fakes import FakeChatModel
from utinix.weave.api import Lane

_POLICY = Case(
    id="t_policy",
    query="What is the password rotation policy?",
    expected_lane=Lane.POLICY,
    expected_as_of=None,
)
_DRAFT = Case(
    id="t_draft",
    query="Draft a reply to CR-812.",
    expected_lane=Lane.DRAFT,
    expected_as_of=None,
)
_AS_OF = Case(
    id="t_as_of",
    query="What was the maternity rule as of 2026-10-01?",
    expected_lane=Lane.POLICY,
    expected_as_of="2026-10-01",
)


def _reply(lane: Lane, as_of: str | None = None) -> str:
    return json.dumps({"lane": lane.value, "as_of": as_of})


async def test_scripted_fake_scores_100_percent_when_classifier_matches_every_expectation() -> None:
    """Each case's expected reply is scripted into the FakeGateway; harness reads lane and
    as_of from each ``classify`` call and tallies hits per case."""
    cases = (_POLICY, _DRAFT, _AS_OF)
    classifier = scripted_fake(cases, n=3)

    rows: list[Row] = []
    for case in cases:
        rows.append(await run_case(case, classifier=classifier, n=3))

    assert [row.lane_hits for row in rows] == [3, 3, 3]
    assert [row.as_of_hits for row in rows] == [3, 3, 3]
    s = summary(rows, n=3)
    assert s["lane_accuracy"] == 1.0
    assert s["as_of_accuracy"] == 1.0


async def test_report_shows_misses_when_the_classifier_returns_the_wrong_lane() -> None:
    """A case whose gateway reply is a different lane shows up in the Lane misses table and
    drops overall accuracy below 100%."""
    # Script: expected is POLICY, gateway says OUT_OF_SCOPE every time.
    classifier = GatewayLaneClassifier(
        gateway=FakeGateway(model=FakeChatModel(script=[_reply(Lane.OUT_OF_SCOPE)] * 3)),
        caller=FakeCaller(user_id="t"),
    )

    rows = [await run_case(_POLICY, classifier=classifier, n=3)]
    report = render_report(rows, n=3)

    assert "Lane misses" in report
    assert "t_policy" in report
    assert summary(rows, n=3)["lane_accuracy"] == 0.0


async def test_as_of_mismatch_is_counted_separately_from_lane_hit() -> None:
    """Lane right, ``as_of`` wrong: lane acc stays 100%, as_of acc drops to 0."""
    # Correct lane, missing as_of.
    classifier = GatewayLaneClassifier(
        gateway=FakeGateway(model=FakeChatModel(script=[_reply(Lane.POLICY, None)] * 3)),
        caller=FakeCaller(user_id="t"),
    )

    rows = [await run_case(_AS_OF, classifier=classifier, n=3)]
    s = summary(rows, n=3)

    assert s["lane_accuracy"] == 1.0
    assert s["as_of_accuracy"] == 0.0


def test_load_cases_reads_the_golden_yaml_and_every_row_has_a_valid_lane() -> None:
    """The real ``evals/golden/lane/cases.yaml`` loads cleanly and every row names one of the
    four Lane enum values."""
    assert DEFAULT_CASES_PATH.exists(), f"missing golden file: {DEFAULT_CASES_PATH}"
    cases = load_cases(DEFAULT_CASES_PATH)
    assert cases
    assert all(isinstance(case.expected_lane, Lane) for case in cases)
    # EX-14, EX-24, EX-33, EX-07, EX-09, EX-10, EX-11, EX-21 are all named in the issue.
    ids = {case.id for case in cases}
    for required in (
        "ex14_ocr_accuracy",
        "ex24_qcbs_bid_comparison",
        "ex33_saifi_feeder_outages",
        "ex07_not_found_fallback",
        "ex09_letter_drafting",
        "ex10_minutes",
        "ex11_mis_summary",
        "ex21_make_more_formal",
    ):
        assert required in ids, f"golden missing {required}"


def test_load_cases_rejects_an_unknown_lane(tmp_path: Path) -> None:
    """A typo in ``expected_lane`` is caught by ``Lane(...)``'s ValueError, not silently coerced."""
    bad = tmp_path / "cases.yaml"
    bad.write_text(
        "cases:\n  - id: typo\n    query: hi\n    expected_lane: polcy\n    expected_as_of: null\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="polcy"):
        load_cases(bad)


async def test_a_case_with_notes_stays_annotated_in_the_misses_table() -> None:
    """``notes`` appears in the misses table so the reviewer can tell why the case exists."""
    case = replace(_POLICY, notes="EX-14 regression")
    classifier = GatewayLaneClassifier(
        gateway=FakeGateway(model=FakeChatModel(script=[_reply(Lane.OUT_OF_SCOPE)])),
        caller=FakeCaller(user_id="t"),
    )

    rows = [await run_case(case, classifier=classifier, n=1)]

    assert "EX-14 regression" in render_report(rows, n=1)


def test_every_golden_case_has_non_empty_notes() -> None:
    """Every row in the real golden file has a human-readable ``notes`` string, so a YAML
    typo like an unquoted ``#`` (which parses as a comment and loads ``null``) does not pass
    silently. Guards against the ``notes: #510 item 3`` kind of bug Lourdu flagged on #758.
    """
    cases = load_cases(DEFAULT_CASES_PATH)
    missing = [case.id for case in cases if not case.notes]
    assert not missing, f"cases with empty notes: {missing}"
