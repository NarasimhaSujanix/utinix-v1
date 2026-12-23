"""The connector tool-call gate: allow / ask / deny, fail-closed (issue #170, ADR 0021).

For each tool call Conduit checks, in order: the per-tool policy, then the connection: that it
belongs to the call's connector (so one connector's policy never admits another's connection),
that it is the caller's own or shared by the organisation (an admin can see a colleague's
personal connection but must never act with its token, I-2), and its live state (connected,
and the token epoch the plan was authorized under). Any lookup failure denies. Conduit decides
only; Relay performs the outbound call once the decision is `allow`.

Owner: Conduit (Dasharatha).
"""

from __future__ import annotations

import logging

from utinix.conduit.ports import (
    ConnectionCaller,
    ConnectionInfo,
    ConnectionLookup,
    ToolCall,
    ToolDecision,
    ToolDenyReason,
    ToolGateResult,
    ToolPolicy,
    ToolPolicyLookup,
)

TOOL_GATE_FAILED_EVENT = "conduit.tool_gate_failed"

logger = logging.getLogger(__name__)


def _deny(reason: ToolDenyReason, epoch: int | None = None) -> ToolGateResult:
    return ToolGateResult(decision="deny", reason=reason, epoch=epoch)


def _unusable(
    caller: ConnectionCaller, call: ToolCall, info: ConnectionInfo
) -> ToolGateResult | None:
    """Why this caller may not use this connection for this call, or None if it may."""
    if info.connector_id != call.connector_id:
        return _deny("connection_mismatch")  # #451: the policy was read for another connector
    if info.owner_user_id is not None and info.owner_user_id != caller.user_id:
        return _deny("not_found")  # #451: a colleague's personal connection; reveal nothing
    if info.status == "revoked":
        return _deny("revoked", info.token_epoch)
    if info.status != "connected":
        return _deny("not_connected", info.token_epoch)
    if call.epoch is not None and call.epoch != info.token_epoch:
        return _deny("epoch_stale", info.token_epoch)  # revoked/reconnected since
    return None


class ToolGate:
    """Admission for connector tool calls. Reads policy and connection state; never calls out."""

    def __init__(self, policy: ToolPolicyLookup, connections: ConnectionLookup) -> None:
        self._policy = policy
        self._connections = connections

    async def check(self, caller: ConnectionCaller, call: ToolCall) -> ToolGateResult:
        verdict = await self._policy_verdict(caller, call)
        if isinstance(verdict, ToolGateResult):
            return verdict  # blocked or unreadable policy
        return await self._connection_verdict(caller, call, verdict)

    async def _policy_verdict(
        self, caller: ConnectionCaller, call: ToolCall
    ) -> ToolGateResult | ToolPolicy:
        """A deny result, or the effective policy (`always`/`ask`) to apply once the connection
        is checked. An unreadable or unknown policy denies (fail closed)."""
        try:
            policy = await self._policy.policy(caller, call.connector_id, call.tool)
        except Exception as exc:
            logger.exception(TOOL_GATE_FAILED_EVENT, extra={"error.type": type(exc).__name__})
            return _deny("policy_unavailable")
        if policy is None:
            return _deny("policy_unavailable")
        if policy == "blockedByAdmin":
            return _deny("blocked_by_admin")
        if policy == "blocked":
            return _deny("blocked")
        return policy

    async def _connection_verdict(
        self, caller: ConnectionCaller, call: ToolCall, policy: ToolPolicy
    ) -> ToolGateResult:
        """Check the connection is the call's and the caller's to use, live and at the current
        epoch, then apply the policy."""
        try:
            info = await self._connections.get(caller, call.connection_id)
        except Exception as exc:
            logger.exception(TOOL_GATE_FAILED_EVENT, extra={"error.type": type(exc).__name__})
            return _deny("unavailable")
        if info is None:
            return _deny("not_found")
        denial = _unusable(caller, call, info)
        if denial is not None:
            return denial
        decision: ToolDecision = "ask" if policy == "ask" else "allow"
        return ToolGateResult(decision=decision, reason=None, epoch=info.token_epoch)
