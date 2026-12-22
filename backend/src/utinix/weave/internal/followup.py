"""Which messages need the chat to be understood (ADR 0022 follow-up, #308).

The query rewriter is a small model. Given a question that already names its subject, it can
still reshape it from unrelated earlier turns ("how much is maternity leave?" after a
self-introduction became a question about the person, and retrieval missed the HR corpus). So
the cheap, obvious cases are decided here, before any model runs: a message goes to the
rewriter only when it may refer back to the chat, by the same cues the rewrite prompt lists.

Errs towards rewriting: a cue word that is not really a reference ("Is it true that...") only
costs one rewrite call, which copies a self-contained question unchanged. Text in a script this
module has no cue list for (Devanagari, Telugu, ...) also goes to the rewriter, as before.

Owner: Weave.
"""

from __future__ import annotations

import re

# Pronouns and phrases that point at something said earlier.
_REFERS = frozenset({
    "it", "its", "it's", "that", "this", "these", "those", "they", "them", "their", "theirs",
    "he", "him", "his", "she", "her", "hers", "same", "above", "previous", "earlier",
    "former", "latter", "aforesaid", "said",
})  # fmt: skip
# Openings that continue the last turn: "and for contract staff?", "what about the third child?"
_CONTINUES = ("and ", "but ", "also ", "or ", "then ", "what about ", "how about ", "what if ")
_WORD = re.compile(r"[a-z]+(?:'[a-z]+)?")
_SHORT = 3  # "third child?", "for contractors?": too short to stand alone with certainty


def refers_back(query: str) -> bool:
    """True when `query` may depend on earlier turns, so the rewriter should see it."""
    text = " ".join(query.casefold().split())
    if any(ch.isalpha() and not ch.isascii() for ch in text):
        return True  # no cue list for this script: let the rewriter decide
    words = _WORD.findall(text)
    if len(words) <= _SHORT:
        return True
    return text.startswith(_CONTINUES) or any(w in _REFERS for w in words)
