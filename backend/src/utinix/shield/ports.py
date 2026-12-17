"""Ports Shield offers. Weave and Relay call ``Masker.mask`` at ingress (CH-33, I-6).

Every port has a fake in ``fakes.py`` with production semantics.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, runtime_checkable

from utinix.contracts.text import MaskedText


class IdentifierKind(StrEnum):
    """Identifiers Tier-0 masks at ingress (plan 03, section 4.4 step 2)."""

    AADHAAR = "aadhaar"
    PHONE = "phone"
    CONSUMER_NUMBER = "consumer_number"
    PAN = "pan"
    BANK_ACCOUNT = "bank_account"
    LONG_NUMBER = "long_number"  # 19+ digits, masked so no identifier can hide inside


@dataclass(frozen=True, slots=True)
class MaskReport:
    """Masked text plus how many identifiers of each kind were masked.

    Counts carry no content, so they may go to the decision log and traces (I-1). No original
    value or reverse map is kept, so nothing can be unmasked (I-6).
    """

    text: MaskedText
    counts: Mapping[IdentifierKind, int]

    @property
    def total(self) -> int:
        return sum(self.counts.values())


@runtime_checkable
class Masker(Protocol):
    """Masks every Tier-0 identifier before the text is stored, embedded, logged or sent on."""

    def mask(self, text: str) -> MaskedText: ...
