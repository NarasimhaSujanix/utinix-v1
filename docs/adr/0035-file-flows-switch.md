# 0035. Two file flows behind one switch: `normal` (kept) and `lens` (read into the chat)

- Status: Proposed
- Date: 2026-12-28
- Owner: Vault (Indra)
- Reviewers: Weave (Madhan), Lens (Narasimha), Shield (Kartick), Bedrock (Lourdu Raju)

## Context

Chat attachments (CH-03/04/08) are P1 in plan 03 but were built in P0 without a flag (#455).
On `main`, an upload is stored and virus-scanned (ADR 0014), and the Lens Chat lane can read a
file (`lens.api.read_attachment`), but nothing connects the two: no worker reads chat files,
and chunks have nowhere durable to go. The 23 Dec review found the earlier attempt kept chunks
in memory (#464), ran worker SQL as the API login (#463), stored unmasked headings (#465) and let
a user's file pass for policy (#466). MD's review (28 Dec) asked that both ways be ready, with
the response and search speed measured, and that the `.env` say which way a server runs.

## Decision

One setting picks the flow and one picks the store, both in `.env`, both checked at start-up
and shown in Pulse (`utinix_file_flow_info`):

- `UTINIX_OBJECT_STORE=seaweedfs|local` (unset: the old rule, SeaweedFS when
  `UTINIX_S3_ENDPOINT` is set).
- `UTINIX_FILE_FLOW=normal|lens`, default `normal`, which is option B of #455 (flag off).
  `normal`: files are stored and scanned only. `lens`: the Lens worker also reads each attached
  file, ahead of each knowledge job, into `conversation.attachment_chunk` (migration 0027), and
  the answer's retriever searches the chat's own files beside the collections.

Isolation is in SQL (I-5): the API searches through a SECURITY INVOKER function under the
caller's row-level security; the worker writes only through SECURITY DEFINER functions that
check its claim, and never sees a filename or user. Lens masks text and headings (I-6). A
passage from a chat file is titled "Your uploaded file: <name>", and the answer prompt says it
is not one of the utility's documents (#466).

Policy answers never use chat files (I-4): the quote verifier proves that a quote is in its
source, not that the source is the utility's, so a doctored "tariff order" would pass. Two
checks hold this: the retriever never searches chat files in the policy lane, and Weave drops
any passage marked `source="user_file"` from policy evidence whatever a retriever returns
(`fsm._search`). A policy question is answered from the utility's documents or refused.

Where a chat file is used, it is cited as the user's own file, never as the utility's:

- general questions (`out_of_scope`): after the policy guard finds nothing, Weave tries the
  chat's files only; if they answer the question, it is a grounded answer with verified quotes,
  otherwise general chat as before;
- drafts: the utility's documents and the chat's files together.

Such a citation carries `source: "user_file"` on the SSE `citation` event (an optional field;
absent means a document), the chat shows it as "Your uploaded file", and a reopened chat titles
it "Your uploaded file: <name>". An `info` notice before the answer says that it comes from a
file the user attached, not from the utility's documents.

Removing a file or a chat deletes the passages and embeddings read from it in the same
transaction, by triggers in migration 0027.

Every stage is timed: answer first text and
total, search by stage, store put/get by store, chat file read and attach-to-usable
(Grafana "Utinix / Speed", alerts `SearchSlow` and `ChatFilesNotRead`).

## Alternatives considered

| Option | Why not |
|---|---|
| Chunks in memory (#302) | Lost on restart, not shared between processes, no SQL owner check (#464) |
| Read inline in the upload request | Worker-only SQL as the API login (#463); a 60 s read holds the request |
| A separate chat-file worker service | A second set of parser sandboxes and OCR on one Spark; the Lens worker already has them |
| Mix chat files into `knowledge.chunk` | That table is per-audience policy content; a user's file would need a fake audience |
| Always on (re-phase to P0, #455 option A) | Needs the lead's ruling; the switch lets either ruling ship |

## Switch trigger

Turn `lens` on for a deployment once #455 is ruled for it (the leak probe
`tests/leak/test_chat_file_leaks.py` covers chat files).
Revisit the shared worker when chat files wait more than 60 s at p95
(`utinix_chat_file_ready_seconds`) or knowledge jobs are delayed by them.

## Consequences

- Easier: one place says how a server handles files; speed is visible per stage and per store.
- Harder: three processes must agree on two values (each logs them; the dashboard shows them).
- To verify: the golden set is re-run because the answer
  prompt gained one sentence about uploaded files. With `normal` (the default) no answer path
  changes: Weave tries chat files only when the server reads them (`WeavePorts.user_files`).

## Amendment (2026-12-30): answering about "this file"

Production answers in chats with a ready file came back with no citations: "summarise this"
can be routed to `chit_chat`, which never tried the files, and "explain this" ranks below the
sufficiency threshold against every passage, so it falls to general chat. The threshold rule
above ("if they answer the question ... otherwise general chat") is replaced:

- In a chat with at least one ready file, a `chit_chat` or `out_of_scope` question takes the
  user-file path (after the policy guard, which is unchanged). It is answered from the file
  only, cited as `source: "user_file"` with the notice, exactly as before.
- No reranker threshold applies on that path. When the chat's ready files hold at most 12
  chunks together (`CHAT_FILE_WHOLE_K`), every chunk goes to the model in document order;
  otherwise the best search matches do. Weave asks through `WeavePorts.user_files`, backed by
  `ChatFileStore.outline`, which reads as the owner under row-level security (I-5).
- The quote verifier still decides (I-4): a failed verify regenerates once, then refuses
  `not_found`. Without a ready file nothing changes.
- `chit_chat` never ends in a refusal: if the file answer is refused (by the model, or after a
  second failed verify), general chat replies as it would without the file, behind Shield's
  output rails.
- Policy answers still never use chat files.

## Amendment (2026-12-30, lead decision): follow-ups about the chat's file

A follow-up about an attached file ("what rating does it ask for?", "what is the price?") is
often classified `policy`, because a tender's terms read like a utility rule, or `draft`. The
utility's documents have nothing about the file, so it was refused `not_found` before any
generation, although the first question about the same file was answered. The rule "a policy
question is answered from the utility's documents or refused" is amended, in a chat with at
least one ready file (`WeavePorts.user_files`):

- **Policy:** the normal policy path runs first. If knowledge retrieval is sufficient (after
  the reworded search), the answer comes from the utility's documents exactly as before, and
  the chat's files are never asked for or mixed into policy evidence. If it is not sufficient,
  Weave does not refuse yet: it takes the user-file path above (the whole file when the chat's
  ready files hold at most `CHAT_FILE_WHOLE_K` chunks, else the best matches with no
  threshold, searched with the standalone follow-up). The answer is generated with the
  file-only prompt, from the user's file only, every citation is `source: "user_file"`, and
  the `info` notice says it comes from the user's file, not the utility's documents.
- **Draft:** when the combined retrieval is not sufficient, the same user-file path is taken
  instead of refusing.
- The quote verifier still decides (I-4): a failed verify regenerates once, then refuses
  `not_found`. A user file is never cited as the utility's rule.
- Without a ready file nothing changes.
- Pulse counts each fallback taken in `utinix_user_file_fallbacks{lane}` (`policy`, `draft`),
  with no content (I-1).

The doctored "tariff order" risk above is unchanged in kind: such a file can now back an
answer to a policy-shaped question, but only as the user's own file, labelled so before the
answer and on every citation, never as a verified quote of the utility's documents.
