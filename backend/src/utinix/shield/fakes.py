"""In-memory fakes for every Shield port, with production semantics.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

from dataclasses import dataclass

from utinix.contracts.text import MaskedText
from utinix.shield.internal.tier0 import mask_text


@dataclass
class FakeMasker:
    """Implements ``Masker`` with the real Tier-0 rules, which are pure and fast.

    It counts calls so a test can assert masking happened, and never keeps the text (I-1).
    """

    calls: int = 0

    def mask(self, text: str) -> MaskedText:
        self.calls += 1
        return mask_text(text).text
