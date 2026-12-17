"""Tool permission and approval: rights first, then approval for writes that covers every
record, and OT / SCADA / disconnect tools refused outright (I-7, I-8)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from utinix.shield.api import CheckId, Shield, ShieldPorts, explain
from utinix.shield.fakes import FakeClock, FakeDecisionSink
from utinix.shield.internal.decision_log import to_log_row
from utinix.shield.ports import CheckContext, Outcome, RailMode, ToolCall

GRANTED = frozenset({"ticket.search", "ticket.close", "scada.read_feeder"})
CALL = ToolCall(CheckContext("r", "it_desk"), "ticket.search", writes=False, granted_tools=GRANTED)


async def check(call: ToolCall) -> tuple[Outcome, str, FakeDecisionSink]:
    sink = FakeDecisionSink()
    verdict = await Shield(ShieldPorts(sink, FakeClock())).check_tool_call(call)
    return verdict.outcome, verdict.results[0].reason, sink


@pytest.mark.parametrize(
    ("change", "outcome", "reason"),
    [
        ({}, Outcome.PASS, "read_allowed"),
        ({"tool": "hr.salary_lookup"}, Outcome.BLOCK, "beyond_rights"),
        ({"tool": "scada.read_feeder"}, Outcome.BLOCK, "forbidden_tool"),
        ({"tool": "meter.remote_disconnect"}, Outcome.BLOCK, "forbidden_tool"),
        ({"tool": "ticket.close", "writes": True}, Outcome.APPROVAL, "write_needs_approval"),
        (
            {"tool": "ticket.close", "writes": True, "items": 12, "approval_id": "ar1",
             "approved_items": 1},
            Outcome.APPROVAL,
            "bulk_not_covered",
        ),
        (
            {"tool": "ticket.close", "writes": True, "approval_id": "ar1", "approved_items": 1},
            Outcome.PASS,
            "write_approved",
        ),
    ],
)  # fmt: skip
async def test_tool_calls(change: dict[str, object], outcome: Outcome, reason: str) -> None:
    got_outcome, got_reason, sink = await check(replace(CALL, **change))
    assert (got_outcome, got_reason) == (outcome, reason)
    record = sink.records[0]
    assert record.mode is RailMode.ENFORCE
    assert to_log_row(record).stage == "tool_output"
    assert explain(record)


def test_the_console_shows_the_check_enforced() -> None:
    modes = {c.id: m for c, m in Shield(ShieldPorts(FakeDecisionSink(), FakeClock())).checks()}
    assert modes[CheckId.TOOL_PERMISSION] is RailMode.ENFORCE
