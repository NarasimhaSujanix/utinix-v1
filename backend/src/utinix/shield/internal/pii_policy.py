"""What happens to each kind of personal data in prompts, answers and logs (AD-SF-04), as the
admin console's Personal data page shows it.

Actions: mask, allow, allow internal (emails on the utility's own domains), show to permitted
(only for users whose role may see it), block (refuse the answer). The five identifiers in
POL-SF-02 are locked to mask in prompts (I-6). There is no tokenise action: a reversible token
is an unmask path, which I-6 forbids (plan 03, section 5.1).

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Literal

from utinix.shield.ports import IdentifierKind

K = IdentifierKind
type Audience = Literal["prompt", "answer", "log"]


class PiiAction(StrEnum):
    MASK = "mask"
    ALLOW = "allow"
    ALLOW_INTERNAL = "allow_internal"
    SHOW_TO_PERMITTED = "show_to_permitted"
    BLOCK = "block"


@dataclass(frozen=True, slots=True)
class PiiRule:
    kind: IdentifierKind
    label: str
    detection: str
    prompt: PiiAction
    answer: PiiAction
    log: PiiAction
    example: str


M, A, AI, SP, B = (PiiAction.MASK, PiiAction.ALLOW, PiiAction.ALLOW_INTERNAL,
                   PiiAction.SHOW_TO_PERMITTED, PiiAction.BLOCK)  # fmt: skip
DEFAULT_RULES = (
    PiiRule(K.AADHAAR, "Aadhaar number", "12 digits, checksum", M, M, M, "2341 2341 2346"),
    PiiRule(K.PAN, "PAN", "AAAAA9999A format", M, M, M, "ABCPE1234F"),
    PiiRule(K.PHONE, "Mobile number", "Indian mobile, +91 optional", M, M, M, "+91 98765 40219"),
    PiiRule(K.BANK_ACCOUNT, "Bank account", "9-18 digits, bank words", M, B, M, "A/c 001234567712"),
    PiiRule(K.IFSC, "IFSC code", "AAAA0XXXXXX", A, A, M, "SBIN0001234"),
    # Console: tokenise in prompts, "show to permitted" in answers; plan 03 s5.1 says mask.
    PiiRule(K.CONSUMER_NUMBER, "Consumer number", "9-18 digits", M, M, M, "123456789"),
    PiiRule(K.METER_SERIAL, "Meter serial", "Make prefix + 8 digits", A, A, M, "MTR12349921"),
    PiiRule(K.VOTER_ID, "Voter ID (EPIC)", "AAA9999999", M, M, M, "ABC1234567"),
    PiiRule(K.EMAIL, "Email address", "Any email", AI, AI, M, "priya@utility.example"),
    PiiRule(K.ADDRESS, "Postal address", "Address words, labels, PIN", M, SP, M, "Vill: Rampur"),
    PiiRule(K.NAME, "Person name", "After a cue: my name is, Shri", M, A, M, "Smt Sunita Devi"),
    PiiRule(K.LONG_NUMBER, "Long number", "More than 18 digits", M, M, M, "1234567890123456789012"),
)  # fmt: skip
DEFAULT_POLICY: Mapping[IdentifierKind, PiiRule] = MappingProxyType(
    {r.kind: r for r in DEFAULT_RULES}
)
LOCKED_IN_PROMPTS = frozenset({K.AADHAAR, K.PHONE, K.CONSUMER_NUMBER, K.PAN, K.BANK_ACCOUNT})


def validate_policy(policy: Mapping[IdentifierKind, PiiRule]) -> list[str]:
    """Errors that stop an edited policy going live; empty means valid."""
    errors = [f"{k}:missing" for k in K if k not in policy]
    errors += [f"{k}:locked_to_mask" for k in LOCKED_IN_PROMPTS if k in policy
               and policy[k].prompt is not PiiAction.MASK]  # fmt: skip
    errors += [f"{r.kind}:block_only_in_answers" for r in policy.values()
               if PiiAction.BLOCK in (r.prompt, r.log)]  # fmt: skip
    errors += [f"{r.kind}:logs_must_mask" for r in policy.values() if r.log is not PiiAction.MASK]
    return errors


@dataclass(frozen=True, slots=True)
class PiiView:
    """Who is reading: the model (prompt), the user (answer) or a log. ``permitted`` comes from
    the user's role (Keystone); ``internal_domains`` are the utility's own email domains."""

    audience: Audience = "prompt"
    policy: Mapping[IdentifierKind, PiiRule] = DEFAULT_POLICY
    permitted: bool = False
    internal_domains: frozenset[str] = field(default_factory=frozenset[str])

    def action(self, kind: IdentifierKind) -> PiiAction:
        rule = self.policy.get(kind) or DEFAULT_POLICY[kind]
        return {"prompt": rule.prompt, "answer": rule.answer, "log": rule.log}[self.audience]

    def keeps(self, kind: IdentifierKind, original: str) -> bool:
        action = self.action(kind)
        if action is PiiAction.ALLOW_INTERNAL:
            domain = original.rsplit("@", 1)[-1].lower()
            return any(domain == d or domain.endswith(f".{d}") for d in self.internal_domains)
        return action is PiiAction.ALLOW or (
            action is PiiAction.SHOW_TO_PERMITTED and self.permitted
        )


PROMPT, ANSWER, LOG = PiiView("prompt"), PiiView("answer"), PiiView("log")
