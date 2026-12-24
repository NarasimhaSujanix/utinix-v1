"""Rows for the admin console's Checks and Personal data tables (AD-SF-02, AD-SF-04).

Built from Shield's own registry, rails, modes, decision counts and masker, so the admin API
shows what Shield does, not a copy that can drift. The example column is produced by masking
the policy's example with the real Tier-0 rules, so consumer numbers come out masked, never as a
token, and Aadhaar, phone, consumer and voter-id masks keep at most the last four characters
(I-6, ADR 0007).

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from utinix.shield.internal.checks import CheckId, CheckInfo, DecisionSummary
from utinix.shield.internal.pii_policy import DEFAULT_POLICY, PiiAction, PiiRule, PiiView
from utinix.shield.internal.tier0 import mask_text
from utinix.shield.ports import IdentifierKind, RailMode

MODE_LABEL: Mapping[RailMode, str] = MappingProxyType(
    {RailMode.ENFORCE: "Enforce", RailMode.SHADOW: "Monitor", RailMode.OFF: "Off"}
)
PII_ACTION_LABEL: Mapping[PiiAction, str] = MappingProxyType(
    {
        PiiAction.MASK: "Mask",
        PiiAction.ALLOW: "Allow",
        PiiAction.ALLOW_INTERNAL: "Allow internal",
        PiiAction.SHOW_TO_PERMITTED: "Show to permitted",
        PiiAction.BLOCK: "Block",
    }
)


@dataclass(frozen=True, slots=True)
class CheckRow:
    """One row of the Checks table. ``rule_version`` is the highest version among the check's
    running rails, empty when none runs; ``hits`` counts non-pass decisions, enforced or shadow,
    in the summary given (the caller picks the window, e.g. the last 24 hours)."""

    id: CheckId
    check: str
    where: str
    catches: str
    on_failure: str
    mode: str
    hits: int
    rule_version: str


@dataclass(frozen=True, slots=True)
class PiiRow:
    """One row of the Personal data table, with action labels and a masked example."""

    kind: IdentifierKind
    identifier: str
    detection: str
    prompts: str
    answers: str
    logs: str
    example_after_masking: str


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version))


def check_rows(
    checks: Iterable[tuple[CheckInfo, RailMode, Sequence[str]]],
    summary: DecisionSummary | None = None,
) -> list[CheckRow]:
    """Rows from ``(check, mode, versions of its running rails)``, as ``Shield.check_rows``
    gathers them."""
    rows: list[CheckRow] = []
    for check, mode, versions in checks:
        hits = (
            summary.hits.get(check.id, 0) + summary.shadow_hits.get(check.id, 0) if summary else 0
        )
        version = max(versions, key=_version_key, default="")
        rows.append(
            CheckRow(
                check.id,
                check.label,
                check.where,
                check.catches,
                check.on_failure,
                MODE_LABEL[mode],
                hits,
                version,
            )
        )
    return rows


def pii_rows(policy: Mapping[IdentifierKind, PiiRule] = DEFAULT_POLICY) -> list[PiiRow]:
    """Rows for every identifier kind, in ``IdentifierKind`` order."""
    log = PiiView("log", policy=policy)
    rows: list[PiiRow] = []
    for kind in IdentifierKind:
        rule = policy.get(kind) or DEFAULT_POLICY[kind]
        example = mask_text(rule.example, log).text.value
        rows.append(
            PiiRow(
                kind,
                rule.label,
                rule.detection,
                PII_ACTION_LABEL[rule.prompt],
                PII_ACTION_LABEL[rule.answer],
                PII_ACTION_LABEL[rule.log],
                example,
            )
        )
    return rows
