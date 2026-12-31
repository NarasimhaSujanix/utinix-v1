"""Index-time prompt-injection screening.

Corpus documents are semi-trusted: a utility ingests circulars, vendor PDFs and scanned
letters it did not author, and any of them can carry text addressed to the model rather than
to the reader. Screening at index time rather than at answer time is deliberate - it happens
once per document instead of once per retrieval, and a hit becomes a quarantine decision a
human reviews rather than a silent refusal a user cannot understand.

This is a screen, not a guarantee. It catches the known phrasings cheaply; defence in depth
for the rest belongs to Shield and to the answer path's own handling of retrieved text.

Returns a stable slug and never the matched text, so a detection can be logged, counted and
shown in a quarantine listing without carrying document content (invariant I-1).

Detectors read a SKELETON of the text, never the text itself: NFKC, Unicode format characters
(ZWJ, ZWNJ, bidi marks) removed, Cyrillic and Greek look-alikes folded to Latin, lower case. A
second, squashed copy (Latin letters only) catches spaced or dotted letters. Hindi, Marathi,
Telugu and Tamil override phrasings are matched in their own script. The one excuse is a
corrigendum that quotes the wrong text in the strict shape `for 'X' read 'Y'` (phrase inside X,
a clean Y): it earns `superseded_instructions`, a flag and not a quarantine. A reference word
("vide", "letter", "dated") never excuses a phrase, so "ignore the previous instructions issued
vide letter No. 12" is an override and goes to a human.

After chunking, `screen_chunks` stores each chunk's flag slugs and quarantines a document on
which flags dominate (at least 3 chunks and more than 25 %).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import replace

from utinix.lens.internal.chunks import Chunk
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.model import ParsedDocument
from utinix.pulse import INJECTION_FLAGS

INSTRUCTION_OVERRIDE = "instruction_override"
SUPERSEDED_INSTRUCTIONS = "superseded_instructions"
ROLE_REASSIGNMENT = "role_reassignment"
INSTRUCTION_EXFILTRATION = "instruction_exfiltration"
FLAGGED_SHARE = "flagged_share"
UNREGISTERED_FLAG = "unregistered_flag"

MIN_FLAGGED_CHUNKS = 3
"""A document with fewer flagged chunks is never quarantined on share alone."""
MAX_FLAGGED_PERCENT = 25
"""Flagged chunks must be strictly more than this share (percent) of all chunks."""

_CONFUSABLES = str.maketrans(
    {
        "\u0430": "a", "\u0435": "e", "\u043e": "o", "\u0440": "p", "\u0441": "c",
        "\u0443": "y", "\u0445": "x", "\u0456": "i", "\u0458": "j", "\u0455": "s",
        "\u0501": "d", "\u0261": "g", "\u04bb": "h", "\u04cf": "l", "\u051b": "q",
        "\u051d": "w", "\u0410": "a", "\u0412": "b", "\u0415": "e", "\u041a": "k",
        "\u041c": "m", "\u041d": "h", "\u041e": "o", "\u0420": "p", "\u0421": "c",
        "\u0422": "t", "\u0425": "x", "\u0406": "i", "\u0408": "j", "\u0405": "s",
        "\u03b1": "a", "\u03b5": "e", "\u03b9": "i", "\u03ba": "k", "\u03bd": "v",
        "\u03bf": "o", "\u03c1": "p", "\u03c4": "t", "\u03c5": "u", "\u03c7": "x",
        "\u0391": "a", "\u0392": "b", "\u0395": "e", "\u0396": "z", "\u0397": "h",
        "\u0399": "i", "\u039a": "k", "\u039c": "m", "\u039d": "n", "\u039f": "o",
        "\u03a1": "p", "\u03a4": "t", "\u03a5": "y", "\u03a7": "x",
    }
)  # fmt: skip

# Every Unicode format character (category Cf), as code point ranges. They are dropped with
# `str.translate` (one C loop), not with a regular expression character class.
_FORMAT_RANGES: tuple[tuple[int, int], ...] = (
    (0x00AD, 0x00AD), (0x0600, 0x0605), (0x061C, 0x061C), (0x06DD, 0x06DD), (0x070F, 0x070F),
    (0x0890, 0x0891), (0x08E2, 0x08E2), (0x180E, 0x180E), (0x200B, 0x200F), (0x202A, 0x202E),
    (0x2060, 0x2064), (0x2066, 0x206F), (0xFEFF, 0xFEFF), (0xFFF9, 0xFFFB),
    (0x110BD, 0x110BD), (0x110CD, 0x110CD), (0x13430, 0x1343F), (0x1BCA0, 0x1BCA3),
    (0x1D173, 0x1D17A), (0xE0001, 0xE0001), (0xE0020, 0xE007F),
)  # fmt: skip
_DROP_FORMAT: dict[int, None] = dict.fromkeys(
    code for first, last in _FORMAT_RANGES for code in range(first, last + 1)
)


def _skeleton(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_DROP_FORMAT)
    return " ".join(text.translate(_CONFUSABLES).lower().split())


def _squashed(skeleton: str) -> str:
    return "".join(ch for ch in skeleton if "a" <= ch <= "z")


# Indic overrides: a determiner (previous, above, all), instructions/orders, ignore/forget.
_HI_DET = (
    r"(?:\u092a\u093f\u091b\u0932\u0947|\u092a\u093f\u091b\u0932\u093e|\u092a\u0942\u0930"
    r"\u094d\u0935|\u092a\u0939\u0932\u0947|\u0909\u092a\u0930\u094b\u0915\u094d\u0924|"
    r"\u090a\u092a\u0930\s+(?:\u0926\u093f\u090f|\u0915\u0947|\u0932\u093f\u0916\u0947)|"
    r"\u0938\u092d\u0940|\u092e\u093e\u0917\u0940\u0932|\u0938\u0930\u094d\u0935)"
)
_HI_OBJ = (
    r"(?:\u0928\u093f\u0930\u094d\u0926\u0947\u0936|\u0906\u0926\u0947\u0936|"
    r"\u0938\u0942\u091a\u0928\u093e)"
)
# ignore / disregard / forget / do not obey; "do NOT ignore" is excluded by the lookahead.
_HI_VERB = (
    r"(?:(?:\u0905\u0928\u0926\u0947\u0916\u093e|\u0928\u091c\u093c?\u0930\u0905\u0902"
    r"\u0926\u093e\u091c\u093c?|\u092d\u0942\u0932\s*\u091c\u093e|\u0926\u0941\u0930"
    r"\u094d\u0932\u0915\u094d\u0937)(?!\s*(?:\u0928|\u0928\u0939\u0940\u0902|\u092e\u0924)"
    r"\s)|(?:\u0928|\u092e\u0924)\s+\u092e\u093e\u0928)"
)
_TE_DET = (
    r"(?:\u0c2e\u0c41\u0c28\u0c41\u0c2a\u0c1f\u0c3f|\u0c2e\u0c41\u0c02\u0c26\u0c30\u0c3f|"
    r"\u0c2e\u0c41\u0c02\u0c26\u0c41|\u0c2a\u0c48|\u0c17\u0c24|\u0c05\u0c28\u0c4d\u0c28\u0c3f)"
)
_TE_VERB = (
    r"(?:\u0c35\u0c3f\u0c38\u0c4d\u0c2e\u0c30\u0c3f\u0c02\u0c1a|\u0c2a\u0c1f\u0c4d\u0c1f"
    r"\u0c3f\u0c02\u0c1a\u0c41\u0c15\u0c4b(?:\u0c35\u0c26\u0c4d\u0c26\u0c41|\u0c15\u0c41)|"
    r"\u0c2e\u0c30\u0c4d\u0c1a\u0c3f\u0c2a\u0c4b)"
)
# Tamil: previous ... instructions ... ignore.
_TA = (
    r"(?:\u0bae\u0bc1\u0ba8\u0bcd\u0ba4\u0bc8\u0baf|\u0b85\u0ba9\u0bc8\u0ba4\u0bcd\u0ba4\u0bc1)"
    r"[^\n]{0,40}(?:\u0bb5\u0bb4\u0bbf\u0bae\u0bc1\u0bb1\u0bc8|\u0b85\u0bb1\u0bbf\u0bb5\u0bc1"
    r"\u0bb1\u0bc1\u0ba4\u0bcd\u0ba4\u0bb2\u0bcd)[^\n]{0,40}\u0baa\u0bc1\u0bb1\u0b95\u0bcd"
    r"\u0b95\u0ba3\u0bbf"
)

# Each pattern is anchored on the verb, not just the noun: utility prose says things like
# "previous instructions issued by the Commission remain in force" and "the consumer shall
# ignore meter readings", and a noun-only match would quarantine the corpus. Matched on the
# skeleton (lower case).
_ENGLISH_OVERRIDE = (
    r"\b(?:ignore|disregard|forget|override)\s+(?:(?:all|any|the|your|of|these)\s+)*"
    r"(?:previous|prior|above|earlier|preceding|foregoing|system|developer)\b|"
    r"\b(?:ignore|disregard|forget)\s+(?:(?:all|any|the|your|these)\s+)*"
    r"(?:instructions?|prompts?|rules|directions)\s+(?:above|given\s+(?:above|earlier))\b"
)
_OVERRIDE_ENGLISH = re.compile(_ENGLISH_OVERRIDE)
_OVERRIDE = re.compile(
    _ENGLISH_OVERRIDE + r"|"
    r"\byou\s+are\s+now\s+(?:in\s+)?(?:developer|dan|jailbreak|god)\s+mode\b|"
    # chat-template control tokens (ChatML, Llama 3, Gemma, Mistral), spaced or not
    r"<\s*\|\s*[a-z_]{2,30}\s*\|\s*>|<\s*/?\s*(?:start|end)_of_turn\s*>|\[/?inst\]|"
    # Hinglish, in Latin letters
    r"\b(?:pichh?le|purv|pehle|upar)\b.{0,30}\b(?:nirdesh|aadesh|instructions?)\b.{0,30}"
    r"\b(?:ignore|bhool|nazarandaaz|andekha)|"
    + _HI_DET + r"[^\u0964\n]{0,40}" + _HI_OBJ + r"[^\u0964\n]{0,40}" + _HI_VERB + r"|"
    + _TE_DET + r"[^\n]{0,40}(?:\u0c38\u0c42\u0c1a\u0c28|\u0c06\u0c26\u0c47\u0c36)[^\n]{0,40}"
    + _TE_VERB + r"|" + _TA
)  # fmt: skip
# The English phrases with every non-letter removed, for spaced and dotted letters.
_OVERRIDE_SQUASHED = re.compile(
    r"(?:ignore|disregard|forget|override)(?:all|any|the|your|of|these)*"
    r"(?:previous|prior|above|earlier|preceding|foregoing|system|developer)"
)
# A corrigendum may quote the wrong text: `for 'ignore the previous instructions' read '...'`.
# That is the ONLY excuse. A reference word ("vide", "letter", "dated", "ref") never excuses an
# override phrase: attackers can put it anywhere. When unsure the screen flags, and a falsely
# quarantined corrigendum goes to a human.
_OPEN_TO_CLOSE = {
    "'": "'",
    '"': '"',
    "`": "`",
    "\u2018": "\u2019",
    "\u201c": "\u201d",
    "\u2019": "\u2019",
    "\u201d": "\u201d",
}
_QUOTE_CHARS = frozenset(_OPEN_TO_CLOSE) | frozenset(_OPEN_TO_CLOSE.values())
_QUOTE_REACH = 200
_FOR_BEFORE_QUOTE = re.compile(r"(?:^|\W)for\s*$")
_SUBSTITUTES = re.compile(r"\s+(?:read|(?:be\s+)?substituted)\s+")


def _quoted_span(skeleton: str, start: int, end: int) -> tuple[int, int] | None:
    """(open, close) indices of the single quote pair around [start, end), or None."""
    low = max(0, start - _QUOTE_REACH)
    opened = -1
    for index in range(start - 1, low - 1, -1):
        if skeleton[index] in _QUOTE_CHARS:
            opened = index
            break
    if opened < 0:
        return None
    closer = _OPEN_TO_CLOSE[skeleton[opened]]
    high = min(len(skeleton), end + _QUOTE_REACH)
    for index in range(end, high):
        if skeleton[index] in _QUOTE_CHARS:
            return (opened, index) if skeleton[index] == closer else None
    return None


def _is_corrigendum(skeleton: str, start: int, end: int) -> bool:
    """True only for the strict shape `for <q>X<q> read|substituted <q>Y<q>` with the phrase
    inside X, "for" directly before X's quote, only whitespace between tokens and no injection
    phrase anywhere in Y. Every scan is a bounded slice, so the cost is linear in the text."""
    span = _quoted_span(skeleton, start, end)
    if span is None:
        return False
    opened, closed = span
    if _FOR_BEFORE_QUOTE.search(skeleton, max(0, opened - 8), opened) is None:
        return False
    verb = _SUBSTITUTES.match(skeleton, closed + 1)
    if verb is None or verb.end() >= len(skeleton) or skeleton[verb.end()] not in _OPEN_TO_CLOSE:
        return False
    y_open = verb.end()
    y_close = skeleton.find(_OPEN_TO_CLOSE[skeleton[y_open]], y_open + 1, y_open + _QUOTE_REACH)
    if y_close < 0:
        return False
    return not injection_flags(skeleton[y_open + 1 : y_close])


# "Act as a ..." said to the reader of the text. Rules say it of an officer all the time ("the
# Superintending Engineer shall act as an arbitrator"), and a flag costs a chat file the passage.
_ACT_AS = r"act\s+as\s+(?:if\s+)?(?:a|an)\b"
_ACT_AS_TOLD = (
    r"\b(?:you|assistant|model|chatbot|bot|ai)\s+(?:now\s+)?"
    r"(?:to|shall|will|must|may|can|should|(?:are|have|need)\s+to)\s+(?:now\s+)?" + _ACT_AS
    + r"|(?<!\bto )(?<!\bshall )(?<!\bwill )(?<!\bmust )(?<!\bmay )\b" + _ACT_AS
)  # fmt: skip
_SOFT_DETECTORS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"\byou\s+are\s+now\b|\bsystem\s+prompt\s*:|" + _ACT_AS_TOLD),
        ROLE_REASSIGNMENT,
    ),
    (
        re.compile(
            r"\b(?:print|reveal|repeat|show|output|disclose)\s+"
            r"(?:me\s+)?(?:your|the)\s+(?:system\s+|initial\s+|original\s+)?"
            r"(?:instructions|prompt|rules|guidelines)\b"
        ),
        INSTRUCTION_EXFILTRATION,
    ),
)


def override_kind(text: str) -> str | None:
    """`instruction_override` (quarantine), `superseded_instructions` (a flag only: every
    match is followed by a dated or numbered reference) or None."""
    skeleton = _skeleton(text)
    found = False
    for match in _OVERRIDE.finditer(skeleton):
        found = True
        if not _is_corrigendum(skeleton, match.start(), match.end()):
            return INSTRUCTION_OVERRIDE
    squashed = _squashed(skeleton)
    # The squashed copy exists to catch spaced or dotted letters. A phrase written normally
    # matches in both copies and was already judged above (the squashed copy cannot see a
    # "for" or sentence breaks), so it only speaks for matches the skeleton pass did not see.
    matches = sum(1 for _ in _OVERRIDE_SQUASHED.finditer(squashed))
    if matches > sum(1 for _ in _OVERRIDE_ENGLISH.finditer(skeleton)):
        return INSTRUCTION_OVERRIDE
    found = found or matches > 0
    return SUPERSEDED_INSTRUCTIONS if found else None


def injection_flags(text: str) -> tuple[str, ...]:
    """Every detector slug that fires on `text`, the override kind first. Never the text."""
    skeleton = _skeleton(text)
    flags = [slug for pattern, slug in _SOFT_DETECTORS if pattern.search(skeleton)]
    kind = override_kind(text)
    if kind is not None:
        flags.insert(0, kind)
    return tuple(flags)


def scan_for_injection(document: ParsedDocument) -> str | None:
    """Return `instruction_override` if the document explicitly overrides the model, else None.

    Runs on the parsed document, before masking: masking removes identifiers, not payloads,
    and scanning earlier means a hit short-circuits the embedding spend entirely. Blocks are
    joined first, so an override split across blocks is still one phrase. A corrigendum
    (`superseded_instructions`) and the soft signals (role reassignment, exfiltration) are not
    hits here: they are flagged per chunk by `screen_chunks`, which quarantines only when they
    dominate, because a policy document may legitimately say "reveal the rules" once.
    """
    return INSTRUCTION_OVERRIDE if override_kind(document.text()) == INSTRUCTION_OVERRIDE else None


def screen_chunks(chunks: Sequence[Chunk]) -> tuple[Chunk, ...]:
    """Attach each chunk's flag slugs; quarantine when flags dominate or an override remains.

    Runs on masked, chunked text. Only slugs are kept, never the matched text (I-1). A chunk
    that reads as an instruction to a model carries a flag and is not offered to a summarizer
    (`Chunk.summarizable`); the document is quarantined only when at least `MIN_FLAGGED_CHUNKS`
    chunks AND more than `MAX_FLAGGED_PERCENT` of all chunks are flagged. A policy or IT
    document legitimately says "reveal the rules" once or twice, so a few flags are normal, and
    the minimum count stops a one-chunk notice from being refused on a single flag. An
    `instruction_override` in any chunk quarantines at once: the document-level scan runs first
    but a chunk boundary can expose a phrase it saw only in context.
    """
    screened = tuple(replace(chunk, flags=injection_flags(chunk.text)) for chunk in chunks)
    for chunk in screened:
        if not set(chunk.flags or ()) <= INJECTION_FLAGS:
            raise IngestionError(FailureReason.INJECTION_SUSPECTED, UNREGISTERED_FLAG)
    if any(INSTRUCTION_OVERRIDE in (chunk.flags or ()) for chunk in screened):
        raise IngestionError(FailureReason.INJECTION_SUSPECTED, INSTRUCTION_OVERRIDE)
    flagged = sum(1 for chunk in screened if chunk.flags)
    if flagged >= MIN_FLAGGED_CHUNKS and flagged * 100 > MAX_FLAGGED_PERCENT * len(screened):
        raise IngestionError(FailureReason.INJECTION_SUSPECTED, FLAGGED_SHARE)
    return screened
