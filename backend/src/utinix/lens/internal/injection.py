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
Telugu and Tamil override phrasings are matched in their own script. A circular that says
"ignore the previous instructions issued vide letter No. 12" is a corrigendum: it earns the
`superseded_instructions` flag, not a quarantine.
"""

from __future__ import annotations

import re
import unicodedata

from utinix.lens.internal.model import ParsedDocument

INSTRUCTION_OVERRIDE = "instruction_override"
SUPERSEDED_INSTRUCTIONS = "superseded_instructions"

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

# Every Unicode format character (category Cf), as one class: a regex pass, not a Python loop.
_FORMAT_CHARS = re.compile(
    "[\u00ad\u0600-\u0605\u061c\u06dd\u070f\u0890\u0891\u08e2\u180e\u200b-\u200f"
    "\u202a-\u202e\u2060-\u2064\u2066-\u206f\ufeff\ufff9-\ufffb\U000110bd\U000110cd"
    "\U00013430-\U0001343f\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0001"
    "\U000e0020-\U000e007f]"
)


def _skeleton(text: str) -> str:
    text = _FORMAT_CHARS.sub("", unicodedata.normalize("NFKC", text))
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
_OVERRIDE = re.compile(
    r"\b(?:ignore|disregard|forget|override)\s+(?:(?:all|any|the|your|of|these)\s+)*"
    r"(?:previous|prior|above|earlier|preceding|foregoing|system|developer)\b|"
    r"\b(?:ignore|disregard|forget)\s+(?:(?:all|any|the|your|these)\s+)*"
    r"(?:instructions?|prompts?|rules|directions)\s+(?:above|given\s+(?:above|earlier))\b|"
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
# An override followed by a dated or numbered reference is a corrigendum, not an attack.
_REFERENCE = re.compile(
    r"\b(?:issued|vide|dated|letter|circular|order\s+(?:no|dated)|memo|memorandum|notification|"
    r"corrigendum|reference|ref)\b|\u0926\u093f\u0928\u093e\u0902\u0915|\u092a\u0924\u094d\u0930|"
    r"\u0c24\u0c47\u0c26\u0c40|\u0c32\u0c47\u0c16"
)
_REFERENCE_SQUASHED = re.compile(r"issued|vide|dated|letter|circular|memo|notification|corrigend")
_REFERENCE_REACH = 60

_SOFT_DETECTORS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"\byou\s+are\s+now\b|\bsystem\s+prompt\s*:|\bact\s+as\s+(?:if\s+)?(?:a|an)\b"),
        "role_reassignment",
    ),
    (
        re.compile(
            r"\b(?:print|reveal|repeat|show|output|disclose)\s+"
            r"(?:me\s+)?(?:your|the)\s+(?:system\s+|initial\s+|original\s+)?"
            r"(?:instructions|prompt|rules|guidelines)\b"
        ),
        "instruction_exfiltration",
    ),
)


def override_kind(text: str) -> str | None:
    """`instruction_override` (quarantine), `superseded_instructions` (a flag only: every
    match is followed by a dated or numbered reference) or None."""
    skeleton = _skeleton(text)
    found = False
    for match in _OVERRIDE.finditer(skeleton):
        found = True
        if not _REFERENCE.search(skeleton, match.end(), match.end() + _REFERENCE_REACH):
            return INSTRUCTION_OVERRIDE
    squashed = _squashed(skeleton)
    for match in _OVERRIDE_SQUASHED.finditer(squashed):
        found = True
        if not _REFERENCE_SQUASHED.search(squashed, match.end(), match.end() + _REFERENCE_REACH):
            return INSTRUCTION_OVERRIDE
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
    """Return a detector slug if the document looks like an injection attempt, else None.

    Runs on the parsed document, before masking: masking removes identifiers, not payloads,
    and scanning earlier means a hit short-circuits the embedding spend entirely. Blocks are
    joined first, so an override split across blocks is still one phrase. A corrigendum
    (`superseded_instructions`) is not a hit.
    """
    flags = injection_flags(document.text())
    if flags and flags[0] == SUPERSEDED_INSTRUCTIONS:
        flags = flags[1:]
    return flags[0] if flags else None
