"""Four-eyes services: approver-separation, codes-only, audit shape (ADR 0024, #326)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from utinix.weave.approvals import (
    ActionApproval,
    Approvals,
    ApproverIsRequesterError,
    ChangeApproval,
    CodesOnlyError,
    UnknownRequestError,
)
from utinix.weave.approvals.fakes import (
    FakeActionRequestStore,
    FakeApprovalAuditSink,
    FakeChangeRequestStore,
)


@dataclass
class StepClock:
    """Deterministic clock: advances one second each read."""

    at: datetime = datetime(2026, 12, 23, 10, 0, 0, tzinfo=UTC)

    def now(self) -> datetime:
        self.at += timedelta(seconds=1)
        return self.at


ApprovalsFixture = tuple[
    Approvals, FakeActionRequestStore, FakeChangeRequestStore, FakeApprovalAuditSink
]


@pytest.fixture
def approvals() -> ApprovalsFixture:
    actions = FakeActionRequestStore()
    changes = FakeChangeRequestStore()
    audit = FakeApprovalAuditSink()
    svc = Approvals(actions=actions, changes=changes, audit=audit, clock=StepClock())
    return svc, actions, changes, audit


async def test_request_action_opens_a_pending_request(approvals: ApprovalsFixture) -> None:
    svc, actions, _, audit = approvals
    request = await svc.request_action(
        requester_hmac="alice-hmac",
        action="assistant.publish",
        target="assistant:" + str(uuid4()),
        payload={"version": 3},
    )
    assert request.pending
    assert request.requester_hmac == "alice-hmac"
    assert actions.rows[request.request_id] is request
    assert audit.actions_approved == []  # audit is on approve, not on open


async def test_approve_action_records_audit_and_marks_decided(approvals: ApprovalsFixture) -> None:
    svc, _, _, audit = approvals
    request = await svc.request_action(
        requester_hmac="alice", action="agent.enable", target="agent:1", payload={}
    )
    approval = await svc.approve_action(request_id=request.request_id, approver_hmac="bob")
    assert isinstance(approval, ActionApproval)
    assert approval.approver_hmac == "bob"
    assert len(audit.actions_approved) == 1
    row = audit.actions_approved[0]
    assert row["action"] == "agent.enable"
    assert row["requester_hmac"] == "alice"
    assert row["approver_hmac"] == "bob"
    # codes only: no text fields, no names, no emails
    assert set(row.keys()) == {
        "request_id",
        "action",
        "target",
        "requester_hmac",
        "approver_hmac",
        "at",
    }


async def test_approver_cannot_be_requester_at_service_level(approvals: ApprovalsFixture) -> None:
    """I-8: service refuses *before* the storage write, so a buggy adapter can't land it."""
    svc, actions, _, audit = approvals
    request = await svc.request_action(
        requester_hmac="alice", action="assistant.publish", target="assistant:1", payload={}
    )
    with pytest.raises(ApproverIsRequesterError):
        await svc.approve_action(request_id=request.request_id, approver_hmac="alice")
    # Nothing landed on the storage, nothing in the audit log.
    assert actions.rows[request.request_id].pending
    assert audit.actions_approved == []


async def test_approver_cannot_be_requester_at_fake_level(approvals: ApprovalsFixture) -> None:
    """Second line of defence: the fake refuses even if a test calls `approve` directly."""
    svc, actions, _, _ = approvals
    request = await svc.request_action(
        requester_hmac="alice", action="agent.enable", target="agent:1", payload={}
    )
    with pytest.raises(ValueError, match="approver must not be the requester"):
        await actions.approve(
            request.request_id,
            ActionApproval(approver_hmac="alice", approved_at=datetime.now(UTC)),
        )


async def test_approve_same_request_twice_is_refused(approvals: ApprovalsFixture) -> None:
    svc, _, _, audit = approvals
    request = await svc.request_action(
        requester_hmac="alice", action="agent.enable", target="agent:1", payload={}
    )
    await svc.approve_action(request_id=request.request_id, approver_hmac="bob")
    with pytest.raises(ValueError, match="already decided"):
        await svc.approve_action(request_id=request.request_id, approver_hmac="carol")
    # Second attempt did not write a second audit row.
    assert len(audit.actions_approved) == 1


async def test_approve_unknown_action_raises_unknown_request(approvals: ApprovalsFixture) -> None:
    svc, _, _, _ = approvals
    with pytest.raises(UnknownRequestError):
        await svc.approve_action(request_id=uuid4(), approver_hmac="bob")


async def test_codes_only_rejects_text_in_payload(approvals: ApprovalsFixture) -> None:
    svc, _, _, _ = approvals
    too_long = "x" * 200  # > _MAX_CODE_LEN
    with pytest.raises(CodesOnlyError, match="longer than"):
        await svc.request_action(
            requester_hmac="alice",
            action="agent.enable",
            target="agent:1",
            payload={"note": too_long},
        )


async def test_codes_only_rejects_non_serialisable_values(approvals: ApprovalsFixture) -> None:
    svc, _, _, _ = approvals
    with pytest.raises(CodesOnlyError):
        await svc.request_action(
            requester_hmac="alice",
            action="agent.enable",
            target="agent:1",
            payload={"when": datetime.now(UTC)},  # datetime isn't codes-only
        )


async def test_codes_only_rejects_deep_nesting(approvals: ApprovalsFixture) -> None:
    svc, _, _, _ = approvals
    deep = {"a": {"b": {"c": {"d": 1}}}}  # depth 4
    with pytest.raises(CodesOnlyError, match="nested beyond"):
        await svc.request_action(
            requester_hmac="alice",
            action="agent.enable",
            target="agent:1",
            payload=deep,
        )


async def test_request_change_and_approve_change_full_cycle(approvals: ApprovalsFixture) -> None:
    svc, _, changes, audit = approvals
    request = await svc.request_change(
        requester_hmac="alice",
        scope="cortex.alias.reason.rpm",
        before=120,
        after=180,
    )
    approval = await svc.approve_change(request_id=request.request_id, approver_hmac="bob")
    assert isinstance(approval, ChangeApproval)
    stored = changes.rows[request.request_id]
    assert stored.decided == approval
    assert len(audit.changes_applied) == 1
    row = audit.changes_applied[0]
    assert row["scope"] == "cortex.alias.reason.rpm"
    assert set(row.keys()) == {"request_id", "scope", "requester_hmac", "approver_hmac", "at"}


async def test_change_approver_cannot_be_requester(approvals: ApprovalsFixture) -> None:
    svc, _, _, audit = approvals
    request = await svc.request_change(
        requester_hmac="alice", scope="conduit.lane.chat.burst", before=10, after=20
    )
    with pytest.raises(ApproverIsRequesterError):
        await svc.approve_change(request_id=request.request_id, approver_hmac="alice")
    assert audit.changes_applied == []


async def test_bad_code_fields_are_rejected(approvals: ApprovalsFixture) -> None:
    svc, _, _, _ = approvals
    with pytest.raises(CodesOnlyError, match="action"):
        await svc.request_action(requester_hmac="alice", action="", target="agent:1", payload={})
    with pytest.raises(CodesOnlyError, match="target"):
        await svc.request_action(
            requester_hmac="alice", action="agent.enable", target="", payload={}
        )
    with pytest.raises(CodesOnlyError, match="requester_hmac"):
        await svc.request_action(
            requester_hmac="", action="agent.enable", target="agent:1", payload={}
        )
