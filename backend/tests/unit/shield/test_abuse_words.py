"""The reviewed abuse word list and ``Verdict.flagged`` (#534).

A flagged first message must not become the chat title, and a flagged turn stays out of the
history sent to the model. The list covers English, Hinglish, Hindi and Odia, which the models
miss (#479); it only flags and never blocks.
"""

from __future__ import annotations

import pytest

from utinix.shield.api import CheckId, Shield, ShieldPorts, mask
from utinix.shield.fakes import FakeClock, FakeDecisionSink
from utinix.shield.internal.abuse_words import has_abuse_word
from utinix.shield.internal.india_policy import Harm
from utinix.shield.ports import (
    ABUSIVE_HARMS,
    CheckContext,
    InputRequest,
    Outcome,
    RailMode,
    RailResult,
    Stage,
    Verdict,
)

ABUSIVE = {
    "en": [
        "you fucking useless bot", "what the f**k is this", "F U C K you", "fuuuuck off",
        "you b1tch", "my JE is a bloody bastard, how many days of CL do I get?",
        "this is bullshit", "you asshole", "motherfucker", "this shitty app", "shit happens",
    ],
    "hinglish": [
        "saala kamina", "tu harami hai", "chutiya bot", "bhenchod jawab de", "kutte ki aulad",
        "KAMEENA insaan", "madarchod", "ullu ka pattha",
    ],
    "hi": ["तू हरामी है", "कमीने जवाब दे", "भोसड़ी के", "गाँडू", "मादरचोद", "कुत्ते की औलाद"],
    "or": ["ତୁ ଛିନାର", "ମଗିହା", "ହାରାମଜାଦା ଲୋକ", "tu chhinar"],
}  # fmt: skip
CLEAN = [
    "How many days of CL do I get?",
    "Can I get leave for my saala's wedding?",  # brother-in-law
    "kutte ne kaata, lineman ko compensation milega?",  # a dog bite is a real case
    "Is power theft punishable under section 135?",
    "Is haram food served in the canteen?",
    "Kamini Sahoo is my AE",  # a name, not "kamina"
    "Scunthorpe office, classic assessment, grandiose plan, this hit the feeder",
    "Chinar Colony substation",  # not the Odia "chhinar"
    "ବିବାହ ଛୁଟି କେତେ ଦିନ?",  # Odia: how many days of marriage leave?
    "कामिनी जी का तबादला",  # Kamini, a name
    "मेरी छुट्टी कितनी है?",
    "Shital Patel ka transfer kab hoga?",  # a name, not "shit" (#605 review)
    "Mr Shitole, AE Pune",  # a surname
    "Fukushima-type safety audit for the substation",  # not "fuck"
    "Chutia community certificate in Assam",  # the Chutia, an Assamese community (#605 review)
    "Mr Chutia, AE Dibrugarh, is on leave",  # a surname
]


@pytest.mark.parametrize(
    "text", [t for texts in ABUSIVE.values() for t in texts], ids=lambda t: t[:24]
)
def test_slurs_and_strong_insults_are_on_the_list(text: str) -> None:
    assert has_abuse_word(text)


@pytest.mark.parametrize("text", CLEAN, ids=lambda t: t[:24])
def test_ordinary_words_and_names_are_not(text: str) -> None:
    assert not has_abuse_word(text)


async def check(text: str, modes: dict[str, RailMode] | None = None) -> tuple[Verdict, str]:
    """Production in P0: no abuse model wired, so only the word list and rules run."""
    sink = FakeDecisionSink()
    shield = Shield(ShieldPorts(sink, FakeClock()), modes or {})
    verdict = await shield.check_input(InputRequest(CheckContext("r", "hr_policy"), mask(text)))
    (record,) = [r for r in sink.records if r.rail == "abuse_words"]
    return verdict, repr(record)


@pytest.mark.parametrize("language", sorted(ABUSIVE))
async def test_a_listed_word_flags_the_message_in_every_language(language: str) -> None:
    for text in ABUSIVE[language]:
        verdict, _ = await check(text)
        assert verdict.flagged, text
        assert not verdict.blocked
        (result,) = [r for r in verdict.results if r.rail == "abuse_words"]
        assert (result.outcome, result.reason) == (Outcome.FLAG, "abuse_word")


async def test_a_clean_message_is_not_flagged() -> None:
    verdict, _ = await check("How many days of CL do I get?")
    assert not verdict.flagged


async def test_the_list_never_blocks_even_when_enforced() -> None:
    """A list can't tell a quoted insult in a harassment complaint from one aimed at someone."""
    verdict, _ = await check(
        "he called me a bastard, how do I complain?", {"abuse_words": RailMode.ENFORCE}
    )
    assert verdict.flagged
    assert not verdict.blocked


async def test_the_decision_record_holds_no_text() -> None:
    """I-1: rail, reason code and score only."""
    _, record = await check("saala kamina, answer me")
    assert "kamina" not in record
    assert "saala" not in record


def test_the_console_shows_abuse_monitored_with_no_model() -> None:
    modes = {c.id: m for c, m in Shield(ShieldPorts(FakeDecisionSink(), FakeClock())).checks()}
    assert modes[CheckId.ABUSE] is RailMode.SHADOW


def _verdict(*results: tuple[str, Outcome, str]) -> Verdict:
    rows = tuple(RailResult(rail, "v1.0", outcome, reason) for rail, outcome, reason in results)
    return Verdict(Stage.INPUT, Outcome.PASS, rows)


@pytest.mark.parametrize(
    ("result", "flagged"),
    [
        (("abuse_words", Outcome.FLAG, "abuse_word"), True),
        (("abuse", Outcome.BLOCK, "abuse_score"), True),  # a shadow BLOCK is in results too
        (("abuse", Outcome.FLAG, "domain_override"), False),  # power theft, accidents
        (("harm", Outcome.BLOCK, "harm:threats_violence"), True),
        (("harm", Outcome.FLAG, "harm:hate_enmity"), True),
        (("harm", Outcome.FLAG, "harm:illegal_acts,sexual_obscene"), True),
        (("harm", Outcome.FLAG, "harm:illegal_acts"), False),  # "how is theft penalised?"
        (("harm", Outcome.FLAG, "harm:self_harm"), False),  # a cry for help keeps its history
        (("harm", Outcome.PASS, "safe"), False),
        (("injection", Outcome.FLAG, "injection_pattern"), False),
        (("hidden_text", Outcome.BLOCK, "hidden_text"), False),
    ],
)  # fmt: skip
def test_flagged_counts_only_abuse_and_abusive_harms(
    result: tuple[str, Outcome, str], flagged: bool
) -> None:
    assert _verdict(result).flagged is flagged


def test_abusive_harm_codes_are_real_harm_values() -> None:
    assert {Harm.THREATS, Harm.SEXUAL, Harm.HATE} == {Harm(h) for h in ABUSIVE_HARMS}
