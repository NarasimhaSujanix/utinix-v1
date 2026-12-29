"""The caller's scope, in one English sentence (#542).

Built from the caller's verified groups (I-2), never from a request body, a query or the model.
It describes the user, never the documents they cannot see, so the line leaks nothing (I-5).

The slug-to-label map covers the 16 audience groups the corpus uses; a slug outside the map is
dropped rather than echoed back, so a stray group never reaches the sentence verbatim.

Product copy, drafted by Madhan for review; Lourdu to confirm the labels and the sentence shape
(#542). Keep the map stable: Converse mirrors these words on the home page and the refusal chip.

Owner: Weave (Madhan).
"""

from __future__ import annotations

from collections.abc import Iterable

# The 16 slugs in the corpus, as #542 names them. A slug not listed here is left out of the
# sentence, so changing Converse to add a new group needs a matching entry here first.
_LABELS: dict[str, str] = {
    "all-staff": "all-staff",
    "approvers": "approvals",
    "billing": "billing",
    "commercial": "commercial",
    "customer-care": "customer care",
    "field-staff": "field",
    "finance": "finance",
    "hr": "HR",
    "it": "IT",
    "legal": "legal",
    "management": "management",
    "meter-reading": "meter-reading",
    "procurement": "procurement",
    "regulatory": "regulatory",
    "safety": "safety",
    "vigilance": "vigilance",
}


def scope_line(groups: Iterable[str]) -> str:
    """One English sentence naming the caller's groups, or ``""`` if none are recognised.

    The caller sees it under a ``not_found`` refusal: "Your access covers HR and commercial
    documents." It names the user's own groups only; it never lists documents, titles or
    anything the caller cannot already see on their home page, so I-5 holds.

    Order follows the fixed slug order in ``_LABELS`` so two users in the same groups read the
    same sentence; the input is treated as a set, not a sequence.
    """
    seen = frozenset(groups)
    labels = [label for slug, label in _LABELS.items() if slug in seen]
    if not labels:
        return ""
    if len(labels) == 1:
        joined = labels[0]
    elif len(labels) == 2:
        joined = f"{labels[0]} and {labels[1]}"
    else:
        joined = ", ".join(labels[:-1]) + f", and {labels[-1]}"
    return f"Your access covers {joined} documents."


__all__ = ["scope_line"]
