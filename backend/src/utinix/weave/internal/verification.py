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


# #418: the answer model shortens a long list clause with ``...`` or ``…``. If every piece of
# the elided quote is found in the chunk in order within this many normalised characters, the
# quote is repaired to the chunk's exact span before the verifier sees it; otherwise the quote
# stays as it was and the verifier refuses. The window is generous but finite: a tariff clause
# or a leave table fits well inside 400, and a quote that jumps the whole chunk is almost
# always two unrelated clauses the model joined.
_MAX_ELIDED_SPAN_NORM = 400
_ELLIPSIS_RE = re.compile(r"\.{3,}|…")


def _normalised_with_index(text: str) -> tuple[str, list[int]]:
    """``normalize_for_verify(text)`` with a per-character index back to ``text``.

    Each character of the returned string carries the original index it came from, so a match
    at position ``k`` can be mapped back to ``text[index[k]]``. Deterministic; the folds are
    the same ones ``normalize_for_verify`` applies, in the same order. See ``original_span``
    in ``fsm.py`` for the same mapping used to show the full source span under a verified
    quote; the two share logic that a later PR can dedupe.
    """
    chars: list[str] = []
    index: list[int] = []
    for i, ch in enumerate(text):
        if ch.isspace():
            if chars and chars[-1] != " ":
                chars.append(" ")
                index.append(i)
            continue
        folded = fold_char(ch)
        if not folded:
            continue
        for sub in folded.casefold():
            chars.append(sub)
            index.append(i)
    # Trim one leading space, if the input started with whitespace.
    if chars and chars[0] == " ":
        chars = chars[1:]
        index = index[1:]
    return "".join(chars), index


def repair_elided_quote(quote: str, chunk_text: str) -> str:
    """Return the chunk's exact span when ``quote`` is an ellipsis-joined excerpt of it.

    The answer model shortens a long list clause ("...kW: Rs 25; ... 6 kW: Rs 150; ...") and
    the verifier refuses the elided string; #418 sees this on 5 of 5 runs for tariff tables.
    This function splits the quote on ``...`` / ``…``, normalises each fragment, and looks for
    them in order inside the normalised chunk. When all fragments are found, with the first
    and last within ``_MAX_ELIDED_SPAN_NORM`` normalised characters of each other, the span
    from the first fragment's start to the last fragment's end in the original chunk is
    returned. The replacement is word-for-word from the source, so I-4 still holds. When any
    fragment is missing, out of order, or the span is wider than the window, the original
    quote is returned and the verifier refuses as before.
    """
    if "..." not in quote and "…" not in quote:
        return quote
    fragments = [f for f in (p.strip() for p in _ELLIPSIS_RE.split(quote)) if f]
    if len(fragments) < 2:
        return quote
    norm_chunk, index = _normalised_with_index(chunk_text)
    cursor = 0
    first_norm_start = -1
    first_orig_start = -1
    last_orig_end = -1
    for i, fragment in enumerate(fragments):
        needle = normalize_for_verify(fragment)
        if not needle:
            return quote
        found = norm_chunk.find(needle, cursor)
        if found < 0:
            return quote
        end_norm = found + len(needle)
        if i == 0:
            first_norm_start = found
            first_orig_start = index[found]
        last_orig_end = index[end_norm - 1] + 1
        cursor = end_norm
    if cursor - first_norm_start > _MAX_ELIDED_SPAN_NORM:
        return quote
    return chunk_text[first_orig_start:last_orig_end]


def repair_elided_citations(
    citations: Sequence[Citation], evidence: Sequence[EvidenceChunk]
) -> tuple[Citation, ...]:
    """Each citation with its elided quote replaced by the exact chunk span, when possible.

    A citation whose quote has no ``...`` is passed through unchanged; a citation whose chunk
    is not in the evidence is also passed through (the verifier then fails it). Called from
    the FSM right before ``verifier.verify`` (#418).
    """
    by_id = {chunk.chunk_id: chunk for chunk in evidence}
    out: list[Citation] = []
    for citation in citations:
        chunk = by_id.get(citation.chunk_id)
        if chunk is None:
            out.append(citation)
            continue
        repaired = repair_elided_quote(citation.quote, chunk.text)
        if repaired == citation.quote:
            out.append(citation)
        else:
            out.append(Citation(ref=citation.ref, chunk_id=citation.chunk_id, quote=repaired))
    return tuple(out)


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
