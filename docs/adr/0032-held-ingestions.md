# 0032. Held ingestions: a draft version an owner accepts or rejects

- Status: Proposed
- Date: 2026-12-24
- Owner: Lens (Narasimha) + Vault (Indra)
- Reviewers: leads, Keystone, Converse admin

## Context

In the Knowledge lane (KN-06) Lens reads a scanned table twice: with the vision model, which
gives the table its structure, and with line OCR, which is the better reader of digits. It then
compares the numbers. Until now any mismatch refused the whole document (`low_quality`,
`digit_mismatch`). A tariff order of 60 pages was lost to one doubtful digit on one page, and the
only way forward was to upload it again and hope for a different reading.

The mismatch is a question for a person, not a verdict: an owner who looks at the page can say in
seconds whether the table was read correctly. What the system must guarantee meanwhile is that
nobody is answered from a number that might be wrong (I-4), and that the owner's decision does
not depend on a second OCR run giving the same result as the first.

Forces:

- OCR is the slowest and least repeatable step of ingestion. Two runs over one page can differ.
- The page number and the box of each doubtful table exist only at the end of the OCR ladder.
- Retrieval permissions are enforced in SQL (I-5, ADR 0006). The API has no write grant on
  versions or chunks and must not gain one.
- Findings, logs and audit rows must not carry document text or the numbers themselves (I-1).
  Held chunks are already masked (I-6); there is no unmask path and none is added.

## Decision

A document with a digit mismatch is **held**: it is read to the end, masked, chunked and embedded,
and stored as a **draft version** that search and the dedup check cannot see. A knowledge owner
then **accepts** it, which promotes exactly what was stored without reading anything again, or
**rejects** it, which discards it. Migration `0022_ingestion_held` and `utinix.vault` hold the
rules; Lens and the API only carry them.

- **Storage.** The version, its clauses and its chunks are written with status `draft` (a value
  the schema has had since 0001) and the period they would have. `retrieval.search_chunks()` and
  the content-dedup lookup both ask for `effective`, so a draft is invisible with no change to
  either. The version in force is not touched. The job becomes `held` in the same transaction,
  under the same claim check as a publish: a worker whose claim was reaped writes nothing.
- **Findings.** The job row keeps, per doubtful table, the page, the box and four counts
  (numbers, missing, extra, likely substitutions) plus one flag. `valid_held_findings()` refuses
  any string anywhere in that JSON and bounds it at 500 tables and 128 KiB, so no digit or cell
  can be stored in it. A document with more doubtful tables than that is refused as before.
- **Accept.** `knowledge.accept_held_ingestion(job)`: the draft becomes `effective` and the
  current version of the document is closed at the same instant, exactly as a publish closes it;
  the job becomes `done`. It starts on the requested `effective_from`, or at the moment of
  acceptance when none was requested (it was not in force while it waited).
- **Reject.** `knowledge.reject_held_ingestion(job)`: the draft's chunks and clauses are deleted
  (they were never retrievable, so nothing cites them), the version row stays as a `withdrawn`
  tombstone, and the job becomes `rejected`: terminal, and not in the quarantine list.
- **Who.** Both functions are `SECURITY DEFINER`, owned by a NOLOGIN role
  (`utinix_held_reviewer`) that holds only the columns they change. They take the organisation,
  the user and the roles from the request context, which Vault sets from the verified session
  (I-2), and require `knowledge_owner`. Platform admins and auditors may read the held list and
  the findings (the quarantine list's readers) but not decide.
- **Refusals of accept**, each changing nothing:
  - `not_held`: the job was never held or is already decided. This makes a decision idempotent
    by state, so the two routes need no idempotency key.
  - `version_superseded`: a version of the same document written after the hold is or was in
    force, or the version in force starts no earlier than this one would. An older upload never
    goes over newer content; such a draft can only be rejected. Two held drafts of one document
    are accepted in the order they were held, or only the newer one.
  - `window_ended`: the draft's own last day in force has passed.
  - `self_approval`: the caller is the version's `uploaded_by` (four-eyes, Verity V0012).
- **Audit.** Each decision adds an `ops.outbox` row in the same transaction
  (`audit.ingestion_accepted` or `audit.ingestion_rejected`: job, document and version ids, chunk
  and finding counts, the decider), as approved change requests do (ADR 0013). The job row keeps
  `decision`, `decided_by` and `decided_at`.
- **API.** `GET /admin/v1/ingestions/held`, `GET .../{job_id}/findings`,
  `POST .../{job_id}/accept` and `POST .../{job_id}/reject` (`contracts/openapi/admin.yaml`).
  The two decisions take no body. The held routes always authenticate, also where the other
  ingestion routes are open for local runs on fakes.

## Alternatives considered

| Option | Why not |
|---|---|
| Keep refusing (quarantine) and let the owner re-run the job with the check switched off | The pages and boxes are lost, so the owner does not know where to look. OCR runs again, takes the same minutes, and may read the page differently, so what the owner approved is not what is published. |
| Publish at once and flag the doubtful chunks | A wrong tariff figure would be answered and cited before anyone looked (I-4). |
| Keep the held chunks in a separate table or in object storage | Accept would have to copy rows or re-embed, and the audience, validity and supersession rules would need a second implementation. The `draft` status is already filtered out everywhere it matters. |
| Let the API update version and chunk rows directly under RLS | Gives `utinix_api` write access to what retrieval reads, against ADR 0006. A definer function grants two narrow operations instead. |
| Let Lens's worker perform the promotion on a second job | The decision is a person's, made in the API with a session. A worker has no user, so the decider would have to travel in a job row, which I-2 forbids. |
| Hold only the doubtful pages and publish the rest | A document with a page missing reads as complete. A tariff schedule without its table is worse than no schedule. |

## Switch trigger

Revisit if more than one held document in five is rejected over a month (the check is then too
strict or the readers too weak, and holding only moves the work), or if held documents wait more
than two working days on median (owners need a notification or a second decider role).

## Consequences

- A doubtful table costs an owner a look, not a re-upload. Accepting is instant and publishes
  exactly the reading that was checked.
- `knowledge.ingestion_job` has two more states. `rejected` is not a state Lens or the contract
  knows: the API reports a rejected job as `quarantined` with its `low_quality` reason, and
  `getIngestionFindings` carries `decision: rejected`. A `rejected` state in Lens and in the
  contract would be cleaner and is left for the admin page work.
- Four-eyes is in the schema but not yet in force: nothing records who started an ingestion
  (`ingestion_job.created_by` is never filled), so `uploaded_by` is empty and any knowledge owner
  of the organisation may accept, including the one who uploaded. The day the API fills
  `created_by`, the hold copies it to the version and `self_approval` applies with no further
  change.
- A draft waits for ever: there is no expiry and no notification. Uploading the same file again
  while one is held creates a second draft. Uploading a corrected file publishes at once and
  leaves the held one to be rejected.
- The audit row is in the outbox; the relay that copies outbox rows to `utinix_audit` is not
  built yet (as for change requests).
- Downgrading 0022 turns held and rejected jobs back into quarantined refusals and removes their
  drafts.

Left to do:

- The admin page: the held list, the findings on each page, accept and reject buttons. The API
  client functions exist in `web/admin/src/api/live/ingestions.ts`; nothing calls them yet.
- Showing the page image with the box drawn on it, so the owner does not need the source file
  open beside the console. It needs a route that renders one page of a stored object for an
  owner; the picture is document content and must never be cached or logged.
