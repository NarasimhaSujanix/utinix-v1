"""In-memory fakes for the four-eyes services (ADR 0024, #326).

The fakes enforce the separation rule inside `approve`: a unit test that swaps the service
for a stub must still fail if it tries to self-approve. Defence in depth.

Owner: Weave (Madhan).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
from uuid import UUID

from utinix.weave.approvals.types import (
    ActionApproval,
    ActionRequest,
    ChangeApproval,
    ChangeRequest,
)


@dataclass
class FakeActionRequestStore:
    """`ActionRequestStore` in memory. Honours the separation rule in `approve`."""

    rows: dict[UUID, ActionRequest] = field(default_factory=dict[UUID, ActionRequest])

    async def open(self, request: ActionRequest) -> None:
        if request.request_id in self.rows:
            raise ValueError(f"duplicate action request_id {request.request_id}")
        self.rows[request.request_id] = request

    async def get(self, request_id: UUID) -> ActionRequest | None:
        return self.rows.get(request_id)

    async def approve(self, request_id: UUID, approval: ActionApproval) -> ActionRequest:
        stored = self.rows.get(request_id)
        if stored is None:
            raise LookupError(f"no such action request {request_id}")
        if stored.decided is not None:
            raise ValueError("already decided")
        if stored.requester_hmac == approval.approver_hmac:
            raise ValueError("approver must not be the requester (I-8)")
        updated = replace(stored, decided=approval)
        self.rows[request_id] = updated
        return updated


@dataclass
class FakeChangeRequestStore:
    """`ChangeRequestStore` in memory. Honours the separation rule in `approve`."""

    rows: dict[UUID, ChangeRequest] = field(default_factory=dict[UUID, ChangeRequest])

    async def open(self, request: ChangeRequest) -> None:
        if request.request_id in self.rows:
            raise ValueError(f"duplicate change request_id {request.request_id}")
        self.rows[request.request_id] = request

    async def get(self, request_id: UUID) -> ChangeRequest | None:
        return self.rows.get(request_id)

    async def approve(self, request_id: UUID, approval: ChangeApproval) -> ChangeRequest:
        stored = self.rows.get(request_id)
        if stored is None:
            raise LookupError(f"no such change request {request_id}")
        if stored.decided is not None:
            raise ValueError("already decided")
        if stored.requester_hmac == approval.approver_hmac:
            raise ValueError("approver must not be the requester (I-9)")
        updated = replace(stored, decided=approval)
        self.rows[request_id] = updated
        return updated


@dataclass
class FakeApprovalAuditSink:
    """`ApprovalAuditSink` in memory. Tests assert the audit shape: codes only (I-1)."""

    actions_approved: list[dict[str, object]] = field(default_factory=list[dict[str, object]])
    changes_applied: list[dict[str, object]] = field(default_factory=list[dict[str, object]])

    async def record_action_approved(  # noqa: PLR0913 (kwargs-only; mirrors audit row shape)
        self,
        *,
        request_id: UUID,
        action: str,
        target: str,
        requester_hmac: str,
        approver_hmac: str,
        at: datetime,
    ) -> None:
        self.actions_approved.append(
            {
                "request_id": request_id,
                "action": action,
                "target": target,
                "requester_hmac": requester_hmac,
                "approver_hmac": approver_hmac,
                "at": at,
            }
        )

    async def record_change_applied(
        self,
        *,
        request_id: UUID,
        scope: str,
        requester_hmac: str,
        approver_hmac: str,
        at: datetime,
    ) -> None:
        self.changes_applied.append(
            {
                "request_id": request_id,
                "scope": scope,
                "requester_hmac": requester_hmac,
                "approver_hmac": approver_hmac,
                "at": at,
            }
        )
