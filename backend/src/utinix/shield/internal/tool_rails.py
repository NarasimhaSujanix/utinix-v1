"""Tool permission and approval: a tool call runs only within the user's rights, and a write
runs only after approval that covers every record it touches (I-8). Tools that could touch
OT / SCADA or disconnect supply are refused outright (I-7). Deterministic, so it enforces from
day one and fails closed.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from utinix.shield.ports import Outcome, RailMode, RailResult, ToolCall

# Matched against the normalised name (see `_normalise`): lower case, camelCase split with
# "_", so "ADMS.openSwitch" is checked as "adms.open_switch". `(?<![a-z])` and `(?![a-z])`
# mark word edges; "_", ".", "-" and digits count as edges, unlike `\b`, which treats "_" as a
# letter and so missed "open_switch" (#508). The rail fails closed: a false refusal of a
# harmless tool is the accepted cost (for example "travel.trip_claim" or a document store named
# "dms"), because I-7 has no exception. "ot" keeps the old `\b` edge, so it still needs a
# start or "." before it and an "hr_ot_hours" (overtime) tool is not refused. "switching",
# "disconnect" and "reconnect" match anywhere, as in v1.0, so "grid.autoswitching" is refused.
FORBIDDEN_TOOLS = re.compile(
    r"scada|switching|disconnect|reconnect|load[_\-]?shed|breaker|remote[_\-]?(?:off|cut)"
    r"|(?<![a-z0-9_])ot[_\-.]"
    r"|(?<![a-z])(?:switch|feeder|isolat|historian|recloser|modbus|dnp3)"
    r"|(?<![a-z])(?:a?dms|rtus?|plc|trip(?:s|ped|ping)?)(?![a-z])"
    r"|(?<![a-z])iec[_\-]?(?:104|61850|60870)",
)
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def _normalise(tool: str) -> str:
    """NFKC folds full-width and compatibility letters to ASCII, then camelCase becomes
    snake_case ("ADMSOpenSwitch" -> "adms_open_switch"), then lower case."""
    return _CAMEL.sub("_", unicodedata.normalize("NFKC", tool)).lower()


def is_forbidden_tool(tool: str) -> bool:
    """True when a tool name could reach OT, SCADA or supply switching (I-7).

    Checked twice: with camelCase split ("ADMS.openSwitch" -> "adms.open_switch") and without
    ("meter.disConnect" -> "meter.disconnect"), since the split can cut a word in two."""
    folded = unicodedata.normalize("NFKC", tool).lower()
    return any(FORBIDDEN_TOOLS.search(name) for name in (_normalise(tool), folded))


@dataclass(frozen=True, slots=True)
class ToolPermissionRail:
    name: str = "tool_permission"
    version: str = "v1.1"
    default_mode: RailMode = RailMode.ENFORCE
    fail_closed: bool = True

    async def check(self, request: ToolCall) -> RailResult:
        def result(outcome: Outcome, reason: str) -> RailResult:
            return RailResult(self.name, self.version, outcome, reason)

        if is_forbidden_tool(request.tool):
            return result(Outcome.BLOCK, "forbidden_tool")
        if request.tool not in request.granted_tools:
            return result(Outcome.BLOCK, "beyond_rights")
        if not request.writes:
            return result(Outcome.PASS, "read_allowed")
        if request.approval_id is None:
            return result(Outcome.APPROVAL, "write_needs_approval")
        if request.items > request.approved_items:
            return result(Outcome.APPROVAL, "bulk_not_covered")
        return result(Outcome.PASS, "write_approved")
