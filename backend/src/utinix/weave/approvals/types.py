"""Value types for the four-eyes services (ADR 0024, #326).

Codes-only payloads: a request's `payload` / `before` / `after` carries ids, enum values,
integers, bools, Nones, and shallow lists / dicts of these. The audit row (I-1) and the
stored row (CERT-In I-11) both keep the same shape; no text fields, no names.

Owner: Weave (Madhan).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True, slots=True)
class ActionApproval:
    """One approval of an ActionRequest (I-8)."""

    approver_hmac: str
    approved_at: datetime


@dataclass(frozen=True, slots=True)
class ActionRequest:
    """A proposed I-8 write, pending until an approver other than the requester approves."""

    request_id: UUID
    requester_hmac: str
    action: str  # dotted code: e.g. "assistant.publish", "agent.enable"
    target: str  # codes-only: e.g. "assistant:<uuid>", "tool:<name>"
    payload: Mapping[str, object]  # codes/ids/enums/numbers only (I-1)
    created_at: datetime
    decided: ActionApproval | None = None  # None while pending

    @property
    def pending(self) -> bool:
        return self.decided is None


@dataclass(frozen=True, slots=True)
class ChangeApproval:
    """One approval of a ChangeRequest (I-9)."""

    approver_hmac: str
    approved_at: datetime


@dataclass(frozen=True, slots=True)
class ChangeRequest:
    """A proposed I-9 four-eyes change to a policy value."""

    request_id: UUID
    requester_hmac: str
    scope: str  # the policy key, e.g. "cortex.alias.reason.rpm"
    before: object  # current value (codes/ids only)
    after: object  # proposed value (codes/ids only)
    created_at: datetime
    decided: ChangeApproval | None = None

    @property
    def pending(self) -> bool:
        return self.decided is None
