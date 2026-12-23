"""Storage and audit ports for the four-eyes services (ADR 0024, #326).

Implemented by Vault (persistent, Postgres) and by `weave.approvals.fakes` (in-memory for
unit tests). The adapters do not relitigate the separation rule — the service does — but the
fake does, as a defence against a unit test that swaps the service for a stub (ADR 0024).

Owner: Weave (Madhan); Postgres adapters: Vault (Indra).
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable
from uuid import UUID

from utinix.weave.approvals.types import (
    ActionApproval,
    ActionRequest,
    ChangeApproval,
    ChangeRequest,
)


@runtime_checkable
class ActionRequestStore(Protocol):
    """Pending and decided I-8 ActionRequests."""

    async def open(self, request: ActionRequest) -> None:
        """Persist a new pending request. Raises ValueError if `request_id` already exists."""
        ...

    async def get(self, request_id: UUID) -> ActionRequest | None:
        """The request, pending or decided; `None` if no such id."""
        ...

    async def approve(self, request_id: UUID, approval: ActionApproval) -> ActionRequest:
        """Attach the approval and return the updated request.

        Raises `LookupError` if `request_id` is unknown. Raises `ValueError` if
        `approval.approver_hmac` equals the stored `requester_hmac` (second-line separation
        check; the service refuses first, ADR 0024). Raises `ValueError` if already decided.
        """
        ...


@runtime_checkable
class ChangeRequestStore(Protocol):
    """Pending and decided I-9 ChangeRequests (policy writes)."""

    async def open(self, request: ChangeRequest) -> None: ...

    async def get(self, request_id: UUID) -> ChangeRequest | None: ...

    async def approve(self, request_id: UUID, approval: ChangeApproval) -> ChangeRequest: ...


@runtime_checkable
class ApprovalAuditSink(Protocol):
    """Writes one `utinix_audit` row per approve (I-11, 180-day retention).

    Separate from the chat `AuditSink` in `weave/ports.py`: that port records chat-FSM
    transitions keyed by `message_id`; approvals are keyed by `request_id` and have a
    different audit code family. Keeping them on separate ports prevents a change to one
    from forcing an unrelated migration on the other.
    """

    async def record_action_approved(  # noqa: PLR0913 (kwargs-only; mirrors audit row shape)
        self,
        *,
        request_id: UUID,
        action: str,
        target: str,
        requester_hmac: str,
        approver_hmac: str,
        at: datetime,
    ) -> None: ...

    async def record_change_applied(
        self,
        *,
        request_id: UUID,
        scope: str,
        requester_hmac: str,
        approver_hmac: str,
        at: datetime,
    ) -> None: ...
