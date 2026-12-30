"""Public figures whose names appear in holidays and observances (#152, #260).

"Is Dr B R Ambedkar Jayanti a holiday?" names a public figure, not a user's personal data, and
masking it made retrieval miss the holiday list. A titled name is kept only when the whole name is
on this list and an occasion word ("Jayanti", "Diwas", "birthday", ...) ends it or follows it;
any other titled name is still masked (I-6). Without the occasion word, "Shri Rajendra Prasad,
AE Cuttack, is hereby transferred" would keep a private person's name. The list is reviewed
code: adding a name masks less, so it needs a Shield code owner's review. Names that are also
common personal names are left off: bare first names (Mahavir, Jagannath, Aurobindo), a bare
surname (Ambedkar) and full names many people carry (Rajendra Prasad, Madhusudan Das).

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import re

# Casefolded, dots removed, single spaces.
PUBLIC_NAMES = frozenset(
    {
        "b r ambedkar",
        "bhimrao ambedkar",
        "bhimrao ramji ambedkar",
        "babasaheb ambedkar",
        "mahatma gandhi",
        "m k gandhi",
        "mohandas karamchand gandhi",
        "sarvepalli radhakrishnan",
        "s radhakrishnan",
        "a p j abdul kalam",
        "apj abdul kalam",
        "abdul kalam",
        "rabindranath tagore",
        "subhas chandra bose",
        "netaji subhas chandra bose",
        "vallabhbhai patel",
        "sardar vallabhbhai patel",
        "jawaharlal nehru",
        "swami vivekananda",
        "guru nanak",
        "guru nanak dev",
        "guru gobind singh",
        "guru ravidas",
        "birsa munda",
        # Odisha observances (the dev corpus is an Odisha utility's)
        "biju patnaik",
        "gopabandhu das",
        "fakir mohan senapati",
    }
)
_OCCASION_NEXT = re.compile(
    r"(?i)\s+(?:jayanti|jayanthi|punyatithi|diwas|divas|birthday|(?:birth|death) anniversary)\b"
)
_POSSESSIVE = re.compile(r"['\u2019]s$")


def normalise_name(name: str) -> str:
    """Casefolded, dots removed, whitespace collapsed: "B. R.  Ambedkar" -> "b r ambedkar"."""
    return " ".join(name.casefold().replace(".", " ").split())


def is_public_occasion(name: str, after: str) -> bool:
    """True when ``name`` ("B R Ambedkar", "Guru Nanak Dev's") is a listed public figure and
    ``after``, the text that follows it, starts with an occasion word (" Jayanti",
    " birthday"). Shield's name rule never takes the occasion word into the name."""
    key = _POSSESSIVE.sub("", normalise_name(name))
    return key in PUBLIC_NAMES and _OCCASION_NEXT.match(after) is not None
