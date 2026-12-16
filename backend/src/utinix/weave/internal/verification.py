"""Deterministic CH-32 verification and refusal logic.

This code is pure: no I/O, no logging, no network, no database.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence

from utinix.weave.api import (
    Citation,
    Decision,
    EvidenceChunk,
    GroundedAnswer,
    RefusalType,
    VerificationResult,
)

OUT_OF_SCOPE_LANES = frozenset({"out_of_scope", "chit_chat"})

_BOM = "﻿"
_QUOTE_MAP = str.maketrans(
    {
        "“": '"',  # LEFT DOUBLE QUOTATION MARK
        "”": '"',  # RIGHT DOUBLE QUOTATION MARK
        "„": '"',  # DOUBLE LOW-9
        "‘": "'",  # LEFT SINGLE QUOTATION MARK
        "’": "'",  # RIGHT SINGLE QUOTATION MARK
        "‚": "'",  # SINGLE LOW-9
    }
)
_DASH_MAP = str.maketrans(
    {
        "–": "-",  # EN DASH
        "—": "-",  # EM DASH
        "−": "-",  # MINUS SIGN
    }
)


def normalize_for_verify(s: str) -> str:
    """Normalize a string so verifier substring matching is stable.

    Four passes (case preserved — policy quotes depend on it):
    1. Unicode NFC normalization (composes accents; strips BOM).
    2. Curly quote fold to ASCII ``"`` and ``'``.
    3. Dash fold (en-dash, em-dash, minus) to ASCII hyphen.
    4. Collapse any ``\\s+`` run to a single space; strip ends.

    The verifier applies this to BOTH the stored chunk text and the
    model's quote, then checks substring. This closes the 20%-false-refusal
    gap the previous attempt bled on without allowing semantic paraphrase.
    """
    out = unicodedata.normalize("NFC", s).replace(_BOM, "")
    out = out.translate(_QUOTE_MAP).translate(_DASH_MAP)
    out = " ".join(out.split())
    return out


def verify_citations(
    citations: Sequence[Citation], evidence: Sequence[EvidenceChunk]
) -> VerificationResult:
    """Check every citation against retrieved evidence.

    Rules (fail closed):
    - there must be at least one citation
    - cited chunk must exist in the provided evidence
    - quote must be a non-empty substring of the chunk's text after
      :func:`normalize_for_verify` is applied to both
    """
    if not citations:
        return VerificationResult(ok=False, reason="no_citations")

    chunks_by_id = {chunk.chunk_id: chunk for chunk in evidence}
    invalid: list[int] = []
    for citation in citations:
        chunk = chunks_by_id.get(citation.chunk_id)
        if chunk is None:
            invalid.append(citation.ref)
            continue
        quote_n = normalize_for_verify(citation.quote)
        if not quote_n or quote_n not in normalize_for_verify(chunk.text):
            invalid.append(citation.ref)

    if invalid:
        return VerificationResult(ok=False, reason="invalid_citation", invalid_refs=tuple(invalid))
    return VerificationResult(ok=True)


def decide_answer(
    *,
    answer: GroundedAnswer,
    evidence: Sequence[EvidenceChunk],
    lane: str,
    has_permitted_evidence: bool,
) -> Decision:
    """Decide whether an answer can be emitted or must be refused.

    CH-32 / I-4: policy answers need verified citations, otherwise a typed refusal.
    Permission is signalled by the caller (Vault decides access in SQL, I-5).
    """
    if lane in OUT_OF_SCOPE_LANES:
        return Decision(outcome="refused", refusal_type=RefusalType.OUT_OF_SCOPE, reason="lane")

    if not has_permitted_evidence or not evidence:
        # Caller indicates access was denied, or retrieval returned nothing usable.
        refusal = RefusalType.NOT_PERMITTED if not has_permitted_evidence else RefusalType.NOT_FOUND
        return Decision(outcome="refused", refusal_type=refusal, reason="no_evidence")

    if not answer.answer.strip():
        return Decision(
            outcome="refused", refusal_type=RefusalType.NOT_FOUND, reason="empty_answer"
        )

    verification = verify_citations(answer.citations, evidence)
    if not verification.ok:
        return Decision(
            outcome="refused",
            refusal_type=RefusalType.NOT_FOUND,
            reason=verification.reason,
        )

    return Decision(outcome="answered")
