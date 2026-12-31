"""The OCR quality gate: is what a reader returned for a page good enough to index?

A wrong answer from OCR is worse than no answer: a misread tariff is cited with a page number
and looks authoritative. So each OCR'd page is judged before its text joins the document, and
a page that fails is read again by the next route (`ladder.py`) or the document is refused.

The checks, cheapest first, each one a failure mode seen in real output:

- **empty**: nothing was read. Not an error by itself (a blank page reads as blank), so the
  verdict says so and the ladder decides.
- **garbled**: replacement characters and controls, as from a broken decoder.
- **low confidence**: the reader's own per-line scores, weighted by length. Line OCR reports
  them; the vision model does not, so for it this check is silent.
- **script mismatch**: a page expected in Hindi and English that comes back in another script
  is a model reading noise as text.
- **repetition**: a vision model that loses its place repeats a line, or a cycle of short
  ones, until its token budget runs out. Real documents do not repeat a long line eight times
  in a row, nor "I II III IV V" four hundred times (a clock face on a cover page).
- **run together**: line OCR of small or serif print loses the spaces and with them the words
  ("inanethicalandpropermanner"). The reader is sure of each letter, so its confidence says
  nothing; the text can be neither searched nor quoted.
- **table shape**: a table whose grid could not be rebuilt would be indexed with its values
  detached from their columns.

Counts, shares and reason slugs only: nothing here returns or logs text (I-1).
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Final

from utinix.lens.internal.docir import RUNNING_KINDS, DocBlock, DocKind
from utinix.lens.internal.model import PageRoute
from utinix.lens.ports import OcrPage

MIN_CONFIDENCE: Final = 0.80
SURE_LINE: Final = 0.90
MAX_UNSURE_SHARE: Final = 0.10
MAX_UNSURE_TOKENS: Final = 0.01
"""Above this share of tokens given less than an even chance, the vision model was guessing. On
192 marked pages it caught 51 of the 57 with more than 10 % of characters wrong, and none of the
46 printed ones, whose worst was 0.004 (docs/lens/read-quality.md)."""
MAX_GARBLED_SHARE: Final = 0.05
MAX_FOREIGN_SHARE: Final = 0.30
MIN_LETTERS_FOR_SCRIPT: Final = 40
MAX_LINE_RUN: Final = 8
MIN_RUN_LINE_CHARS: Final = 12
MAX_TOKEN_SHARE: Final = 0.5
MIN_TOKENS_FOR_SHARE: Final = 60
MAX_CYCLE_TOKENS: Final = 20
MIN_CYCLE_TIMES: Final = 8
MIN_CYCLE_RUN: Final = 40
"""A cycle of up to 20 words, back to back at least 8 times and over at least 40 words. On 276
real pages no good one repeated a cycle even twice; the stuck one did so 409 times."""
RUN_TAIL: Final = 240
RUN_PERIOD: Final = 40
RUN_COUNT: Final = 50
"""A line that ends in 240 characters going round one cycle of up to 40, or in 50 numbers each
one more than the last: a vision model that ran on until it was cut off, on a clean printed page
as "2.2.2.2" and on a photo as "1 2 3" up to 1,040. The OCR service retries such a region, so
only one that ran on every time gets here."""
MAX_COUNTED_DIGITS: Final = 9  # a longer number is not a count, and `int` refuses a huge one
MAX_TOKENS_SEARCHED: Final = 20_000  # a dense page has about 1,500 words
MAX_JOINED_SHARE: Final = 0.10
MIN_JOINED_WORD: Final = 25
MIN_LETTERS_FOR_JOINED: Final = 100
"""The share of a page's Latin letters that sit in words of 25 letters or more. On the same
pages the vision model never passed 0.05; the garbled line readings were 0.11 to 0.31."""

EMPTY: Final = "empty"
GARBLED: Final = "garbled"
LOW_CONFIDENCE: Final = "low_confidence"
SCRIPT_MISMATCH: Final = "script_mismatch"
REPETITION: Final = "repetition"
RUN_TOGETHER: Final = "run_together"
TABLE_SHAPE: Final = "table_shape"

_TOKEN: Final = re.compile(r"\w+")

# Unicode blocks of the scripts the 22 Eighth-Schedule languages and English are written in
# (ADR 0034). Latin is always expected: units, section numbers, English headings and romanised
# Indic appear on every page. Ol Chiki (Santali) and Meetei Mayek (Manipuri) are listed so a
# page in them is recognised even though no OCR engine reads them yet (see `ROUTE_SCRIPTS`).
_SCRIPT_RANGES: Final[tuple[tuple[int, int, str], ...]] = (
    (0x0041, 0x024F, "latin"),
    (0x0600, 0x06FF, "arabic"),
    (0x0900, 0x097F, "devanagari"),
    (0x0980, 0x09FF, "bengali"),
    (0x0A00, 0x0A7F, "gurmukhi"),
    (0x0A80, 0x0AFF, "gujarati"),
    (0x0B00, 0x0B7F, "oriya"),
    (0x0B80, 0x0BFF, "tamil"),
    (0x0C00, 0x0C7F, "telugu"),
    (0x0C80, 0x0CFF, "kannada"),
    (0x0D00, 0x0D7F, "malayalam"),
    (0x1C50, 0x1C7F, "ol_chiki"),
    (0xAAE0, 0xAAFF, "meetei_mayek"),  # Meetei Mayek Extensions
    (0xABC0, 0xABFF, "meetei_mayek"),
    (0xFB50, 0xFDFF, "arabic"),  # Presentation Forms, as some readers write Urdu
    (0xFE70, 0xFEFE, "arabic"),
)
# The 23 ADR-0034 codes, each mapped to the script its native text is written in. The fallback
# languages (Bodo/Dogri/Maithili→Hindi, Konkani→Marathi, Kashmiri/Sindhi→Urdu and so on) are an
# answer-side concern; here each code keeps its own script so a page's script check is right.
_LANGUAGE_SCRIPT: Final[dict[str, str]] = {
    "en": "latin",
    "hi": "devanagari",
    "mr": "devanagari",
    "ne": "devanagari",
    "sa": "devanagari",
    "kok": "devanagari",
    "brx": "devanagari",  # Bodo
    "doi": "devanagari",  # Dogri
    "mai": "devanagari",  # Maithili
    "bn": "bengali",
    "as": "bengali",
    "pa": "gurmukhi",
    "gu": "gujarati",
    "or": "oriya",
    "ta": "tamil",
    "te": "telugu",
    "kn": "kannada",
    "ml": "malayalam",
    "ur": "arabic",
    "ks": "arabic",  # Kashmiri, Perso-Arabic
    "sd": "arabic",  # Sindhi, Perso-Arabic
    "mni": "meetei_mayek",  # Manipuri (Meitei)
    "sat": "ol_chiki",  # Santali
}

# A second script the language is also written in, so a page in it is not foreign. Shield's
# registry lists the same pairs.
_SECOND_SCRIPT: Final[dict[str, str]] = {
    "ks": "devanagari",
    "sd": "devanagari",
    "mni": "bengali",
}


KNOWN_LANGUAGES: Final = frozenset(_LANGUAGE_SCRIPT)
"""The language codes the script check understands: the 22 Eighth-Schedule languages and
English (ADR 0034)."""

# Which scripts each OCR route returns text for, so that a page it reads as empty can be taken for
# blank. It does not say how well: the vision model returns Gujarati, Kannada, Gurmukhi, Tamil,
# Telugu and Oriya with a quarter to three quarters of the characters wrong
# (docs/lens/ocr-accuracy-handwriting-languages.md and the README's coverage table). Line OCR is
# reliable only for Latin and digits. No route's language list has Ol Chiki (Santali) or Meetei
# Mayek (Manipuri).
ROUTE_SCRIPTS: Final[dict[PageRoute, frozenset[str]]] = {
    PageRoute.OCR_LITE: frozenset({"latin"}),
    PageRoute.OCR_VLM: frozenset(
        {
            "latin",
            "arabic",
            "devanagari",
            "bengali",
            "gurmukhi",
            "gujarati",
            "oriya",
            "tamil",
            "telugu",
            "kannada",
            "malayalam",
        }
    ),
}

READABLE_SCRIPTS: Final[frozenset[str]] = frozenset(
    script for scripts in ROUTE_SCRIPTS.values() for script in scripts
)
"""Every script at least one OCR route reads. Ol Chiki and Meetei Mayek are not in it."""


def readable_scripts(routes: Iterable[PageRoute]) -> frozenset[str]:
    """The scripts the deployed `routes` read between them."""
    wanted = set(routes)
    return frozenset(
        script for route, scripts in ROUTE_SCRIPTS.items() if route in wanted for script in scripts
    )


def unreadable_hint_scripts(
    language_hints: Sequence[str], routes: Iterable[PageRoute]
) -> frozenset[str]:
    """The scripts a deployment expects (from its language hints) that no deployed route reads.

    Non-empty means the deployment is configured for a language no OCR engine can read (Santali,
    Manipuri): a page that comes back with nothing may hold that script, so it must be refused,
    not published as an empty page (ADR 0034). Hints with no known script, and Latin, are
    ignored: Latin is read by every route.
    """
    readable = readable_scripts(routes)
    return frozenset(
        script
        for hint in language_hints
        if (script := _LANGUAGE_SCRIPT.get(hint)) is not None and script not in readable
    )


@dataclass(frozen=True, slots=True)
class OcrVerdict:
    """The gate's finding for one page. `reason` is empty when the page passed."""

    ok: bool
    score: float
    reason: str = ""
    tokens: int = 0

    @property
    def empty(self) -> bool:
        return self.reason == EMPTY


def script_of(char: str) -> str | None:
    """The script a letter belongs to, or None for anything that is not a letter of a script
    this module knows (digits, punctuation, symbols)."""
    code = ord(char)
    if code < 0x41:
        return None
    for low, high, name in _SCRIPT_RANGES:
        if low <= code <= high:
            return name if char.isalpha() or unicodedata.category(char).startswith("M") else None
    return "other" if char.isalpha() else None


def _foreign_share(text: str, language_hints: Sequence[str]) -> float:
    expected = {"latin"} | {
        _LANGUAGE_SCRIPT[hint] for hint in language_hints if hint in _LANGUAGE_SCRIPT
    }
    expected |= {_SECOND_SCRIPT[hint] for hint in language_hints if hint in _SECOND_SCRIPT}
    if len(expected) == 1 and not language_hints:
        return 0.0  # nothing was said about the language: no expectation to break
    scripts = Counter(script for ch in text if (script := script_of(ch)) is not None)
    letters = sum(scripts.values())
    if letters < MIN_LETTERS_FOR_SCRIPT:
        return 0.0
    return sum(count for script, count in scripts.items() if script not in expected) / letters


def _garbled_share(text: str) -> float:
    if not text:
        return 0.0
    bad = sum(
        ch == "\ufffd" or (ch not in "\t\n\r" and unicodedata.category(ch) in ("Cc", "Co", "Cs"))
        for ch in text
    )
    return bad / len(text)


def _longest_line_run(lines: Sequence[str]) -> int:
    longest = run = 0
    previous = ""
    for line in lines:
        key = " ".join(line.split()).casefold()
        if len(key) < MIN_RUN_LINE_CHARS:
            previous, run = "", 0
            continue
        run = run + 1 if key == previous else 1
        previous = key
        longest = max(longest, run)
    return longest


def _top_token_share(tokens: Sequence[str]) -> float:
    words = [t.casefold() for t in tokens if len(t) > 1 and not t.isdigit()]
    if len(words) < MIN_TOKENS_FOR_SHARE:
        return 0.0
    return Counter(words).most_common(1)[0][1] / len(words)


def _is_cyclic(tokens: Sequence[str]) -> bool:
    """Whether the words go round one short cycle over and over (see `MIN_CYCLE_TIMES`).

    A cycle with no letter in it is not counted: a column of zeros is a column of zeros.
    """
    words = [token.casefold() for token in tokens[:MAX_TOKENS_SEARCHED]]
    lettered = [any(ch.isalpha() for ch in word) for word in words]
    for period in range(1, MAX_CYCLE_TOKENS + 1):
        needed = max(MIN_CYCLE_RUN, period * MIN_CYCLE_TIMES)
        run = 0
        for at in range(period, len(words)):
            run = run + 1 if words[at] == words[at - period] else 0
            if run + period >= needed and any(lettered[at - period + 1 : at + 1]):
                return True
    return False


def _ran_on(line: str) -> bool:
    """Whether one line ends in a run (see `RUN_TAIL`). Dot leaders are not one, and nor is a
    column of zeros, which has a line for each."""
    tail = line.rstrip()[-RUN_TAIL:]
    if len(tail) < RUN_TAIL:
        return False
    for period in range(1, RUN_PERIOD + 1):
        if tail[period:] == tail[:-period]:
            return any(ch.isalnum() for ch in tail[:period])
    last = line.split()[-RUN_COUNT - 1 : -1]  # without the last, which may be cut short
    if len(last) < RUN_COUNT or not all(
        word.isascii() and word.isdigit() and len(word) <= MAX_COUNTED_DIGITS for word in last
    ):
        return False
    return all(int(after) == int(before) + 1 for before, after in pairwise(last))


def _joined_share(tokens: Sequence[str]) -> float:
    """The share of the Latin letters that sit in words too long to be one word. Only Latin:
    other scripts' words split at their combining marks here, and some use no spaces."""
    words = [len(token) for token in tokens if token.isalpha() and token.isascii()]
    letters = sum(words)
    if letters < MIN_LETTERS_FOR_JOINED:
        return 0.0
    return sum(size for size in words if size >= MIN_JOINED_WORD) / letters


def _confidence(blocks: Sequence[DocBlock]) -> float | None:
    scored = [(len(b.text), b.confidence) for b in blocks if b.confidence is not None]
    total = sum(weight for weight, _ in scored)
    return sum(weight * score for weight, score in scored) / total if total else None


def has_unsure_lines(scores: Iterable[float | None]) -> bool:
    """Whether line OCR was guessing at part of a page: more than a tenth of its lines score
    under 0.90. Its mean over the page hides that, since the print around a handwritten note is
    read well. On 46 printed English pages at most a twentieth of the lines were unsure; on
    every page with handwriting, Hindi or formulas at least an eighth were."""
    known = [score for score in scores if score is not None]
    return sum(score < SURE_LINE for score in known) > MAX_UNSURE_SHARE * len(known)


def is_unsure(page: OcrPage) -> bool:
    """Whether the reader was guessing at part of the page, by whichever measure it gives."""
    if page.unsure is not None and page.unsure > MAX_UNSURE_TOKENS:
        return True
    return has_unsure_lines(region.confidence for region in page.regions)


def judge_page(blocks: Sequence[DocBlock], *, language_hints: Sequence[str] = ()) -> OcrVerdict:
    """Judge one OCR'd page. Running headers and footers are not judged: they are dropped."""
    body = [b for b in blocks if b.kind not in RUNNING_KINDS and b.text.strip()]
    prose = [b for b in body if b.kind is not DocKind.TABLE]
    text = "\n".join(b.text for b in body)
    tokens = len(_TOKEN.findall(text))
    if tokens == 0:
        return OcrVerdict(ok=True, score=0.0, reason=EMPTY)

    garbled = _garbled_share(text)
    confidence = _confidence(body)
    foreign = _foreign_share(text, language_hints)
    score = round(
        (1.0 - garbled) * (1.0 - foreign) * (1.0 if confidence is None else confidence), 4
    )

    prose_lines = [line for b in prose for line in b.text.split("\n")]
    prose_tokens = _TOKEN.findall("\n".join(b.text for b in prose))
    # The first failing check names the refusal; the order is cheapest and most certain first.
    checks = (
        (garbled > MAX_GARBLED_SHARE, GARBLED),
        (confidence is not None and confidence < MIN_CONFIDENCE, LOW_CONFIDENCE),
        (foreign > MAX_FOREIGN_SHARE, SCRIPT_MISMATCH),
        (
            _longest_line_run(prose_lines) >= MAX_LINE_RUN
            or _top_token_share(prose_tokens) > MAX_TOKEN_SHARE
            or _is_cyclic(prose_tokens)
            or any(map(_ran_on, prose_lines)),
            REPETITION,
        ),
        (_joined_share(prose_tokens) > MAX_JOINED_SHARE, RUN_TOGETHER),
        (any(b.kind is DocKind.TABLE and b.table is None for b in body), TABLE_SHAPE),
    )
    reason = next((name for failed, name in checks if failed), "")
    return OcrVerdict(ok=not reason, score=score, reason=reason, tokens=tokens)
