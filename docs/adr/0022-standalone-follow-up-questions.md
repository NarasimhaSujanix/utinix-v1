# 0022. Follow-ups are made standalone before routing and retrieval

- Status: Accepted
- Date: 2026-12-18
- Owner: Weave (Madhan)
- Reviewers: Shield + Proof (Kartick), leads

## Context

Since #197 the Generator gets the chat's earlier answered turns. Everything before it still saw
only the new message. On Spark A, after a cited answer on maternity leave, "How long is it for
the third child?" and "What was my previous question?" were routed to chit-chat and answered
"I don't have access to your previous questions". The lane classifier had no way to tell that
"it" meant maternity leave, retrieval had nothing to search for, and the general reply had no
history. The lead decided on 2026-12-18 that the chat must remember the conversation.

## Decision

When a chat has earlier answered turns, Weave first asks a `QueryRewriter` to turn the new
message into a question that stands on its own. The `swift` alias gets the chat as a
transcript and returns `{"question": ...}` (`GatewayQueryRewriter`). The rewritten question is
what the lane classifier routes, what retrieval searches and what the Generator answers; the
Generator also keeps the history. The general reply (ADR 0021) gets the message as typed plus
the history, so "What was my previous question?" is answered from the chat.

- The first message of a chat is never rewritten: no extra model call.
- The rewrite is masked again by Shield (I-6) and capped at 500 characters.
- An unreadable or empty rewrite leaves the message as typed, like an unparsed lane.
- A rewriter that fails ends the answer with an `error` event; it is not skipped silently.
- The user's message is stored as typed. The rewrite is not stored or logged (I-1).

I-4 is unchanged: a rewritten question only decides where to look. The answer still cites
quotes verified against the retrieved chunks, or is a typed refusal.

## Alternatives considered

| Option | Why not |
|---|---|
| Give the classifier and retriever the raw history | The classifier and embeddings work on one question; a long transcript dilutes both |
| Search with the last question and the new one concatenated | Drags the old topic into a changed subject; no help for "my previous question" |
| Let the `reason` model rewrite | Slower and costlier for a one-line task `swift` handles |
| Keep follow-ups unsupported | The lead wants the conversation remembered |

## Switch trigger

Revisit if Proof's eval shows rewrites changing a standalone question's meaning (a different
topic, an added fact) above 1 % of the follow-up set, or if the extra `swift` call pushes the
time to first token past the p95 budget.

## Consequences

- Follow-ups and questions about the chat itself work; first questions cost nothing more.
- Each follow-up costs one `swift` call before routing, metered by Conduit.
- The rewriter is on the path that picks evidence. A bad rewrite can only find the wrong
  evidence, which verification refuses; Proof must add follow-up cases to its eval set.
