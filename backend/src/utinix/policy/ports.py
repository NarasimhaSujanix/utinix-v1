"""Ports Policy offers and consumes.

Offered: `PolicyPort`, `policy.get(key, scope)`, which Conduit consumes as `GatewayPolicyPort`.
Consumed: Vault's read-only `PolicyValueReader` over `governance.policy_value`. Neither has a
write method: a value changes only when an approved four-eyes ChangeRequest is applied (I-9).

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from utinix.vault.ports import PolicyValueReader

__all__ = ["PolicyPort", "PolicyValueReader"]


class PolicyPort(Protocol):
    """The current, validated value of a policy object for a scope.

    Raises `PolicyValueMissing` (a `LookupError`) when the key is unknown or no ChangeRequest
    has set it for the scope, `PolicyValueInvalid` (a `ValueError`) when the stored value fails
    validation, and lets storage errors (`ConnectionError`) through. It never substitutes a
    default: every failure is the caller's cue to deny.
    """

    async def get(self, key: str, scope: str) -> Mapping[str, object]: ...
