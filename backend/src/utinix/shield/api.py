"""Shield's public surface. Other layers call these; everything else in Shield is private.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

from utinix.contracts.text import MaskedText
from utinix.shield.internal.tier0 import mask_text
from utinix.shield.ports import MaskReport


def mask(text: str) -> MaskedText:
    """Mask Aadhaar, phone, consumer, PAN and bank numbers in user text (CH-33).

    The only producer of ``MaskedText`` (I-6). Call it before the text is stored, embedded,
    logged or sent to a model. There is no unmask.
    """
    return mask_text(text).text


def mask_with_report(text: str) -> MaskReport:
    """Like ``mask``, plus per-kind counts for the decision log. Counts carry no content (I-1)."""
    return mask_text(text)


class Tier0Masker:
    """Production ``Masker``: the Tier-0 rules."""

    def mask(self, text: str) -> MaskedText:
        return mask(text)
