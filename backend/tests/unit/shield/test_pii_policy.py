"""The Personal data page's actions per identifier: prompts, answers and logs (AD-SF-04)."""

from __future__ import annotations

from dataclasses import replace

from utinix.shield.api import (
    DEFAULT_POLICY,
    PiiAction,
    Shield,
    ShieldPorts,
    mask,
    validate_policy,
)
from utinix.shield.fakes import FakeClock, FakeDecisionSink
from utinix.shield.ports import CheckContext, IdentifierKind, Outcome, OutputRequest

K = IdentifierKind
CTX = CheckContext("r", "billing")


def shield() -> Shield:
    ports = ShieldPorts(FakeDecisionSink(), FakeClock(), internal_domains=frozenset({"wbsedcl.in"}))
    return Shield(ports)


async def answer(text: str, *, permitted: bool = False) -> tuple[Outcome, str | None]:
    request = OutputRequest(CTX, mask("q"), text, may_see_personal=permitted)
    verdict = await shield().check_output(request)
    return verdict.outcome, verdict.text


async def test_emails_are_allowed_only_for_internal_domains() -> None:
    report = await shield().mask_message("mail cc@wbsedcl.in or me at ravi@gmail.com")
    assert report.text.value == "mail cc@wbsedcl.in or me at [EMAIL]"
    assert (await answer("Write to cc@wbsedcl.in, not x@gmail.com"))[1] == (
        "Write to cc@wbsedcl.in, not [EMAIL]"
    )


async def test_addresses_in_answers_show_only_to_permitted_users() -> None:
    text = "Supply address: Vill: Rampur"
    assert (await answer(text))[1] == "Supply address: [ADDRESS]"
    assert (await answer(text, permitted=True))[1] == text


async def test_bank_accounts_in_answers_are_blocked() -> None:
    outcome, text = await answer("Refund goes to bank account 001234567712")
    assert outcome is Outcome.BLOCK
    assert text is None


async def test_consumer_numbers_are_masked_in_answers_even_for_permitted_users() -> None:
    assert (await answer("Consumer 123456789 is paid", permitted=True))[1] == (
        "Consumer XXXXX6789 is paid"
    )


def test_policy_edits_are_validated() -> None:
    assert validate_policy(DEFAULT_POLICY) == []
    aadhaar = DEFAULT_POLICY[K.AADHAAR]
    allow = {**DEFAULT_POLICY, K.AADHAAR: replace(aadhaar, prompt=PiiAction.ALLOW)}
    assert "aadhaar:locked_to_mask" in validate_policy(allow)
    log = {**DEFAULT_POLICY, K.IFSC: replace(DEFAULT_POLICY[K.IFSC], log=PiiAction.ALLOW)}
    assert "ifsc:logs_must_mask" in validate_policy(log)
    missing = {k: v for k, v in DEFAULT_POLICY.items() if k is not K.NAME}
    assert validate_policy(missing) == ["name:missing"]
