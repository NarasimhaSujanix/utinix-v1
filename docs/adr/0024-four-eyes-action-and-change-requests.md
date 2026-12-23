# 0024. Four-eyes ActionRequest and ChangeRequest services

- Status: Proposed
- Date: 2026-12-23
- Deciders: Weave (Madhan), Lead (Raju), Shield (Karthick), Vault (Indra)
- Related invariants: I-1 (no PII in logs), I-8 (approved ActionRequest for writes), I-9 (four-eyes ChangeRequest for policy), I-11 (CERT-In audit retention)
- Related issues: #326, #229, #230, #231, #233
- Related ADRs: 0018 (Weave event contract)

## Context

Phase 3 of the admin Weave backend (#229) covers 92 endpoints across Agents (#230, 28), Assistants (#231, 33) and Workflows (#233, 31). Roughly half are writes. **Every write of record is either:**

- an **ActionRequest** (I-8): a write proposed by one person and approved by another before it runs — publish an assistant, enable a tool, register a connector;
- a **ChangeRequest** (I-9): a four-eyes change to a policy value — role-level required for a route, rate-limit for a gateway lane, kill-switch cooldown.

There is no shared implementation today. If each child PR builds its own, the approver-separation rule (approver must not be the requester) will be inlined in 40+ places. One of those will skip it. Audit codes will drift. A future revision of the invariant has to walk 40+ callers instead of one service.

## Decision

Build one service, called from every Agents/Assistants/Workflows write endpoint.

### Shape

```
weave.approvals.request_action(requester_hmac, action, target, payload) -> ActionRequest
weave.approvals.approve_action(request_id, approver_hmac)               -> ActionApproval
weave.approvals.request_change(requester_hmac, scope, before, after)    -> ChangeRequest
weave.approvals.approve_change(request_id, approver_hmac)               -> ChangeApproval
```

- All identity is `actor_hmac` — Keystone's URL-safe HMAC over the user id (ADR 0018). The raw user id never enters `utinix_audit` or the request row (I-1).
- `payload`, `before`, `after` are code-only (ids, enum values, integers). No names, no text. The service refuses on any key whose value is not JSON-serialisable to one of (str short id, int, bool, None, list of these, dict of these). This is a boundary check — the admin API serialises to this shape before calling.
- One `utinix_audit` row is written per approve, by the service — no caller writes directly.

### Separation of duties

The rule — **approver_hmac ≠ requester_hmac** — is enforced in two places:

1. The **service** raises `ApproverIsRequesterError` *before* the storage write, so a buggy adapter cannot land a self-approved request.
2. The **fake** store raises the same error from `approve()`, so a unit test cannot fake its way past the rule by swapping the service for a stub.

Both layers are needed: separation is a security invariant, not a defensive-coding nicety, and the audit row must never carry equal `requester_hmac` and `approver_hmac`.

### Audit

One `utinix_audit` row per approve, via a dedicated `ApprovalAuditSink` port (separate from the chat `AuditSink` in `weave/ports.py` — chat audit rows and approval audit rows have different keys and life-cycles). The row carries codes only: request id, action or scope, target, both HMACs, timestamp. No payload text. Retention: 180 days (I-11).

### Not in this ADR

Two open questions are deferred, with proposals:

1. **One approver pool per org, or per department?** Proposal: one pool with `permissions` gating approval of specific `action` codes (admin console shows only what the session's permissions allow). Revisit if a large enterprise asks for departmental separation.
2. **`ChangeRequest` revert window?** Proposal: configurable per `scope` via policy, default 10 minutes, matching POL-AG-07 for the kill-switch. The approve path writes the new value and the revert-token in one transaction.

A follow-up ADR covers each when a caller needs the answer.

## Consequences

**Good**

- One place to enforce the separation rule, one audit shape, one row-key format in `utinix_audit`.
- Each child PR (#230 / #231 / #233) becomes a thin route layer calling `approvals.request_action(...)` and `approvals.approve_action(...)`.
- A later invariant change (say, two approvers for the highest-risk actions, or a cooldown) is a service edit, not a sweep.

**Trade-offs**

- The service couples Weave to a new persistence port, increasing Vault's surface area (`ActionRequestStore`, `ChangeRequestStore` tables + migration).
- The `payload`/`before`/`after` codes-only check is a hard boundary: callers whose write genuinely needs a text field (say, a renamed label) must pass a code the audit log can resolve later, not the text itself.

**Reversible**

- Switching the fake to a different persistence port (if Postgres is replaced by another database) is a port-local change.
- The audit row shape can evolve by versioning the row: `utinix_audit.code` includes a version suffix, as with existing audit codes.

## Alternatives rejected

### Inline the pattern in every child PR

Covered above: 40+ sites, drift inevitable, audit mapping forks.

### Use Shield's ActionRequest shape directly

Shield's `ActionRequest` (`shield/ports.py:299`) is scoped to **Shield's approval flow for tool calls** — a model proposes a tool invocation, Shield asks for sign-off. It is bound to `assistant_id` and lives inside the chat FSM's loop. The admin console's writes are not tool calls; forcing them through Shield's shape adds a dependency Weave would then owe back to Shield and confuses two different audit trails.

### Reuse `AuditSink` directly

`AuditSink` (`weave/ports.py:178`) is per-chat-answer: `record_started` / `record_answered` / `record_refused` with a `message_id`. Approvals have no message id; they have a `request_id`. Adding non-chat methods to a chat port muddles both.

## Links

- Playbook: `docs/playbook/madhan-weave-playbook.md` Stage 5E Phase 0
- Epic: #229
- Phase 3 children: #230 (Agents), #231 (Assistants), #233 (Workflows)
- AGENTS.md: I-1, I-8, I-9, I-11
