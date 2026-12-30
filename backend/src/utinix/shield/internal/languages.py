"""The 22 scheduled languages of India plus English: Shield's language registry (ADR 0034).

Every user-facing Shield text (refusals, the crisis and staff handovers, the bill notice) has an
entry for each language here, either a translation or a named fallback language its readers
know. ``pick`` chooses the text for a BCP 47 code ("or", "hi-Latn"), and ``guess`` reads the
language from the script and a few common words when no language identifier (IndicLID) is
wired. Codes are ISO 639-1 where one exists, else ISO 639-3 (brx, doi, kok, mai, mni, sat).

A script shared by several languages (Devanagari: Hindi, Marathi, Nepali, Konkani, Maithili,
Sanskrit, Dogri, Bodo) is told apart only by common words, and only when two or more of one
language's words occur; otherwise the script's main language wins. That is a guess for picking
a message, not a measurement: IndicLID replaces it when it is served.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True, slots=True)
class Language:
    code: str
    name: str
    scripts: tuple[str, ...]  # ISO 15924
    fallback: str | None = None
    """The language its texts are shown in until a native speaker translates them."""


LANGUAGES = (
    Language("en", "English", ("Latn",)),
    Language("as", "Assamese", ("Beng",)),
    Language("bn", "Bengali", ("Beng",)),
    Language("brx", "Bodo", ("Deva",), fallback="hi"),
    Language("doi", "Dogri", ("Deva",), fallback="hi"),
    Language("gu", "Gujarati", ("Gujr",)),
    Language("hi", "Hindi", ("Deva", "Latn")),
    Language("kn", "Kannada", ("Knda",)),
    Language("ks", "Kashmiri", ("Arab", "Deva"), fallback="ur"),
    Language("kok", "Konkani", ("Deva",), fallback="mr"),
    Language("mai", "Maithili", ("Deva",), fallback="hi"),
    Language("ml", "Malayalam", ("Mlym",)),
    Language("mni", "Manipuri (Meitei)", ("Mtei", "Beng"), fallback="en"),
    Language("mr", "Marathi", ("Deva",)),
    Language("ne", "Nepali", ("Deva",)),
    Language("or", "Odia", ("Orya",)),
    Language("pa", "Punjabi", ("Guru",)),
    Language("sa", "Sanskrit", ("Deva",), fallback="hi"),
    Language("sat", "Santali", ("Olck",), fallback="en"),
    Language("sd", "Sindhi", ("Arab", "Deva"), fallback="ur"),
    Language("ta", "Tamil", ("Taml",)),
    Language("te", "Telugu", ("Telu",)),
    Language("ur", "Urdu", ("Arab",)),
)
BY_CODE: Mapping[str, Language] = MappingProxyType({lang.code: lang for lang in LANGUAGES})
SCHEDULED = frozenset(BY_CODE) - {"en"}

# The script's main language, when no word says otherwise.
SCRIPT_DEFAULT: Mapping[str, str] = MappingProxyType({
    "Deva": "hi", "Beng": "bn", "Guru": "pa", "Gujr": "gu", "Orya": "or", "Taml": "ta",
    "Telu": "te", "Knda": "kn", "Mlym": "ml", "Arab": "ur", "Olck": "sat", "Mtei": "mni",
})  # fmt: skip

# Common words that only one language of a shared script uses. Two hits pick the language.
_DEVANAGARI_WORDS: Mapping[str, frozenset[str]] = MappingProxyType({
    "mr": frozenset({"आहे", "आहेत", "नाही", "मला", "आणि", "माझे", "माझी", "माझा", "तुम्ही",
                     "कसे", "किती", "आम्ही", "करावे"}),
    "ne": frozenset({"छ", "छन्", "छैन", "मेरो", "तपाईं", "तपाईंको", "गर्नुहोस्", "हुन्छ",
                     "कति", "किन", "हुन"}),
    "mai": frozenset({"अछि", "छथि", "हमर", "अहाँ", "अहाँक", "कोना", "छी", "नहि", "केँ"}),
    "kok": frozenset({"आसा", "म्हाका", "म्हजें", "किदें", "कित्याक", "तुमकां", "जाता",
                      "आसात"}),
    "sa": frozenset({"अस्ति", "भवति", "अहम्", "कथम्", "किम्", "मम", "त्वम्", "वयम्",
                     "सन्ति", "भवतः"}),
    "doi": frozenset({"तुसें", "असें", "ऐ", "नेईं", "तुंदा", "तुंदी"}),
    "brx": frozenset({"आं", "नोंथां", "नोंथांनि", "जोंनि", "नङा"}),
})  # fmt: skip
# Romanised cue words. Words that are also English words or common names ("ache", "mane", "tame",
# "mala", "kashi", "naan", "ide", "ami") are left out. Three cue words decide the language even
# in code-mixed text ("Mera leave balance kya hai, please check and tell me..."); two decide it
# only if they outnumber English function words, so "Amar and Hobe paid the bill" stays English.
# Hinglish is the exception: none of its cue words is an English word or name, so two of them
# decide it whatever else the message holds, as before the registry ("Is my bill paid? nahi hua
# kya" is hi-Latn).
_LATIN_WORDS: Mapping[str, frozenset[str]] = MappingProxyType({
    "hi-Latn": frozenset({"hai", "hain", "nahi", "kya", "mera", "meri", "mujhe", "kyun", "karo",
                          "kaise", "batao", "aur"}),
    "bn-Latn": frozenset({"amar", "amake", "apnar", "kemon", "korbo", "keno", "bolun", "hobe"}),
    "or-Latn": frozenset({"mora", "apana", "apananka", "kemiti", "achhi", "kahinki", "karibi"}),
    "ta-Latn": frozenset({"enna", "ennoda", "ungal", "eppadi", "irukku", "illai", "venum",
                          "sollunga"}),
    "te-Latn": frozenset({"nenu", "meeru", "naaku", "enti", "undi", "ledu", "kavali",
                          "cheppandi"}),
    "mr-Latn": frozenset({"aahe", "aahet", "majha", "majhi", "mazha", "mazhi", "tumhi"}),
    "gu-Latn": frozenset({"tamaru", "tamari", "chhe", "nathi", "karvu", "maru", "hatu"}),
    "pa-Latn": frozenset({"mainu", "tusi", "tuhada", "kiven", "kidda", "sanu"}),
    "kn-Latn": frozenset({"nanu", "nimma", "nanage", "hege", "beku", "yaake"}),
    "ml-Latn": frozenset({"njan", "ningal", "ningalude", "enikku", "enthu", "engane", "venam"}),
})  # fmt: skip
_ENGLISH = frozenset({"the", "and", "is", "are", "was", "were", "my", "your", "it", "this", "that",
                      "of", "for", "with", "have", "has", "had", "does", "did", "what", "why",
                      "how", "when", "where", "please", "can", "will"})  # fmt: skip
_ASSAMESE_LETTERS = frozenset("\u09f0\u09f1")  # ৰ ৱ: Assamese, not Bengali
_SINDHI_LETTERS = frozenset("\u067b\u0680\u067d\u067f\u0684\u0683\u0687\u068a\u068c\u068d"
                            "\u068f\u0699\u06a6\u06aa\u06b3\u06b1")  # fmt: skip
_KASHMIRI_LETTERS = frozenset("\u0672\u06c4\u0620")  # ٲ ۄ ؠ
_STRIP = "।॥,.?!;:\"'()[]{}،؟\u06d4"  # \u06d4: Arabic full stop (Urdu)


def _words(text: str) -> set[str]:
    return {w.strip(_STRIP) for w in text.casefold().split()} - {""}


def _best(words: set[str], table: Mapping[str, frozenset[str]]) -> str | None:
    hits = {code: len(words & cues) for code, cues in table.items()}
    code, count = max(hits.items(), key=lambda kv: kv[1])
    return code if count >= 2 else None


_DECIDING_CUES = 3
_NO_LOOK_ALIKES = frozenset({"hi-Latn"})  # two cue words always decide these (see above)


def _romanised(words: set[str]) -> str:
    code = _best(words, _LATIN_WORDS)
    if code is None:
        return "en"
    if code in _NO_LOOK_ALIKES:
        return code
    cues = len(words & _LATIN_WORDS[code])
    return code if cues >= _DECIDING_CUES or cues > len(words & _ENGLISH) else "en"


def guess(script: str, text: str) -> str:
    """The language a ``script``-dominated text is most likely in (see the module docstring)."""
    if script == "Latn":
        return _romanised(_words(text))
    if script == "Deva":
        return _best(_words(text), _DEVANAGARI_WORDS) or "hi"
    if script == "Beng" and _ASSAMESE_LETTERS & set(text):
        return "as"
    if script == "Arab":
        letters = set(text)
        if _SINDHI_LETTERS & letters:
            return "sd"
        if _KASHMIRI_LETTERS & letters:
            return "ks"
    return SCRIPT_DEFAULT.get(script, "und")


def candidates(code: str | None) -> list[str]:
    """Message keys to try for ``code``, best first: "or-Latn" -> or-Latn, or, en."""
    code = code or "en"
    base = code.split("-")[0]
    keys = [code, base]
    fallback = BY_CODE[base].fallback if base in BY_CODE else None
    if fallback:
        keys.append(fallback)
    keys.append("en")
    return list(dict.fromkeys(keys))


def pick(messages: Mapping[str, str], code: str | None) -> str:
    """The text in ``messages`` for ``code``; ``messages`` must have "en"."""
    for key in candidates(code):
        if key in messages:
            return messages[key]
    raise KeyError("en")
