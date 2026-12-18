# 0021. General chat is answered, not refused

- Status: Accepted
- Date: 2026-12-18
- Owner: Weave (Madhan)
- Reviewers: Shield + Proof (Kartick), Converse (Ajith), leads

## Context

Plan 03 §4.4 step 4 has Weave sort every question into a lane: policy, draft, chit-chat or
out-of-scope. The P0 code refused chit-chat and out-of-scope with `out_of_scope` before retrieval.
On Spark A, staff who opened the chat and typed "hi" or "good morning" got three refusals in a
row, which reads as a broken product. The lead decided on 2026-12-18 that general chat works,
with no refusal.

I-4 is about the utility's own rules: "every policy or regulation answer cites a verified quote;
otherwise it is a typed refusal". A greeting or a general question is not such an answer.

## Decision

The chit-chat and out-of-scope lanes get a plain reply from the `reason` model through Conduit
(`GeneralResponder`, `GatewayGeneralResponder`). Nothing is retrieved, no sources are shown and no
citations are emitted; the reply streams as `text.delta` and completes `answered`, and audit
records it as answered with zero quotes. The system prompt forbids stating the utility's own
rules, tariffs, circulars, procedures, figures or personal details, and tells the model to ask
for such questions to be put as questions about the documents. The policy and draft lanes are
unchanged: retrieval, sufficiency, verified quotes, or a typed refusal (I-4). An empty reply, or
`WeavePorts.general` left unset, still refuses `out_of_scope`.

## Alternatives considered

| Option | Why not |
|---|---|
| Keep refusing, reword the UI message | The lead wants general chat to work, not a nicer refusal |
| Fixed canned greeting, no model | Covers "hi", not general questions; still refuses everything else |
| Answer every lane from the model, policy included | Breaks I-4: an ungrounded answer about a rule or tariff |
| Route general questions through retrieval as well | Wastes the retrieval budget and invites quoting unrelated chunks |

## Switch trigger

Revisit if Proof's eval shows the lane classifier sending policy questions to chit-chat or
out-of-scope (an ungrounded reply where a cited answer or a refusal was due) above 1 % of the
policy set, or if a general reply states a utility rule or figure in review.

## Consequences

- Staff can greet the assistant and ask general questions; replies carry no citations.
- The lane classifier is now on the safety path: a policy question misrouted to chit-chat gets an
  ungrounded reply instead of a refusal. The prompt guards against stating rules; Proof must add
  misrouted-policy cases to its eval set.
- Each general reply costs one `reason` call, metered by Conduit like any other.
