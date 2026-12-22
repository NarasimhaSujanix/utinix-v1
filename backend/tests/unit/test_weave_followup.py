"""Only a message that may refer back to the chat goes to the rewriter (#308, ADR 0022)."""

from __future__ import annotations

import pytest

from utinix.weave.internal.followup import refers_back


@pytest.mark.parametrize(
    "query",
    [
        "how much is maternity leave?",  # #308 Chat A: names its own subject
        "what is leave policy?",
        "What is the penalty for meter tampering",
        "who is CM of tamilnadu?",
        "What was my first question?",  # about the chat: the general reply reads the history
        "Can contract staff get maternity leave?",
    ],
)
def test_a_question_that_names_its_subject_goes_as_typed(query: str) -> None:
    assert not refers_back(query)


@pytest.mark.parametrize(
    "query",
    [
        "How long is it for the third child?",
        "And the penalty again?",
        "what about contract staff?",
        "Does that apply to linemen too?",
        "Who approves those requests?",
        "for contractors?",  # too short to be sure
        "good afternoon",
        "मातृत्व अवकाश कितना है?",  # no cue list for this script: the rewriter decides
    ],
)
def test_a_follow_up_goes_to_the_rewriter(query: str) -> None:
    assert refers_back(query)
