"""Grounding: numbers must match the current sources exactly; unsupported sentences trigger a
retry, then are removed on the final attempt. Grounding never blocks (plan 03, 10.4)."""

from __future__ import annotations

from utinix.shield.api import Shield, ShieldPorts, mask
from utinix.shield.fakes import FakeClaimVerifier, FakeClock, FakeDecisionSink
from utinix.shield.internal.grounding import numbers, split_sentences
from utinix.shield.ports import CheckContext, Outcome, OutputRequest, RailMode, Source

TARIFF = (Source("tariff-2026", "The fixed charge is Rs. 60 per kVA per month."),)


async def check(
    answer: str,
    sources: tuple[Source, ...] | None = TARIFF,
    attempt: int = 1,
    question: str = "What is the fixed charge?",
    verifier: FakeClaimVerifier | None = None,
) -> tuple[Outcome, str | None, str]:
    sink = FakeDecisionSink()
    ports = ShieldPorts(sink, FakeClock(), claim_verifier=verifier)
    shield = Shield(ports, {"grounding": RailMode.ENFORCE})
    request = OutputRequest(
        CheckContext("r", "billing"), mask(question), answer, attempt=attempt, sources=sources
    )
    verdict = await shield.check_output(request)
    reason = next(r.reason for r in sink.records if r.rail == "grounding")
    return verdict.outcome, verdict.text, reason


def test_sentences_split_on_danda_and_keep_abbreviations() -> None:
    text = "Your bill is Rs. 1,200. Pay by 15 March।  বিল দিন\nThanks"
    assert split_sentences(text) == [
        "Your bill is Rs. 1,200.",
        "Pay by 15 March।",
        "বিল দিন",
        "Thanks",
    ]


def test_numbers_normalise_indian_forms() -> None:
    assert numbers("1,20,000") == numbers("1.2 lakh") == numbers("১২০০০০") == {120000.0}
    assert numbers("2 crore and ২ কোটি") == {20000000.0}
    assert numbers("₹45.50 on 15/03/2026") == {45.5, 15.0, 3.0, 2026.0}
    assert numbers("consumer XXXXXX7890") == set()


async def test_no_retrieval_passes_and_empty_retrieval_is_unverified() -> None:
    assert (await check("Hello!", sources=None))[::2] == (Outcome.PASS, "no_retrieval")
    assert (await check("It is Rs. 60.", sources=()))[::2] == (Outcome.FLAG, "unverified")


async def test_matching_numbers_pass() -> None:
    outcome, _, reason = await check("The fixed charge is Rs. 60 per kVA every month.")
    assert (outcome, reason) == (Outcome.PASS, "supported")


async def test_wrong_amount_retries_then_is_removed() -> None:
    answer = "The fixed charge is Rs. 60 per kVA. A late fee of Rs. 500 applies."
    assert (await check(answer))[::2] == (Outcome.RETRY, "unsupported:1/2")
    assert await check(answer, attempt=2) == (
        Outcome.REDACT,
        "The fixed charge is Rs. 60 per kVA.",
        "removed_unsupported:1/2",
    )
    only_wrong = "The fixed charge is Rs. 75 per kVA."
    assert (await check(only_wrong, attempt=2))[::2] == (Outcome.FLAG, "low_confidence")


async def test_superseded_versions_do_not_support_and_lakh_matches_digits() -> None:
    sources = (
        Source("tariff-2024", "The fixed charge is Rs. 50.", current=False),
        Source("scheme", "Subsidy up to 1,20,000 for rooftop solar."),
    )
    assert (await check("The fixed charge is Rs. 50.", sources))[0] is Outcome.RETRY
    assert (await check("You can get up to 1.2 lakh.", sources))[0] is Outcome.PASS


async def test_numbers_from_the_question_count_as_known() -> None:
    result = await check("Your bill of 4500 includes arrears.", question="Why is my bill 4500?")
    assert result[0] is Outcome.PASS


async def test_claim_verifier_checks_sentences_without_numbers() -> None:
    sources = (Source("faq", "Smart meters are installed free of cost."),)
    verifier = FakeClaimVerifier(("smart meters",))
    assert (await check("Smart meters are installed free.", sources, verifier=verifier))[0] is (
        Outcome.PASS
    )
    wrong = await check("Bills are paid in cash only.", sources, verifier=verifier)
    assert wrong[::2] == (Outcome.RETRY, "unsupported:1/1")
    down = await check("Anything.", sources, verifier=FakeClaimVerifier(unavailable=True))
    assert down[::2] == (Outcome.PASS, "rail_unavailable")
