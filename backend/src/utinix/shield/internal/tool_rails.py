"""Tool permission and approval: a tool call runs only within the user's rights, and a write
runs only after approval that covers every record it touches (I-8). Tools that could touch
OT / SCADA or disconnect supply are refused outright (I-7). Deterministic, so it enforces from
day one and fails closed.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from utinix.shield.ports import Outcome, RailMode, RailResult, ToolCall

FORBIDDEN_TOOLS = re.compile(
    r"scada|\bot[_\-.]|disconnect|reconnect|load[_\-]?shed|breaker|switching|remote[_\-]?(off|cut)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class ToolPermissionRail:
    name: str = "tool_permission"
    version: str = "v1.0"
    default_mode: RailMode = RailMode.ENFORCE
    fail_closed: bool = True

    async def check(self, request: ToolCall) -> RailResult:
        def result(outcome: Outcome, reason: str) -> RailResult:
            return RailResult(self.name, self.version, outcome, reason)

        if FORBIDDEN_TOOLS.search(request.tool):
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
