"""Shield's public surface. Other layers call these; everything else in Shield is private.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from utinix.contracts.text import MaskedText
from utinix.shield.internal.engine import Rail, StageRun
from utinix.shield.internal.input_rails import HiddenTextRail
from utinix.shield.internal.prepare import PreparedInput, guess_language, prepare
from utinix.shield.internal.tier0 import mask_text
from utinix.shield.ports import (
    Clock,
    DecisionSink,
    InputRequest,
    LanguageIdentifier,
    MaskReport,
    RailMode,
    Stage,
    Verdict,
)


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


@dataclass(frozen=True, slots=True)
class ShieldPorts:
    """What Shield needs from other layers. A rail whose model port is missing is not run."""

    sink: DecisionSink
    clock: Clock
    language: LanguageIdentifier | None = None


class Shield:
    """Checks around the model (plan 03, section 4.4). ``modes`` (from policy) overrides each
    rail's default mode by name."""

    def __init__(self, ports: ShieldPorts, modes: Mapping[str, RailMode] | None = None) -> None:
        self._ports = ports
        self._modes = dict(modes or {})

    def _run(self, stage: Stage) -> StageRun:
        return StageRun(stage, self._ports.sink, self._ports.clock, self._modes)

    def input_rails(self) -> list[Rail[PreparedInput]]:
        """Rails run on every masked user message."""
        return [HiddenTextRail()]

    async def check_input(self, request: InputRequest) -> Verdict:
        """Check a masked user message before it reaches the model."""
        prepared = prepare(request.text.value)
        identifier = self._ports.language
        language = (
            await identifier.identify(prepared.scan_text)
            if identifier
            else guess_language(prepared)
        )
        item = PreparedInput(request, prepared, language)
        verdict = await self._run(Stage.INPUT).run(request.context, self.input_rails(), item)
        return replace(verdict, language=language.code)
