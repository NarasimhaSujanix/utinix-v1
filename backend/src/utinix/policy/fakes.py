"""In-memory fakes for Policy's ports, with production semantics.

`FakePolicy` is the real `PolicyReader` over Vault's in-memory `FakePolicyValueReader`, so it
validates and fails exactly as production does.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

from collections.abc import Mapping

from utinix.policy.api import PolicyReader
from utinix.vault.fakes import FakePolicyValueReader


class FakePolicy(PolicyReader):
    """Implements `PolicyPort`. `store.values[(key, scope)] = value` stands in for an applied
    ChangeRequest; `store.broken = True` simulates a database outage."""

    def __init__(self, values: Mapping[tuple[str, str], object] | None = None) -> None:
        self.store = FakePolicyValueReader(values=dict(values or {}))
        super().__init__(self.store)
