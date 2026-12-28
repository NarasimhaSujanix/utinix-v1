"""Is this upload's filename safe to accept, and what extension does it really end in?

A filename is attacker-controlled text. It is never used as a path here or anywhere downstream:
the object is stored under an id the application generates (`generated_name`), and the name the
user sees is the checked `display_name`. What this module decides is whether to accept the
upload at all, following the OWASP File Upload Cheat Sheet ("Extension Validation" and
"Filename Safety"):

- the name is validated **after decoding**: every percent-decoded form of it must pass, so
  ``report.pdf%00.exe`` and ``..%2f..%2fetc`` are judged by what they decode to;
- it is folded with NFKC, so a full-width solidus, colon or full stop is seen as the ASCII
  character a filesystem would treat it as;
- folding and decoding are repeated in **every order** until neither changes the name. Each
  can undo what the other was checked against: a full-width percent sign becomes an escape
  only once folded (U+FF05 before ``2E``), and ``%2f`` followed by a combining dot stops being one
  when the fold composes the ``f``. Whichever a later reader applies first, it was checked;
- a ``%`` that is not followed by a well-formed UTF-8 escape is an ordinary character
  (``15%above target.pdf``, ``100% final.pdf``). The exception is an escape sequence only a
  lenient decoder accepts, such as the overlong ``%c0%af`` for a solidus: that is refused;
- decomposition (NFD, which HFS+ stores) is followed like the fold, since it can complete an
  escape: ``%2`` and an f with a dot above is ``%2f`` and a combining dot to it;
- control characters, NUL, path separators, the colon (an NTFS alternate data stream:
  ``shell.asp:.jpg``), the characters Windows reserves, bidirectional overrides (which make
  ``gpj.exe`` display as ``exe.jpg``) and unassigned or private-use code points are refused,
  in every reading of the name, folded or not: the fold can compose a character away (``<``
  and a combining solidus become U+226E);
- a character that only looks like a separator (the division slash, the fraction slash) is
  refused where the sender wrote it, as itself or as an escape, and not where the fold wrote
  it (one half, metres per second). A zero-width joiner is kept only where Indic or Persian
  spelling puts one, after a letter or a mark of such a script;
- so are a leading period (hidden file), a leading hyphen (reads as an option in a shell), a
  leading or trailing space, a trailing period (Windows strips it, so two names collide),
  sequential periods, and the Windows device names (``CON``, ``NUL``, ``COM1``...);
- the extension is the text after the last period, compared case-folded (``.pHp`` is ``.php``).
  Text with a space in it is not an extension: ``Order No. 15 of 2024`` has none;
- a double extension whose inner part is executable or server-interpreted (``invoice.php.pdf``,
  ``setup.exe.txt``, ``shell.asp;.jpg``) is refused whatever the last part says.

Whether the extension is one the deployment allows is the intake gate's decision, because the
allowlist belongs to a profile. Every refusal is a typed `IngestionError` whose detail is a
fixed slug: the name itself never appears in a failure, a log line or a metric (I-1).
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from typing import Final

from utinix.lens.internal.failures import FailureReason, IngestionError

MAX_NAME_CHARS: Final = 200
# ext4, NTFS and APFS all stop at 255 units for one name; UTF-8 bytes is the strictest reading.
MAX_NAME_BYTES: Final = 255
_MAX_EXTENSION_CHARS: Final = 10
# `%2541` is `%41` is `A`. Three rounds is more than any honest client applies; a name that is
# still changing after that was built to get past a decoder.
_MAX_DECODE_ROUNDS: Final = 3
# The name as received must fit `MAX_NAME_CHARS` once folded, and folding shortens decomposed
# text (a macOS client sends Hangul as three jamo a syllable, a Greek letter can carry three
# accents) to a quarter of its length at the very most. Twice that margin, so that a megabyte
# of name is refused before it is folded and decoded rather than after.
_MAX_RAW_CHARS: Final = 8 * MAX_NAME_CHARS

_ESCAPE_RUN: Final = re.compile(r"(?:%[0-9A-Fa-f]{2})+")

_PATH_SEPARATORS: Final = frozenset("/\\")
# The fraction slash, the division slash, the set minus and the mathematical solidus operators.
# NFKC leaves them alone, but they display as a separator, and conversion to a legacy Windows
# code page ("best fit") can write them as `/` and `\`. They are refused where the sender wrote
# them: in the name as given, or as an escape. They are not refused where the fold wrote them,
# which it does for every vulgar fraction (one half is `1`, U+2044, `2`) and for the CJK unit
# squares (U+33A7, metres per second, is `m`, U+2215, `s`), both of which an honest name holds.
_LOOKALIKE_SEPARATORS: Final = frozenset("\u2044\u2215\u2216\u29f5\u29f8\u29f9")
# What Windows reserves, and the two letters that are `<` or `>` with a combining solidus
# (U+226E, U+226F): the fold composes them, and a filesystem that decomposes names (HFS+)
# writes the reserved character back.
_RESERVED: Final = frozenset('<>"|?*\u226e\u226f')
# Zero-width non-joiner and joiner are format characters, but Devanagari, Bengali and Persian
# spelling needs them, so a Hindi filename keeps them where that spelling puts them (see
# `_takes_joiner`). Every other format character is refused.
_JOINERS: Final = frozenset("\u200c\u200d")
_JOINING_SCRIPTS: Final = (
    range(0x0600, 0x0900),  # Arabic (Persian, Urdu), Syriac
    range(0x0900, 0x0E00),  # Devanagari to Sinhala
    range(0x1000, 0x10A0),  # Myanmar
    range(0x1780, 0x18B0),  # Khmer, Mongolian
    range(0x1CD0, 0x1D00),  # Vedic extensions
    range(0xA8E0, 0xA900),  # Devanagari extended
)
_REFUSED_CATEGORIES: Final = frozenset({"Cs", "Co", "Cn"})
_EXTENSION: Final = re.compile(r"[a-z0-9]{1,10}")
_WINDOWS_DEVICES: Final = frozenset(
    {"con", "prn", "aux", "nul", "conin$", "conout$"}
    | {f"com{n}" for n in range(10)}
    | {f"lpt{n}" for n in range(10)}
)

# Extensions a web server, a shell or a desktop will run or interpret. As the LAST extension
# they are refused by the allowlist like any other; this list exists for the inner part of a
# double extension, where a server configured with `AddHandler` (or a user who sees only the
# start of a long name) acts on it. Lower case, no period, in alphabetical order. Formats that
# are only displayed (`svg`, `html`) are not here, and neither are the types that are also an
# everyday word or abbreviation (`bin`, `run`, `pkg`, `config`): `tender.pkg.3.pdf` is a name.
EXECUTABLE_EXTENSIONS: Final = frozenset(
    {
        *("accde", "ade", "apk", "app", "appimage", "appinstaller", "application", "appref-ms"),
        *("appx", "appxbundle", "asa", "asax", "ascx", "ashx", "asmx", "asp", "aspx", "awk"),
        *(
            "bash",
            "bat",
            "cer",
            "cdx",
            "cfc",
            "cfm",
            "cfml",
            "cgi",
            "chm",
            "cjs",
            "class",
            "cmd",
            "com",
        ),
        *("cpl", "csh", "cshtm", "cshtml", "deb", "diagcab", "dll", "dmg", "docm", "dotm", "drv"),
        *("dylib", "elf", "erb", "exe", "gadget", "groovy", "gsp", "hlp", "hta", "htaccess"),
        *("htr", "idc"),
        *("htpasswd", "inf", "ipa", "iso", "jar", "jhtml", "jnlp", "js", "jse", "jsp", "jspa"),
        *("jspf", "jspx", "jsv", "jsw", "ksh", "lnk", "lua", "mde", "mjs", "msc", "msi", "msix"),
        *("msixbundle", "msp", "msu", "ocx", "pgif", "phar", "php", "php2", "php3", "php4", "php5"),
        *("php6", "php7", "php8", "phps", "phpt", "pht", "phtm", "phtml", "pif", "pl", "potm"),
        *("ppam", "ppsm", "pptm", "ps1", "ps1xml", "psc1", "psd1", "psm1", "py", "pyc", "pyd"),
        *("pyo", "pyw", "pyz", "pyzw", "rb", "rbw", "reg", "rhtml", "rpm", "scf", "scr", "sct"),
        *("settingcontent-ms", "sh", "shb", "shs", "shtm", "shtml", "sldm", "stm", "svc", "swf"),
        *("sys", "tcl", "tcsh", "url", "vb", "vbe", "vbhtml", "vbs", "war", "wll", "ws", "wsc"),
        *("wsf", "wsh", "xap", "xbap", "xla", "xlam", "xll", "xlsm", "xltm", "zsh"),
    }
)


@dataclass(frozen=True, slots=True)
class CheckedName:
    """A filename that passed every check.

    `extension` is lower case with its period (``.pdf``), or empty when the name has none.
    `display_name` may be shown to the user who uploaded the file; it is still user text, so it
    is masked like any other before it is stored and never logged (I-1, I-6). It is for showing
    only and must not be given to `check_filename` again: the fold writes a fraction slash into
    it for a one-half sign, and a fraction slash in a name as given is refused.
    """

    extension: str
    display_name: str = field(repr=False)


def _refuse(detail: str) -> IngestionError:
    return IngestionError(FailureReason.TYPE_NOT_ALLOWED, detail)


def _sequence_length(lead: int) -> int:
    """How many bytes a decoder reads starting at `lead`; 0 when no sequence starts with it.

    The table is the lenient one (RFC 2279): it still has the two-byte leads C0 and C1 and the
    five- and six-byte forms, because the question asked of it is what an old decoder would
    take as one character, not what Unicode allows today.
    """
    if lead < 0x80:
        return 1
    if lead < 0xC0:
        return 0  # a continuation byte
    for limit, length in ((0xE0, 2), (0xF0, 3), (0xF8, 4), (0xFC, 5), (0xFE, 6)):
        if lead < limit:
            return length
    return 0  # FE and FF


def _is_utf8(sequence: bytes) -> bool:
    try:
        sequence.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return False
    return True


def _decode_run(match: re.Match[str]) -> str:
    """Decode one run of `%XX` escapes, keeping the ones that are not an encoding as written.

    Three cases for the bytes at each position:

    - a well-formed UTF-8 sequence is the character it encodes;
    - a lead byte with all the bytes it announces, which are not UTF-8: overlong, a surrogate,
      or bytes a decoder that does not check them would mask into some other character. No
      client produces these, so the name is refused instead of guessed at. So are C0 and C1
      wherever they stand: they are in no UTF-8 text, and to a decoder that masks, one of
      them and any next character (`%c0o`) is an ASCII character, `/` for that one;
    - anything else (a lone continuation byte, a lead byte whose sequence the run cuts short,
      FE, FF) is not an encoding, so the name is not percent-encoded there: the `%` and its
      two characters stay as the user typed them.
    """
    escapes = match[0]
    run = bytes.fromhex(escapes.replace("%", ""))
    out: list[str] = []
    at = 0
    while at < len(run):
        length = _sequence_length(run[at])
        sequence = run[at : at + length]
        whole = length > 0 and len(sequence) == length
        if whole and _is_utf8(sequence):
            out.append(sequence.decode("utf-8"))
            at += length
            continue
        # Raised here, outside any handler: a caught decoding error holds the bytes of the
        # name and would travel with the refusal as its `__context__` (I-1).
        if whole or run[at] in (0xC0, 0xC1):
            raise _refuse("filename_bad_encoding")
        out.append(escapes[3 * at : 3 * at + 3])
        at += 1
    return "".join(out)


def _percent_decode(text: str) -> str:
    """One round of percent-decoding; returns `text` itself when there is nothing to decode."""
    return _ESCAPE_RUN.sub(_decode_run, text)


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def _decompose(text: str) -> str:
    return unicodedata.normalize("NFD", text)


def _lookalikes(text: str) -> int:
    """How many separator lookalikes `text` holds."""
    return sum(char in _LOOKALIKE_SEPARATORS for char in text)


def _readings(name: str) -> tuple[str, list[str], list[str]]:
    """The fully folded and decoded name, the other folded forms on the way to it, and the rest.

    Both orders are followed from every text, decode-then-fold and fold-then-decode, because a
    later reader may apply either and each can surface what the other hides (see the module
    docstring). A text has at most three successors and there are at most `_MAX_DECODE_ROUNDS`
    rounds, so the work is bounded whatever the name contains.

    The rest are the readings that are not folded: the name as given, what a decoding gives
    before it is folded again, and both of those decomposed.
    """
    start = _fold(name)
    # Dicts for their order: the slug reported must not vary from one run to the next.
    seen = dict.fromkeys((start, name, _decompose(name)))
    folded = {start: None}
    level = list(seen)
    for round_number in range(_MAX_DECODE_ROUNDS + 1):
        following: list[str] = []
        for text in level:
            decoded = _percent_decode(text)
            if decoded == text:
                continue
            # Decoding leaves every character outside an escape alone, so one lookalike more
            # is one an escape was hiding, not one the fold wrote.
            if _lookalikes(decoded) > _lookalikes(text):
                raise _refuse("filename_path_separator")
            refolded = _fold(decoded)
            folded[refolded] = None
            for successor in (refolded, decoded, _decompose(decoded)):
                if successor not in seen:
                    seen[successor] = None
                    following.append(successor)
        if not following:
            break
        if round_number == _MAX_DECODE_ROUNDS:
            raise _refuse("filename_encoded_too_deep")
        level = following
    # The fold-then-decode chain ends within the rounds just walked; a further step on a
    # settled text changes nothing.
    settled = start
    for _ in range(_MAX_DECODE_ROUNDS):
        settled = _fold(_percent_decode(settled))
    earlier = [form for form in folded if form != settled]
    return settled, earlier, [text for text in seen if text not in folded]


def _takes_joiner(previous: str) -> bool:
    """Whether a zero-width joiner or non-joiner may come directly after `previous`.

    Only after a letter or a mark of a script whose spelling uses them (`_JOINING_SCRIPTS`).
    Anywhere else it is invisible and changes nothing but what the name compares equal to:
    `NUL` with a joiner inside is not the device name to this check, and looks like it.
    """
    return (
        previous != ""
        and any(ord(previous) in block for block in _JOINING_SCRIPTS)
        and unicodedata.category(previous)[0] in "LM"
    )


def _check_characters(name: str) -> None:
    """Refuse a character no reading of the name may hold, folded or not."""
    previous = ""
    for char in name:
        category = unicodedata.category(char)
        # A space the fold writes as U+0020 (no-break, ideographic) is judged as one there.
        if category == "Cc" or (char.isspace() and _fold(char) != " "):
            raise _refuse("filename_control_character")
        if category == "Cf" and not (char in _JOINERS and _takes_joiner(previous)):
            raise _refuse("filename_format_character")
        if category in _REFUSED_CATEGORIES:
            raise _refuse("filename_invalid_character")
        if char in _PATH_SEPARATORS:
            raise _refuse("filename_path_separator")
        if char == ":":
            raise _refuse("filename_colon")
        if char in _RESERVED:
            raise _refuse("filename_reserved_character")
        previous = char


def _check_shape(name: str) -> None:
    if not name.strip():
        raise _refuse("filename_empty")
    if len(name) > MAX_NAME_CHARS or len(name.encode("utf-8")) > MAX_NAME_BYTES:
        raise _refuse("filename_too_long")
    if name[0] == " " or name[-1] == " ":
        raise _refuse("filename_edge_space")
    if name[0] == ".":
        raise _refuse("filename_hidden")
    if name[0] == "-":
        raise _refuse("filename_leading_hyphen")
    if name[-1] == ".":
        raise _refuse("filename_trailing_period")
    if ".." in name:
        raise _refuse("filename_sequential_periods")
    # Windows resolves `NUL.pdf` and `com1.tar.gz` to the device, whatever follows the stem.
    if name.split(".", 1)[0].strip().casefold() in _WINDOWS_DEVICES:
        raise _refuse("filename_reserved_name")


def _ends_in_words(name: str) -> bool:
    """Whether the text after the last period has a space in it: words, not an extension.

    `Order No. 15 of 2024` has no extension. A profile that needs one refuses that name for
    lacking it, not for a bad one.
    """
    _, dot, suffix = name.rpartition(".")
    return bool(dot) and any(char.isspace() for char in suffix)


def _extension_of(name: str) -> str:
    """The case-folded last extension with its period, or "" when the name has none."""
    _, dot, suffix = name.rpartition(".")
    if not dot or _ends_in_words(name):
        return ""
    # ASCII before it is folded: case folding writes a sharp s (U+00DF) as `ss`, and a name
    # ending in `.cla` and a sharp s would be given the extension `.class`, which it lacks.
    suffix = suffix.lower() if suffix.isascii() else ""
    if _EXTENSION.fullmatch(suffix) is None:
        raise _refuse("filename_bad_extension")
    return f".{suffix}"


def _check_inner_extensions(name: str) -> None:
    """Refuse `invoice.php.pdf`: an executable extension anywhere before the last one.

    A part is read up to its first semicolon, where IIS stops reading: it runs
    `shell.asp;.jpg` as ASP. When the name ends in words instead of an extension, the last
    part is one more inner part.
    """
    *inner, last = name.split(".")
    read = [part.partition(";")[0].strip().casefold() for part in inner[1:]]
    if inner and _ends_in_words(name):
        # A space after the period makes it a word (`Dy. Reg`), so that one is not stripped.
        read.append(last.partition(";")[0].rstrip().casefold())
    if any(part in EXECUTABLE_EXTENSIONS for part in read):
        raise _refuse("filename_double_extension")


def _check_form(name: str) -> str:
    """Check one folded form of the name; returns its extension."""
    # Order matters to the caller only as far as which slug is reported: characters first, so
    # a NUL or a separator is named as such instead of as a length or shape problem.
    _check_characters(name)
    _check_shape(name)
    _check_inner_extensions(name)
    return _extension_of(name)


def check_filename(name: str) -> CheckedName:
    """Validate an upload's filename, or raise `IngestionError(TYPE_NOT_ALLOWED, <slug>)`.

    Every folded and percent-decoded form must pass and all of them must agree on the
    extension: a name whose extension changes when decoded (``a.pdf%2Eexe``) is trying to show
    one type to the check and another to whatever decodes it later. The readings that are not
    folded are checked for their characters only; shape and extension are judged on the
    folded ones. The display name is the fully decoded form; NFKC text is already composed, so
    it needs no further normalising.
    """
    if len(name) > _MAX_RAW_CHARS:
        raise _refuse("filename_too_long")
    if "\x00" in name:  # named first, whatever else is wrong with the name
        raise _refuse("filename_control_character")
    if _lookalikes(name):  # as given: the sender wrote it, the fold did not
        raise _refuse("filename_path_separator")
    settled, earlier, unfolded = _readings(name)
    # The fully decoded form first: it is what the name is, so it names the refusal.
    extension = _check_form(settled)
    for form in earlier:
        try:
            found = _check_form(form)
        except IngestionError as error:
            if error.detail_code != "filename_bad_extension":
                raise
            # An extension that only becomes one when decoded (`a.x%2Epdf`) agrees with
            # nothing. Words that are still encoded (`Order%20No.%2015`) are words.
            found = "" if _ends_in_words(settled) else None
        if found != extension:
            raise _refuse("filename_encoded_extension")
    for text in unfolded:
        _check_characters(text)
    return CheckedName(extension=extension, display_name=settled)


def generated_name(extension: str = "") -> str:
    """A storage name the application chose: 122 random bits and, at most, a checked extension.

    Nothing of the user's name survives, so it cannot traverse a path, collide with a Windows
    short (8.3) alias of an existing file or be predicted by another user. `extension` must be
    one `check_filename` returned.
    """
    bare = extension.removeprefix(".")
    if extension and (
        not extension.startswith(".")
        or len(bare) > _MAX_EXTENSION_CHARS
        or _EXTENSION.fullmatch(bare) is None
    ):
        msg = "generated_name takes an extension from check_filename"
        raise ValueError(msg)
    return f"{uuid.uuid4().hex}{extension}"
