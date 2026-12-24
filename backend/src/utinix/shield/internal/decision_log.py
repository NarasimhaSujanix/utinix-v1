"""Decision records as rows of ``governance.shield_decision`` (AD-SF-11, Vault migration 0010).

The table keeps fewer, coarser columns than ``DecisionRecord``: four actions, three modes and
four stages, and a score between 0 and 1. The mapping lives here so that the Vault adapter only
writes rows and the meaning of each code stays with Shield.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from utinix.shield.ports import DecisionRecord, IdentifierKind, MaskReport, Outcome, RailMode, Stage

type Action = Literal["mask", "block", "flag", "log"]
type LogStage = Literal["ingress", "pre_model", "post_model", "tool_output"]
type LogMode = Literal["enforce", "shadow", "log_only"]

_RULE = re.compile(r"[a-z][a-z0-9_.]{1,79}")
_STAGE: dict[Stage, LogStage] = {
    Stage.INPUT: "pre_model",
    Stage.OUTPUT: "post_model",
    Stage.TOOL_OUTPUT: "tool_output",
    Stage.TOOL_CALL: "tool_output",  # no tool_call stage in the table yet; rule tells them apart
}
_ACTION: dict[Outcome, Action] = {
    Outcome.PASS: "log",
    Outcome.REDACT: "mask",
    Outcome.FLAG: "flag",
    Outcome.RETRY: "flag",
    Outcome.APPROVAL: "flag",
    Outcome.HANDOVER: "flag",
    Outcome.BLOCK: "block",
}
_MODE: dict[RailMode, LogMode] = {RailMode.SHADOW: "shadow", RailMode.ENFORCE: "enforce"}
TIER0_VERSION = "v1.0"  # the rule version of ingress masking rows
LOG_ONLY_RAILS = frozenset({"output_safety"})  # answer harm check: log-only in P0


@dataclass(frozen=True, slots=True)
class DecisionLogRow:
    at: datetime
    request_id: str
    stage: LogStage
    rule: str
    action: Action
    mode: LogMode
    score: float | None
    rule_version: str


def to_log_row(record: DecisionRecord) -> DecisionLogRow:
    """The table row for a rail decision. Raises ``ValueError`` for a rule id the table rejects
    or an OFF mode (rails that are off never record)."""
    if not _RULE.fullmatch(record.rail) or record.mode not in _MODE:
        raise ValueError(f"decision not loggable: {record.rail!r} in mode {record.mode}")
    log_only = record.mode is RailMode.SHADOW and record.rail in LOG_ONLY_RAILS
    mode: LogMode = "log_only" if log_only else _MODE[record.mode]
    score = None if record.score is None else min(max(record.score, 0.0), 1.0)
    return DecisionLogRow(
        record.at,
        record.request_id,
        _STAGE[record.stage],
        record.rail,
        _ACTION[record.outcome],
        mode,
        score,
        record.rule_version[:60],
    )


def ingress_rows(report: MaskReport, request_id: str, at: datetime) -> list[DecisionLogRow]:
    """One ``mask`` row per identifier kind masked at ingress (CH-33); counts are not stored."""
    kinds: list[IdentifierKind] = sorted(report.counts)
    return [
        DecisionLogRow(
            at, request_id, "ingress", f"tier0.{k}", "mask", "enforce", None, TIER0_VERSION
        )
        for k in kinds
    ]
