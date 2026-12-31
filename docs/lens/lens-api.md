# Lens API for the Employee and Admin apps

For the people building the screens. It covers adding documents to Knowledge, following them until they
can be searched, deciding on held files, Read Quality, files in a chat, and the employee's view of
Knowledge. The contracts are the source of truth:
[`admin.yaml`](../../contracts/openapi/admin.yaml) and [`chat.yaml`](../../contracts/openapi/chat.yaml).

## The routes

Owner is the role `knowledge_owner`, admin is `platform_admin`, auditor is `auditor`.

### Admin console

| Method and path | Who | What comes back |
|---|---|---|
| `GET /admin/v1/collections` | owner, admin, auditor | `items`, `total`, `stats`. Use it to fill a collection picker |
| `POST /admin/v1/collections` | owner, admin | 201, the new collection's row |
| `GET /admin/v1/collections/wizard` | owner, admin, auditor | What the New collection wizard may offer |
| `GET /admin/v1/collections/{id}` | owner, admin, auditor | Its settings, and up to 500 files with their status |
| `POST /admin/v1/uploads` | owner, admin | 201, an `object_ref` for the stored file |
| `POST /admin/v1/ingestions` | owner, admin | 202, a `job_id`. Lens reads the file into a collection |
| `GET /admin/v1/ingestions/{job_id}` | owner, admin, auditor | Progress of one file |
| `GET /admin/v1/ingestions/quarantine` | owner, admin, auditor | `items`: files that were refused, with the reason |
| `GET /admin/v1/ingestions/held` | owner, admin, auditor | `items`: files waiting for a decision |
| `GET /admin/v1/ingestions/{job_id}/findings` | owner, admin, auditor | The doubtful tables: page, place, counts |
| `POST /admin/v1/ingestions/{job_id}/accept` | owner, not who added the file | 200, the job, now `succeeded` |
| `POST /admin/v1/ingestions/{job_id}/reject` | owner | 200, the job, now `quarantined` |
| `GET /admin/v1/read-quality/collections` | owner, admin, auditor | `items`: Read Quality of each collection |
| `GET /admin/v1/read-quality/collections/{id}` | owner, admin, auditor | `items`: each file, its Read Quality, the pages to check |
| `POST /admin/v1/read-quality/jobs/{job_id}/accept` | owner, admin | 204. "I checked it, it is fine" |
| `POST /admin/v1/read-quality/jobs/{job_id}/reread` | owner, admin | 202, a new `job_id` |

The two lists of jobs take `limit`, 1 to 200, 50 when absent. Accept, reject and re-read have no body.

### Employee app

| Method and path | Who | What comes back |
|---|---|---|
| `GET /api/v1/knowledge` | anyone signed in | `items`: the collections this person may read |
| `GET /api/v1/knowledge/{id}` | who may read it | One collection, with its files in `docs` |
| `GET /api/v1/knowledge/{id}/docs` | who may read it | `items`: only those files |
| `POST /api/v1/knowledge/{id}/docs:suggest` | who may read it | 202, the file, now waiting for an owner |
| `GET /api/v1/knowledge/{id}/review/{did}/content` | owner, or who sent it | The waiting file, as a download |
| `POST /api/v1/knowledge/{id}/review/{did}` | owner, not who sent it | 200, `{ "outcome": "approved" }` or `"rejected"` |
| `POST /api/v1/uploads` | anyone signed in | 201, a `fileId` for the stored file |
| `POST /api/v1/chats/{chat_id}/attachments` | the chat's owner, own upload | 201, the file. Lens reads it into the chat |
| `GET /api/v1/chats/{chat_id}/attachments` | the chat's owner | `items` and `flow`: how far each file is read |
| `DELETE /api/v1/chats/{chat_id}/attachments/{attachment_id}` | the chat's owner | 204. Answers stop using the file |

## Every request

- Same origin as the page, with the session cookie. Never send who is asking: the server takes the user,
  organisation and groups from the session.
- `POST` and `DELETE` also need the header `X-CSRF-Token`, with the value of the `__Host-utinix_csrf` cookie.
- An error is `application/problem+json`: `{ type, title, status, detail, code }`. Decide on `code`, not
  on the status or the text. `detail` can be absent: the chat file routes send only `title`.

| Status | `code` | Meaning |
|---|---|---|
| 401 | `unauthenticated` | Not signed in, or the session ended |
| 403 | `forbidden` | The person's role does not allow it |
| 403 | `csrf_failed`, `origin_not_allowed` | The token is missing or wrong, or the page is another site's |
| 422 | `validation_failed` | A field is missing or wrong. `detail` names it |
| 500 | `internal_error` | Try later. `POST /admin/v1/ingestions` also answers this when the database is down |
| 503 | ends in `_unavailable` | A service is down or not set up. Try later |

## Adding a document (Admin)

**1. Store the file.** `multipart/form-data` with exactly one part, named `file`, at most 200 MB.

```http
POST /admin/v1/uploads                                                        201
{ "object_ref": "01a2c2b9-…", "name": "leave-rules.pdf", "media_type": "application/pdf", "size_bytes": 48211 }
```

Show `name` from the answer, not the local one: Aadhaar, phone and consumer numbers in it are masked.
The same bytes give the same `object_ref`.

**2. Start reading it.** `Idempotency-Key` is required, 8 to 255 characters. Make one per file and send
the same one, with the same body, on a retry: it gives the same job.

```http
POST /admin/v1/ingestions                                                     202
Idempotency-Key: 6f1c0f0e-…
{ "collection_id": "2ecef1b8-…", "object_ref": "01a2c2b9-…", "filename": "leave-rules.pdf" }

{ "job_id": "01a2c2ba-…", "state": "pending" }
```

- Always send `filename`, with the `name` from step 1. The collection's rules check it, and a file with
  the same name in the same collection becomes the next version of that document.
- Optional: `effective_from` and `effective_to` (`YYYY-MM-DD`; the last day is included), and
  `doc_family_id` to make it a new version of a known document. Any other field is refused.
- The collection's own rules are checked here, before a job exists. See the next section.

**3. Keep the `job_id` and follow it.** Ask `GET /admin/v1/ingestions/{job_id}` every 2 to 3 seconds
until the state is final. No list gives a file's name and its `job_id` together.

```http
GET /admin/v1/ingestions/{job_id}                                             200
{ "job_id": "01a2c2ba-…", "collection_id": "2ecef1b8-…", "state": "failed", "chunk_count": 0,
  "failures": [ { "reason": "dependency_unavailable", "detail_code": "scan_pending", "retryable": true } ] }
```

| `state` | Final | Show |
|---|---|---|
| `pending`, `running` | no | Waiting, Reading |
| `failed` with `detail_code` `scan_pending` | no | **Virus scan.** Normal for a new file, not an error. Checked again every 5 seconds; after 30 minutes it is refused as `scan_timeout` |
| `failed` | no | A service was down. It tries again by itself |
| `succeeded` | yes | Ready. People find it from its first day in force |
| `held` | until decided | Waiting for an owner. See "Held files" |
| `quarantined` | yes | Refused. Show the reason from `failures` |

`failures[]` has `reason`, `retryable`, and sometimes `detail_code` and `pages`. The reasons are listed in
`admin.yaml` (`IngestionFailure`). New ones can appear, so show an unknown one as "Could not be read".

**On the collection page.** `GET /admin/v1/collections/{id}` has one row for each file in `documents`,
with `status` `Live`, `Scheduled`, `Retired`, `Processing`, `Held`, `Quarantined` or `Failed`, and the
reason code in `note`. Two things to know:

- `Failed` here is final: Lens gave up. The same job is `quarantined` in the ingestion routes. A file
  waiting for its virus scan or a retry is `Processing` here and `failed` there.
- `quality`, `tables`, `path` and `addedBy` are always 0 or empty for now. Do not show them.

### The collection's own rules

Set in the New collection wizard, checked by `POST /admin/v1/ingestions` in this order. Show the message
next to the file: nothing was queued, and the other files go on.

| Rule (field in `POST /admin/v1/collections`) | Status, `code` | Meaning |
|---|---|---|
| File types (`fileTypes`) | 415 `collection_file_type` | Judged on the content and on the name's ending |
| Leave out (`exclude`) | 422 `collection_file_excluded` | The name matches a pattern such as `*draft*` |
| Largest file (`maxFileMb`) | 413 `collection_file_too_large` | `detail` gives the limit |
| Keep one copy (`duplicates`) | 409 `collection_duplicate` | The same content is in the collection already |
| "I set it per file" (`effectiveFrom`) | 422 `effective_date_required` | Ask for the date and send `effective_from` |

- With "Upload date", a file sent without a date gets today's date in India. An `effective_from` in the
  request always wins.
- Personal data (`pii`) is always masked. With "Hold for the owner's review", a file in which anything
  was masked is read and then `held`, not refused.
- Take the choices from the wizard route and send its words back as they are. A connector with
  `available: false` is shown disabled.
- Creating answers 409 `collection_name_taken`, or 400 with a code for the field that is wrong. The codes
  are in `admin.yaml` (`createCollection`).

### Held files

A held file is read and stored, but nobody can find it until an owner accepts it.

| `reason`, `detail_code` | Why | `findings` |
|---|---|---|
| `low_quality`, `digit_mismatch` | Two readers saw different numbers in a table | One entry for each table |
| `personal_data`, `personal_data_review` | The collection holds files with personal data | Empty |

- A finding has `page`, `bbox` (left, top, right, bottom, each a part of the page from 0 to 1) and counts.
  It never has the numbers: the owner looks at the page itself.
- Accepting publishes the file as it was read. Rejecting removes what was read. Both are final.
- An admin who is not an owner cannot decide. Whoever added the file may reject it, but not accept it.

| Status, `code` | Show |
|---|---|
| 403 `self_approval` | You added this file, so another owner must accept it |
| 409 `not_held` | Already decided. Load the list again |
| 409 `version_superseded` | A newer version is in force. This one can only be rejected |
| 409 `window_ended` | Its period in force is over. It can only be rejected |

### Errors when adding

| Call | Status, `code` | Meaning |
|---|---|---|
| upload | 400 `invalid_form` | Not a form with one part named `file` |
| upload | 408 `upload_timeout` | The file did not arrive within 15 minutes |
| upload | 413 `too_large` | Over 200 MB, or it unpacks to too much |
| upload | 415 `type_not_allowed`, `unsupported_type`, `type_mismatch` | Not a type Lens reads, or the name and the content disagree |
| upload | 422 with a reason, such as `corrupt`, `macros_present`, `archive_not_supported` | Lens would refuse this file |
| upload | 503 `storage_unavailable` | The file store is down |
| ingestion | 400 `idempotency_key_required`, `idempotency_key_malformed` | The header is missing or not 8 to 255 characters |
| ingestion | 409 `idempotency_key_reused` | The same key with another body |
| ingestion | 422 `unknown_reference` | No such collection or file, or the virus scan blocked the file |

## Read Quality

A percentage: pages and pictures read with nothing in doubt, out of all of them. A file without pages
counts as one. **It says how sure the readers were, not how correct the text is**, so do not label it
"accuracy". A one-page scan with any doubt is 0 %. `docs/lens/read-quality.md` explains it.

```http
GET /admin/v1/read-quality/collections/{id}?limit=200                         200
{ "items": [ {
  "job": { "job_id": "…", "collection_id": "…", "state": "succeeded", "chunk_count": 12, "failures": [] },
  "file_name": "leave-rules.pdf", "title": "Leave rules", "version_no": 1, "in_force": true,
  "reading": { "job_id": "…", "kind": "scanned", "pages": 4, "quality": 75, "parts": 4, "clean": 3,
               "tables": 1, "tables_clean": 0, "scripts": ["latin"],
               "concerns": [ { "page": 3, "problem": "table_numbers" } ] } } ] }
```

- `limit` is 1 to 500, 200 when absent. `job` and `file_name` are of the newest file; `reading` is about the
  version people search. When `reading.job_id` is not `job.job_id` they can be two different files: do not
  show `file_name` as the name of what was measured.
- No `reading`: the file has not been measured. Show "Not measured", never 0 %. The same for a collection
  without `quality`.
- `concerns[]` is what to compare with the original. `page` is absent for a picture.
- Send `reading.job_id` to `accept`, and `job.job_id` to `reread`. `accepted_at` appears once accepted.
  Accepting a reading does not publish a held file.
- Follow a re-read with its new `job_id`. Until it is done, and if it fails, people search the old text.
- `reread` answers 409 `document_busy` when a file of this document is waiting, being read or held, and 409
  `version_ended` when what it published is no longer in force.
- A first file with up to one page in five unread is still published, without those pages. They are
  `not_read` or `script_not_read` in `concerns`. When the document already has a published version, a file
  or a re-read with pages missing is refused as `low_quality`, and people keep searching the old version.

| `problem` | Meaning |
|---|---|
| `not_read` | Nothing could be read on the page |
| `script_not_read` | A writing system no reader knows |
| `unsure` | The reader was guessing in places |
| `table_numbers` | Two readers saw different numbers in a table |
| `table_unchecked` | Only one reader saw the table |
| `picture_not_read` | A picture on the page was not read |

## A file in a chat

```http
POST /api/v1/uploads                      201   multipart/form-data, with the file in the part "file"
{ "fileId": "7c1f…", "name": "order.pdf", "size": 48211, "kind": "PDF" }

POST /api/v1/chats/{chat_id}/attachments  201   { "fileId": "7c1f…" }
{ "id": "a90e…", "fileId": "7c1f…", "name": "order.pdf", "kind": "pdf", "size": 48211,
  "status": "pending", "chunks": null, "error": null }

GET /api/v1/chats/{chat_id}/attachments   200   ask again every 2 seconds while one is not finished
{ "flow": "lens", "items": [ { "id": "a90e…", "status": "ready", "chunks": 12, … } ] }
```

- `status` goes `pending` (virus scan, queue), `ingesting`, then `ready`, `failed` or `quarantined`. All
  three are final. Send the question once no file is `pending` or `ingesting`; the chat app waits at most
  2 minutes, then asks without the file.
- The upload takes more than a chat can read: 50 MB, and also Excel, PowerPoint, Markdown, CSV, JSON and
  pictures. Attaching takes only PDF, Word (`.docx`) and plain text, 20 MB a file and 50 MB a chat. More
  than 50 pages fails while it is read.
- `error` is a code. The contract lists the codes (`ChatFile.error`), and
  `web/chat/src/lib/chatFileErrors.ts` has a message for each. Show an unknown code as "could not be read".
- Only that chat's answers use the file. A question about policy is answered from the utility's own
  documents, never from a user's file (I-4, [ADR 0035](../adr/0035-file-flows-switch.md)).
- Files are read only with `UTINIX_FILE_FLOW=lens`, on the API and the Lens worker alike. With `normal`,
  the default, the file is only kept, and `flow` in the list says so.
- With Utinix Files on, the upload is also kept in the person's own files. A second file of the same name
  becomes `order (2).pdf`, so show `name` from the answer.

| Call | Status, `code` | Meaning |
|---|---|---|
| upload | 400 `invalid_request` | No file in the form, or an empty one |
| upload | 413 `file_too_large`, `quota_exceeded` | Over 50 MB, or the person's file space is full |
| upload | 415 `unsupported_type`, `unsupported_media_type` | A type that cannot be read, or not a form |
| upload | 409 `name_taken` | 50 files have this name already |
| upload | 503 `uploads_unavailable`, `storage_unavailable` | Files are not set up, or the store is down |
| attach | 400 `invalid_request` | The chat id or the file id is not valid |
| attach | 404 `file_not_found`, `chat_not_found` | Not this person's file or chat |
| attach | 409 `file_reading_off` | This server keeps files but does not read them |
| attach | 413 `file_too_large`, `chat_files_full` | Over 20 MB, or the chat has its 50 MB |
| attach | 415 `unsupported_type` | Not PDF, Word or plain text |
| attach | 422 `file_blocked` | The virus scan blocked it |
| attach, list, remove | 503 `chat_files_unavailable` | Chat files are not set up |

## Knowledge in the Employee app

```http
GET /api/v1/knowledge                     200
{ "items": [ { "id": "2ecef1b8-…", "name": "HR rules", "owner": { "id": "…", "name": "…" }, "role": "reader",
    "sensitivity": "internal", "count": 11, "updatedAt": "2026-12-30T06:10:00Z", "noAccess": false,
    "editors": [], "sources": [], "usedBy": [], "reviewCount": 0, "mySuggestions": [], "quality": [] } ] }

GET /api/v1/knowledge/{id}                200   the same object, with docs and review
"quality": [85, 50],
"docs": [ { "id": "…", "name": "Leave rules", "status": "live", "pages": 4, "quality": 75, "toCheck": 1,
            "effectiveAt": "2026-04-01T00:00:00Z", "updatedAt": "2026-12-30T06:10:00Z" } ], "review": []
```

- A person sees a collection when one of their groups is in its audience. A role gives nothing extra: an
  admin outside those groups sees it in the console, not here.
- Only files in force today are listed, newest first, at most 500. `count` is all of them. `name` is the
  document's title, not the file's name.
- `role` is `owner` for the collection's named owner, else `reader`.
- `editors`, `sources` and `usedBy` are always empty for now. Hide them. `owner` and `pages` can be absent.
- A file's `quality` is its Read Quality in percent, for everyone who may read it. It is absent when the
  version in force has no reading (a file added before Read Quality): show nothing, not 0. `toCheck` is
  how many places the reader was not sure of that no owner has accepted yet; it is absent when there are
  none, and goes away when an owner accepts the reading in the Admin app. The pages and what was wrong
  with them are not sent here.
- A collection's `quality` adds up the files in `docs`: first the share read cleanly, then the share of
  their tables. With no table there is one number, with no reading none. It is empty in the list of
  collections, which reads no files.
- A collection the person may not read answers 404 `not_found`, exactly like one that does not exist. Do
  not tell the two apart on screen. 503 is `knowledge_unavailable`.

### Sending a file in

Anyone who can open a collection may send a file for it. A knowledge owner decides. Until then Lens does
not read the file and nobody can find it (ADR 0042).

**1. The employee sends it.** `reason` is optional, at most 500 characters, and must come **before** `file`
in the form. After it, the answer is 400 `invalid_form`.

```http
POST /api/v1/knowledge/{id}/docs:suggest  202   multipart/form-data: "reason", then "file"
{ "id": "5b0c…", "name": "order.pdf", "type": "PDF", "status": "review", "reason": "New order" }
```

**2. The owner sees it.** Both knowledge reads get new fields:

| Field | For | What it has |
|---|---|---|
| `canReview` | everyone | True for a knowledge owner. Decide on this, not on `role` |
| `reviewCount` | owner | How many files wait for this person. Never their own |
| `review` | owner | Those files, in the single collection only: `name`, `type`, `by`, `reason`, `updatedAt`, `replaces` |
| `mySuggestions` | sender | The names of their own files that wait |
| `docs` with `status` `rejected` | sender | Their own refused files, for 30 days. In the single collection only |

`replaces: true` means a file of this name is in force, being read or waiting too. The last one approved is
the one people find. Say so before the owner decides.

**3. The owner opens the file.** `GET .../review/{did}/content`, where `did` is the file's `id` in
`review`. It is always a download. Lens has not read the file yet, so say nothing about its content.

**4. The owner decides.** The body has `decision` and nothing else. A decision is final.

```http
POST /api/v1/knowledge/{id}/review/{did}  200   { "decision": "approve" }   or "reject"
{ "outcome": "approved" }
```

**5. Lens reads an approved file** as any other. It leaves `review` at once and is in `docs` when it is in
force. In between, and if Lens holds or refuses it, only the Admin console shows it.

| Call | Status, `code` | Meaning |
|---|---|---|
| send | 400, 408, 413, 415, 422 | As for the console's upload. The time limit is 5 minutes |
| send | 403 `file_blocked` | The virus scan blocked this file before |
| send | 429 `upload_in_progress` | This person is still sending another file. Send one at a time |
| send | 429 `too_many_waiting` | 20 of this person's files wait already |
| open | 409 `file_not_ready` | The virus scan has not finished. Try again shortly |
| open | 403 `file_blocked` | The virus scan blocked it. It can only be refused |
| decide | 403 `forbidden` | Not a knowledge owner |
| decide | 409 `self_approval` | They sent it, so another owner decides. In the console this code is a 403 |
| decide | 409 `already_decided` | Another owner was first. Load the collection again |
| decide | 409 `file_blocked` | The virus scan blocked it. It can only be refused |
| decide | 409, 413, 415, 422 with a code of "The collection's own rules" | The file stays waiting |
| all | 404 `not_found` | No such collection or file for this person |
| all | 503 `knowledge_unavailable`, `storage_unavailable` | Try later |

A collection with "I set it per file" cannot approve a file sent in: the answer is always 422
`effective_date_required`. The owner downloads the file, adds it in the console with its date, and refuses
this one.

## Not built yet: keep these hidden

- In the Employee app: add a file directly, request access, search inside one collection. The routes are in
  `chat.yaml`, but nothing answers them. Removing a file is not even in the contract.
- Telling someone that a file waits, was approved or was refused. The screens can only load again.
- For a sender: opening their own waiting file after leaving the page. `mySuggestions` has names, no ids.
- A list that has both a file's name and its `job_id`. The held and refused lists have no names, and the
  collection page has no ids. The Read Quality route has both.
- Changing a collection's rules, or removing a document, in the console.
- Google Drive, SharePoint and other sources. Files come from the browser only.
- Progress in percent while a file is read, and continuing a broken upload.

## Try it

Without sign-in set up (`UTINIX_OIDC_ISSUER`), the API can run with `UTINIX_DEV_IDENTITY=1`. Every request is
then one development user, and no CSRF token is needed. Give that user `knowledge_owner` in
`UTINIX_DEV_ROLES`, or the admin routes answer 403, and a group of the collection in `UTINIX_DEV_GROUPS`, or
the Employee app shows no collections. One user cannot accept or approve their own file.

`deploy/dgx-spark/README.md` starts everything on one machine: Employee on
<http://localhost:18100>, Admin on <http://localhost:18101>.

Working code to copy: `web/admin/src/api/live/` for the console, and
`web/chat/src/providers/readChatFiles.ts` for files in a chat.
