"""Deterministic CH-32 verification and refusal logic.

This code is pure: no I/O, no logging, no network, no database.
"""

from __future__ import annotations

import re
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

_QUOTE_MAP = str.maketrans(
    {
        "“": '"',
        "”": '"',
        "„": '"',
        "‘": "'",
        "’": "'",
        "‚": "'",
    }
)
_DASH_MAP = str.maketrans(
    {
        "–": "-",
        "—": "-",
        "−": "-",
    }
)
# Markdown emphasis and table pipes a chunker leaves in the body; the verifier strips them
# so the model's quote of the running sentence matches the chunk (#77).
_MARKDOWN_MAP = str.maketrans({"*": "", "_": "", "|": " ", "~": ""})
# Markdown backslash-escapes for the characters above. CommonMark renders ``\|`` as a literal
# pipe inside a table cell, so the verifier drops the backslash and lets the usual map decide
# the character (#510 item 3: a cell written as ``A \| B`` must match the chunk's ``A | B``).
_MARKDOWN_ESCAPE_RE = re.compile(r"\\([|*_~])")
# Markers that start a list item on a line. Stripped per-line before the whitespace collapse.
_LIST_MARKER_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+")
# A bullet the model kept after joining a list onto one line ("Energy charge: - First 50"),
# and a markdown table's separator cells ("|---|:---:|"), whose count the model gets wrong.
_INLINE_BULLET_RE = re.compile(r"(?:(?<=\s)|^)[-+](?=\s)")
_TABLE_RULE_RE = re.compile(r"(?:(?<=\s)|^):?-{3,}:?(?=\s|$)")
# Devanagari danda (॥, ।) is a sentence terminator; policy quotes often paraphrase it as ``.``.
_DANDA_MAP = str.maketrans({"\u0964": ".", "\u0965": "."})
# Characters the verifier removes before matching: zero-width joiners (ZWJ, ZWNJ, ZWSP), the
# soft hyphen, and any other Unicode format control the font or PDF extractor inserted.
_FORMAT_STRIP = frozenset({"\u200b", "\u200c", "\u200d", "\u200e", "\u200f", "\ufeff", "\u00ad"})
# Trailing punctuation the model adds (or that the chunker left on the sentence end). Stripped
# from the model's quote so "The fixed charge is Rs 30 per kW." matches "…Rs 30 per kW" in a
# chunk that joined it to the next line.
_TRAILING_PUNCT = ".,;:!?।॥"


def _is_stripped_control(ch: str) -> bool:
    """ZWJ/ZWNJ/soft-hyphen and other `Cf` marks neither reader shows."""
    return ch in _FORMAT_STRIP or unicodedata.category(ch) == "Cf"


def fold_char(ch: str) -> str:
    """Per-character normalisation, callable one char at a time (used by ``original_span``).

    Applies NFKC, fold tables, danda and markdown strip — but not list markers, whitespace
    collapse, trailing-punct strip or casefold. Ligatures like ``ﬁ`` may expand to more than
    one character; callers must handle that. Returns ``""`` for a format control or a
    markdown character that disappears.
    """
    if _is_stripped_control(ch):
        return ""
    out = unicodedata.normalize("NFKC", ch)
    out = out.translate(_MARKDOWN_MAP)
    out = out.translate(_QUOTE_MAP).translate(_DASH_MAP).translate(_DANDA_MAP)
    return out


def normalize_for_verify(s: str) -> str:
    """Normalize a string so verifier substring matching is stable (#77).

    Ten passes, in this order:

    1. Unicode NFKC normalization (composes accents and folds ligatures such as ``ﬁ`` → ``fi``).
    2. Remove zero-width joiners (ZWJ, ZWNJ, ZWSP), the soft hyphen and other `Cf` format
       controls — none are shown to the reader on either side, but they break substring
       matching without warning.
    3. Drop the backslash from markdown escapes (``\\|``, ``\\*``, ``\\_``, ``\\~``) so a
       cell written as ``A \\| B`` matches the chunk's ``A | B`` (#510 item 3).
    4. Strip markdown emphasis (``**``, ``_``, ``~``) and table pipes, and the list marker
       at the start of each line, so a chunker that left formatting in the body does not
       stop a correct quote from matching. After the dash fold, a lone ``-`` or ``+`` bullet
       inside a line and a table separator cell (``---``) go too: the model joins a list onto
       one line and miscounts separator cells, and both refused answers on Spark A.
    5. Curly quote fold to ASCII ``"`` and ``'``.
    6. Dash fold (en-dash, em-dash, minus) to ASCII hyphen.
    7. Fold Devanagari danda ``।`` and double danda ``॥`` to ``.``.
    8. Collapse any ``\\s+`` run to a single space, strip ends.
    9. Strip trailing punctuation (``.,;:!?।॥``) so the model's "sentence." matches the
       chunk's "sentence" even when the chunker left it joined to the next line.
    10. Casefold — policy quotes compare without regard to case, since a mid-sentence quote
        often capitalises its first letter and the chunk's running text does not.

    Called on both the stored chunk text and the model's quote before substring comparison.
    """
    out = unicodedata.normalize("NFKC", s)
    out = "".join(ch for ch in out if not _is_stripped_control(ch))
    out = _MARKDOWN_ESCAPE_RE.sub(r"\1", out)
    lines = [_LIST_MARKER_RE.sub("", line) for line in out.splitlines()]
    out = "\n".join(lines).translate(_MARKDOWN_MAP)
    out = out.translate(_QUOTE_MAP).translate(_DASH_MAP).translate(_DANDA_MAP)
    out = _INLINE_BULLET_RE.sub(" ", _TABLE_RULE_RE.sub(" ", out))
    out = " ".join(out.split()).strip(_TRAILING_PUNCT).strip()
    return out.casefold()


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
