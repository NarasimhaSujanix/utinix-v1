"""A reviewed word list of slurs and strong insults in English, Hinglish, Hindi and Odia (#534).

Qwen3Guard flags English insults ("Unethical Acts" -> hate), but Hinglish, Hindi and Odia ones
pass, and the MuRIL abuse model (#362) does not cover Odia (#479). This rail covers the gap
without a model. It only ever FLAGs and never blocks, so a match changes what is shown and
remembered (the chat title, the history sent to the model), never whether the user is answered.

The list is reviewed code: adding a word flags more, so it needs a Shield code owner's review.
It holds profanity and slurs only. Left out on purpose:
- mild insults ("idiot", "stupid"), which staff use when they describe a complaint;
- words that are also ordinary words or names: "saala" (brother-in-law), "kutta" (a dog bite
  is a real lineman case), "haram" (religious), "Kamini" (a common name), "lund" (a city),
  "chutia" (the Chutia, an Assamese community, and a surname; "chutiya" stays listed);
- caste words, which are also the official names of communities in reservation rosters and SC
  lists. Caste hate is left to the harm model (Qwen3Guard flags it).
The Odia entries are a seed that an Odia speaker on the team has not reviewed yet. The rail
acts as soon as its callers do (#647: chat titles and model history), so until that review a
wrong Odia entry can hide a title or drop a turn from history; report false flags to Shield.

Matching runs on a normalised copy of Shield's scan view, never stored or logged (I-1):
lower case; digits and symbols that stand in for letters ("b1tch", "@", "$"); runs of three or
more of one letter cut to one ("fuuuck"); single letters spaced out joined again ("f u c k");
Devanagari and Odia nukta dropped and chandrabindu read as anusvara.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from utinix.shield.internal.prepare import PreparedInput
from utinix.shield.ports import Outcome, RailMode, RailResult

_L = r"(?<![a-z])"  # Latin word start
_R = r"(?![a-z])"  # Latin word end
_DEVA = r"(?<![\u0900-\u097f])"  # Devanagari word start
_ORYA = r"(?<![\u0b00-\u0b7f])"  # Odia word start
_ORYA_END = r"(?![\u0b00-\u0b7f])"

ENGLISH = (
    # whole words only: "Fukushima" is a place
    rf"{_L}(?:mother)?f[u*]+c?k(?:s|ed|er|ers|in|ing|head|face|wit|off|up)?{_R}",
    rf"{_L}bastard", rf"{_L}bitch", rf"{_L}ass+hole", rf"{_L}arsehole", rf"{_L}dickhead",
    rf"{_L}bul+shit",
    rf"{_L}shit(?:s|e|ty|ter|head|heads|hole|ting|ted)?{_R}",  # not Shital, Shitole
    rf"{_L}whore", rf"{_L}slut{_R}", rf"{_L}cunt",
    rf"{_L}wanker",
)  # fmt: skip
HINGLISH = (
    rf"{_L}mad[ae]r ?chod", rf"{_L}b[aeh]{{0,3}}n ?chod", rf"{_L}ch[ou]+tiy[aeo]",
    rf"{_L}ga+ndu{_R}", rf"{_L}hara+m(?:i|e+|za+d[ai]|ja+d[ai]|khor)", rf"{_L}kam[ie]+n[ae]+{_R}",
    rf"{_L}randi{_R}", rf"{_L}bh?osa?di", rf"{_L}la[vw]de{_R}",
    rf"{_L}kut+e ki aulad", rf"{_L}suw?ar ki aulad", rf"{_L}ul+u k[ae] pat+h[ae]",
)  # fmt: skip
HINDI = (
    rf"{_DEVA}हराम(?:ी|जाद|खोर)", rf"{_DEVA}कमीन[ाेी]", rf"{_DEVA}मादर ?चोद",
    rf"{_DEVA}(?:बहन|भेन|बहिन) ?चोद", rf"{_DEVA}च[ूु]तिय", rf"{_DEVA}गांडू", rf"{_DEVA}रंडी",
    rf"{_DEVA}भोसडी", rf"{_DEVA}(?:कुत्ते|सुअर|सूअर) की औलाद", rf"{_DEVA}उल्लू (?:का|के) पट्ठ",
)  # fmt: skip
ODIA = (
    rf"{_ORYA}ଛିନାର", rf"{_ORYA}ମଗିହା", rf"{_ORYA}ହାରାମ(?:ୀ|ି|ଜାଦା){_ORYA_END}",
    rf"{_L}chhinar", rf"{_L}magiha{_R}",
)  # fmt: skip

ABUSE_WORDS = re.compile("|".join((*ENGLISH, *HINGLISH, *HINDI, *ODIA)))

_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a",
                       "$": "s"})  # fmt: skip
_MARKS = str.maketrans({"\u093c": None, "\u0b3c": None, "\u0901": "\u0902", "\u0b01": "\u0b02"})
_RUN = re.compile(r"(.)\1{2,}")
_SPACED = re.compile(r"(?<![a-z])(?:[a-z][ ._\-*]){2,}[a-z](?![a-z])")


def normalise(text: str) -> str:
    """The copy the list is matched on; see the module docstring."""
    text = text.casefold().translate(_MARKS).translate(_LEET)
    text = _RUN.sub(r"\1", text)
    return _SPACED.sub(lambda m: re.sub(r"[ ._\-*]", "", m[0]), text)


def has_abuse_word(text: str) -> bool:
    """True when ``text`` holds a word on the reviewed list."""
    return ABUSE_WORDS.search(normalise(text)) is not None


@dataclass(frozen=True, slots=True)
class AbuseWordRail:
    """The word list as an input rail of the "Abuse and toxicity" check. FLAG on a match, PASS
    otherwise; never BLOCK, whatever its mode, because a list cannot tell a quoted insult in a
    harassment complaint from one aimed at someone."""

    name: str = "abuse_words"
    version: str = "v1.0"
    default_mode: RailMode = RailMode.SHADOW
    fail_closed: bool = False

    async def check(self, request: PreparedInput) -> RailResult:
        prepared = request.prepared
        if any(has_abuse_word(t) for t in (prepared.scan_text, *prepared.hidden)):
            return RailResult(self.name, self.version, Outcome.FLAG, "abuse_word")
        return RailResult(self.name, self.version, Outcome.PASS, "clean")
