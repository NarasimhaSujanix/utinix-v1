"""Four-eyes services for ActionRequest (I-8) and ChangeRequest (I-9) writes (ADR 0024, #326).

Called by every admin Weave write endpoint (#229 children). The service owns the separation
rule — approver_hmac != requester_hmac — and refuses *before* the storage write so a buggy
adapter cannot land a self-approved request. The fake store enforces the same rule as a
second line of defence.

The codes-only check on `payload` / `before` / `after` is a boundary guard: text, names, and
emails have no business in a request row, since one `utinix_audit` row per approve carries
the same shape (I-1). Callers serialise to codes/ids before invoking the service.

Owner: Weave (Madhan).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import cast
from uuid import UUID, uuid4

from utinix.weave.approvals.ports import (
    ActionRequestStore,
    ApprovalAuditSink,
    ChangeRequestStore,
)
from utinix.weave.approvals.types import (
    ActionApproval,
    ActionRequest,
    ChangeApproval,
    ChangeRequest,
)
from utinix.weave.ports import Clock

_MAX_CODE_LEN = 128
_MAX_PAYLOAD_DEPTH = 3


class ApproverIsRequesterError(ValueError):
    """Four-eyes rule: approver_hmac must differ from requester_hmac (I-8/I-9)."""


class CodesOnlyError(ValueError):
    """A payload field is not codes-only (I-1): contained text, nested beyond depth 3, or
    a non-serialisable value. The audit row mirrors the payload shape, so this is a hard
    boundary, not a defensive-coding check."""


class UnknownRequestError(LookupError):
    """No such request_id. The admin console treats this as 404."""


def _check_code(value: object, *, name: str) -> None:  # callers may pass anything
    if not isinstance(value, str) or not value:
        raise CodesOnlyError(f"{name} must be a non-empty string")
    if len(value) > _MAX_CODE_LEN:
        raise CodesOnlyError(f"{name} longer than {_MAX_CODE_LEN} chars")


def _check_codes_only_value(value: object, *, depth: int = 0) -> None:
    if depth > _MAX_PAYLOAD_DEPTH:
        raise CodesOnlyError("payload nested beyond depth 3")
    if value is None or isinstance(value, bool | int | str):
        if isinstance(value, str) and len(value) > _MAX_CODE_LEN:
            raise CodesOnlyError(f"string longer than {_MAX_CODE_LEN} chars")
        return
    if isinstance(value, list | tuple):
        for item in cast("Sequence[object]", value):
            _check_codes_only_value(item, depth=depth + 1)
        return
    if isinstance(value, Mapping):
        for key, item in cast("Mapping[object, object]", value).items():
            if not isinstance(key, str) or len(key) > _MAX_CODE_LEN:
                raise CodesOnlyError("payload keys must be short strings")
            _check_codes_only_value(item, depth=depth + 1)
        return
    raise CodesOnlyError(f"value of type {type(value).__name__} is not codes-only")


def _check_payload(payload: Mapping[str, object]) -> None:
    _check_codes_only_value(payload)


@dataclass(frozen=True, slots=True)
class Approvals:
    """Service facade. One per request, built by the composition root; adapters are ports."""

    actions: ActionRequestStore
    changes: ChangeRequestStore
    audit: ApprovalAuditSink
    clock: Clock

    async def request_action(
        self,
        *,
        requester_hmac: str,
        action: str,
        target: str,
        payload: Mapping[str, object],
    ) -> ActionRequest:
        """Open a pending I-8 ActionRequest; another person approves it before it runs."""
        _check_code(requester_hmac, name="requester_hmac")
        _check_code(action, name="action")
        _check_code(target, name="target")
        _check_payload(payload)
        request = ActionRequest(
            request_id=uuid4(),
            requester_hmac=requester_hmac,
            action=action,
            target=target,
            payload=dict(payload),
            created_at=self.clock.now(),
        )
        await self.actions.open(request)
        return request

    async def approve_action(self, *, request_id: UUID, approver_hmac: str) -> ActionApproval:
        """Approve a pending I-8 request. Refuses self-approval before the storage write."""
        _check_code(approver_hmac, name="approver_hmac")
        stored = await self.actions.get(request_id)
        if stored is None:
            raise UnknownRequestError(f"no such action request {request_id}")
        if stored.decided is not None:
            raise ValueError("request already decided")
        if stored.requester_hmac == approver_hmac:
            raise ApproverIsRequesterError(
                "approver must not be the requester (I-8 four-eyes rule)"
            )
        approval = ActionApproval(approver_hmac=approver_hmac, approved_at=self.clock.now())
        await self.actions.approve(request_id, approval)
        await self.audit.record_action_approved(
            request_id=request_id,
            action=stored.action,
            target=stored.target,
            requester_hmac=stored.requester_hmac,
            approver_hmac=approver_hmac,
            at=approval.approved_at,
        )
        return approval

    async def request_change(
        self,
        *,
        requester_hmac: str,
        scope: str,
        before: object,
        after: object,
    ) -> ChangeRequest:
        """Open a pending I-9 four-eyes ChangeRequest for a policy value."""
        _check_code(requester_hmac, name="requester_hmac")
        _check_code(scope, name="scope")
        _check_codes_only_value(before)
        _check_codes_only_value(after)
        request = ChangeRequest(
            request_id=uuid4(),
            requester_hmac=requester_hmac,
            scope=scope,
            before=before,
            after=after,
            created_at=self.clock.now(),
        )
        await self.changes.open(request)
        return request

    async def approve_change(self, *, request_id: UUID, approver_hmac: str) -> ChangeApproval:
        """Approve a pending I-9 ChangeRequest. Refuses self-approval before the write."""
        _check_code(approver_hmac, name="approver_hmac")
        stored = await self.changes.get(request_id)
        if stored is None:
            raise UnknownRequestError(f"no such change request {request_id}")
        if stored.decided is not None:
            raise ValueError("request already decided")
        if stored.requester_hmac == approver_hmac:
            raise ApproverIsRequesterError(
                "approver must not be the requester (I-9 four-eyes rule)"
            )
        approval = ChangeApproval(approver_hmac=approver_hmac, approved_at=self.clock.now())
        await self.changes.approve(request_id, approval)
        await self.audit.record_change_applied(
            request_id=request_id,
            scope=stored.scope,
            requester_hmac=stored.requester_hmac,
            approver_hmac=approver_hmac,
            at=approval.approved_at,
        )
        return approval
