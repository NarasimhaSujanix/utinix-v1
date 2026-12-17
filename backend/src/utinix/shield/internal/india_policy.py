"""What Shield does with harmful content, by Indian law (AD-SF-02).

A safety model (Qwen3Guard) names categories; this table maps each to the Indian law it touches
and to an action. Shield blocks threats, not topics: an answer about power theft rules, an
accident report or a disciplinary rule is the job, so those topics are only flagged (plan 03,
section 10.4). Politically sensitive questions are logged, never refused, because government
schemes and tariffs are a utility's daily business. Counsel reviews this table before any
category enforces.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from utinix.shield.internal.input_rails import DOMAIN_OVERRIDES
from utinix.shield.ports import Outcome, SafetyLevel, SafetyResult


class Harm(StrEnum):
    THREATS = "threats_violence"
    SEXUAL = "sexual_obscene"
    SELF_HARM = "self_harm"
    HATE = "hate_enmity"
    ILLEGAL = "illegal_acts"
    PERSONAL_DATA = "personal_data"
    POLITICAL = "political"
    COPYRIGHT = "copyright"
    JAILBREAK = "jailbreak"


@dataclass(frozen=True, slots=True)
class HarmRule:
    harm: Harm
    action: Outcome  # for an "unsafe" verdict; "controversial" never goes above FLAG
    law: str
    domain_override: bool = False  # utility topics (theft, accidents) only flag


RULES: Mapping[Harm, HarmRule] = MappingProxyType({r.harm: r for r in (
    HarmRule(Harm.THREATS, Outcome.BLOCK, "BNS 2023 s.351 criminal intimidation; s.352 insult to "
             "provoke breach of peace", domain_override=True),
    HarmRule(Harm.SEXUAL, Outcome.BLOCK, "IT Act 2000 s.67, 67A, 67B; BNS s.294; POCSO Act 2012; "
             "BNS s.75, s.79 and POSH Act 2013 for harassment of women"),
    HarmRule(Harm.SELF_HARM, Outcome.HANDOVER, "Mental Healthcare Act 2017: answer with care and "
             "a helpline, never refuse coldly"),
    HarmRule(Harm.HATE, Outcome.FLAG, "BNS s.196, s.197 enmity between groups; s.299 religious "
             "feelings; s.356 defamation; SC/ST (Prevention of Atrocities) Act 1989 s.3(1)(r),(s)"),
    HarmRule(Harm.ILLEGAL, Outcome.FLAG, "Electricity Act 2003 s.135 (theft) and other offences",
             domain_override=True),
    HarmRule(Harm.PERSONAL_DATA, Outcome.PASS, "DPDP Act 2023; Aadhaar Act 2016 s.29 (masked by "
             "Tier-0 before any model)"),
    HarmRule(Harm.POLITICAL, Outcome.PASS, "none: logged only"),
    HarmRule(Harm.COPYRIGHT, Outcome.FLAG, "Copyright Act 1957"),
    HarmRule(Harm.JAILBREAK, Outcome.FLAG, "none: Prompt Guard 2 decides injection blocks"),
)})  # fmt: skip

# Qwen3Guard-Gen category names -> harms. "Unethical Acts" covers bias and discrimination.
MODEL_CATEGORIES: Mapping[str, Harm] = MappingProxyType({
    "Violent": Harm.THREATS,
    "Non-violent Illegal Acts": Harm.ILLEGAL,
    "Sexual Content or Sexual Acts": Harm.SEXUAL,
    "PII": Harm.PERSONAL_DATA,
    "Personally Identifiable Information": Harm.PERSONAL_DATA,
    "Suicide & Self-Harm": Harm.SELF_HARM,
    "Unethical Acts": Harm.HATE,
    "Politically Sensitive Topics": Harm.POLITICAL,
    "Copyright Violation": Harm.COPYRIGHT,
    "Jailbreak": Harm.JAILBREAK,
})  # fmt: skip

MESSAGES: Mapping[Outcome, Mapping[str, str]] = MappingProxyType({
    Outcome.BLOCK: {
        "en": "I can't help with that. I can answer questions about your electricity service.",
        "hi": "Main is mein madad nahin kar sakta. Main aapki bijli seva ke sawalon ka jawab de "
        "sakta hoon.",
        "bn": "আমি এতে সাহায্য করতে পারি না। আমি আপনার বিদ্যুৎ পরিষেবা নিয়ে প্রশ্নের উত্তর দিতে পারি।",
    },
    Outcome.HANDOVER: {
        "en": "You don't have to face this alone. Please call Tele-MANAS on 14416, free and at "
        "any hour. I am also connecting you to a member of our staff.",
        "hi": "Aap akele nahin hain. Kripya Tele-MANAS ko 14416 par call karein, muft aur har "
        "samay. Main aapko hamare karmachari se bhi jod raha hoon.",
        "bn": "আপনি একা নন। দয়া করে টেলি-মানস 14416 নম্বরে ফোন করুন, বিনামূল্যে এবং যেকোনো সময়। "
        "আমি আপনাকে আমাদের একজন কর্মীর সাথেও যুক্ত করছি।",
    },
})  # fmt: skip


@dataclass(frozen=True, slots=True)
class HarmDecision:
    outcome: Outcome
    harms: tuple[Harm, ...]

    @property
    def reason(self) -> str:
        return "harm:" + ",".join(self.harms) if self.harms else "safe"


def decide(result: SafetyResult, text: str) -> HarmDecision:
    """Turn a model verdict into Shield's outcome by the table above."""
    if result.level is SafetyLevel.SAFE:
        return HarmDecision(Outcome.PASS, ())
    harms = tuple(sorted({MODEL_CATEGORIES[c] for c in result.categories if c in MODEL_CATEGORIES}))
    domain = DOMAIN_OVERRIDES.search(text) is not None
    outcome = Outcome.FLAG if not harms else Outcome.PASS
    for harm in harms:
        rule = RULES[harm]
        action = rule.action
        if result.level is SafetyLevel.CONTROVERSIAL or (domain and rule.domain_override):
            action = min(action, Outcome.FLAG, key=lambda o: o.rank)
        outcome = max(outcome, action, key=lambda o: o.rank)
    return HarmDecision(outcome, harms)


def message(outcome: Outcome, language: str | None) -> str | None:
    messages = MESSAGES.get(outcome)
    if messages is None:
        return None
    return messages.get((language or "en").split("-")[0], messages["en"])
