# Lens API for the Employee and Admin apps

For the people building the screens. It covers adding documents to Knowledge, following them until they
are searchable, Read Quality, and the employee's view of Knowledge. The contracts are the source of
truth: [`admin.yaml`](../../contracts/openapi/admin.yaml) and [`chat.yaml`](../../contracts/openapi/chat.yaml).

## The routes

| App | Route | Use it for | Who |
|---|---|---|---|
| Admin | `POST /admin/v1/uploads` | Store a file; gives an `object_ref` | owner, admin |
| Admin | `POST /admin/v1/ingestions` | Read that file into a collection; gives a `job_id` | owner, admin |
| Admin | `GET /admin/v1/ingestions/{job_id}` | Progress of one file | owner, admin, auditor |
| Admin | `GET /admin/v1/ingestions/quarantine` | Files that were refused, with the reason | owner, admin, auditor |
| Admin | `GET /admin/v1/ingestions/held` | Files waiting for a decision on their table numbers | owner, admin, auditor |
| Admin | `GET /admin/v1/ingestions/{job_id}/findings` | Which tables, and where on the page | owner, admin, auditor |
| Admin | `POST /admin/v1/ingestions/{job_id}/accept`, `.../reject` | Decide a held file. No body | owner |
| Admin | `GET /admin/v1/read-quality/collections` | Read Quality of each collection | owner, admin, auditor |
| Admin | `GET /admin/v1/read-quality/collections/{id}` | Each file, its Read Quality and pages to check | owner, admin, auditor |
| Admin | `POST /admin/v1/read-quality/jobs/{job_id}/accept` | "I checked it, it is fine". Answers 204 | owner, admin |
| Admin | `POST /admin/v1/read-quality/jobs/{job_id}/reread` | Read the file again; gives a new `job_id` | owner, admin |
| Employee | `GET /api/v1/knowledge` | The collections this person may see | anyone signed in |
| Employee | `GET /api/v1/knowledge/{id}` | One collection with its files in `docs` | anyone signed in |
| Employee | `POST /api/v1/uploads` | Store a file for a chat; gives a `fileId` | anyone signed in |
| Employee | `POST /api/v1/chats/{chat_id}/attachments` | Have Lens read that file into the chat | the chat's owner |
| Employee | `GET /api/v1/chats/{chat_id}/attachments` | The chat's files, and how far each is read | the chat's owner |
| Employee | `DELETE /api/v1/chats/{chat_id}/attachments/{attachment_id}` | Remove a file and what was read from it | the chat's owner |

Owner is `knowledge_owner`, admin is `platform_admin`. The `read-quality` routes and the two
`/api/v1/knowledge` routes above are new; the rest are already on `main`.

## Every request

- Same origin as the page, with the session cookie. Never send a user, organisation or group id: the
  server takes them from the session.
- `POST` also needs the header `X-CSRF-Token`, with the value of the `__Host-utinix_csrf` cookie.
- An error is `application/problem+json`: `{ type, title, status, detail, code }`. Decide on `code`;
  `title` and `detail` are fit to show. 401 is not signed in, 403 the wrong role or CSRF token, 503 try later.
- Use `GET /admin/v1/read-quality/collections` to fill a collection picker with real ids.

## Adding a document (Admin)

**1. Store the file.** `multipart/form-data` with exactly one part, named `file`, at most 200 MB.

```http
POST /admin/v1/uploads                                                        201
{ "object_ref": "01a2c2b9-6a8c-…", "name": "sample-circular.txt", "media_type": "text/plain", "size_bytes": 103 }
```

Show `name` from the answer, not the local one: phone and consumer numbers in it are masked. The same
bytes give the same `object_ref`. A file that can never be read is refused here with 413, 415 or 422.

**2. Start reading it.** `Idempotency-Key` is required, 8 to 255 characters. Make one per file and send
the same one on a retry.

```http
POST /admin/v1/ingestions                                                     202
Idempotency-Key: 6f1c0f0e-…
{ "collection_id": "2ecef1b8-…", "object_ref": "01a2c2b9-6a8c-…", "filename": "sample-circular.txt" }

{ "job_id": "01a2c2b9-6b7c-…", "state": "pending" }
```

Optional: `effective_from` and `effective_to` (dates), and `doc_family_id` to make it a new version of a
known document.

**3. Follow it.** Ask `GET /admin/v1/ingestions/{job_id}` every 2 to 3 seconds until the state is final.
The text file in this example was ready about 10 seconds after the upload.

| `state` | Final | Show |
|---|---|---|
| `pending`, `running` | no | Waiting, Reading |
| `failed` with `detail_code` `scan_pending` | no | **Virus scan.** Normal for every new file, not an error |
| `failed` | no | Failed, will retry by itself |
| `succeeded` | yes | Ready: people can search it |
| `held` | until decided | Two readers saw different numbers in a table: accept or reject |
| `quarantined` | yes | Refused. Show the reason from `failures` |

`failures[]` has `reason`, `detail_code`, `retryable` and sometimes `pages`. New reasons can appear, so
show an unknown one as "Could not be read".

There is **no list of all jobs**. For a collection's files use its Read Quality route.

## Read Quality

A percentage: pages read with nothing in doubt, out of all pages. **It says how sure the readers were,
not how correct the text is**, so do not label it "accuracy". A one-page scan with any doubt is 0 %.
[read-quality.md](read-quality.md) explains it.

```http
GET /admin/v1/read-quality/collections/{id}?limit=200                         200
{ "items": [ {
  "job": { "job_id": "…", "collection_id": "…", "state": "succeeded", "chunk_count": 1, "failures": [] },
  "file_name": "sample-circular.txt", "title": "Untitled document", "version_no": 1, "in_force": true,
  "reading": { "job_id": "…", "kind": "document", "quality": 100, "parts": 1, "clean": 1,
               "tables": 0, "tables_clean": 0, "scripts": ["latin"], "concerns": [] } } ] }
```

- No `reading`: the file has not been measured. Show "Not measured", never 0 %.
- `concerns[]` is what to compare with the original: `{ page, problem }`. `page` can be absent.
- Send `reading.job_id` to `accept`, and `job.job_id` to `reread`. `accepted_at` appears once accepted.
- During a re-read, people keep searching the old text. A second `reread` answers 409 `document_busy`.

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
POST /api/v1/uploads                      201   multipart/form-data, one part named "file"
{ "fileId": "7c1f…", "name": "order.pdf", "size": 48211, "kind": "PDF" }

POST /api/v1/chats/{chat_id}/attachments  201   { "fileId": "7c1f…" }
{ "id": "a90e…", "fileId": "7c1f…", "name": "order.pdf", "kind": "pdf", "size": 48211,
  "status": "pending", "chunks": null, "error": null }

GET /api/v1/chats/{chat_id}/attachments   200   ask again every 2 seconds while one is not finished
{ "flow": "lens", "items": [ { "id": "a90e…", "status": "ready", "chunks": 12, … } ] }
```

- `status` goes `pending` (virus scan, queue), `ingesting`, then `ready`, `failed` or `quarantined`.
  Send the question once no file is `pending` or `ingesting`; the chat app waits at most 2 minutes.
- PDF, Word and text files, at most 20 MB and 50 pages each and 50 MB for one chat. Others answer
  413 or 415. `error` is a code; the texts are in `web/chat/src/lib/chatFileErrors.ts`.
- Only that chat's answers use the file. A question about policy is answered from the utility's own
  documents, never from a user's file (I-4, ADR 0035).
- The server reads chat files with `UTINIX_FILE_FLOW=lens`, on the API and the Lens worker alike.
  With `normal`, the default, attaching answers 409 `file_reading_off`: the file is only kept.

## Knowledge in the Employee app

```http
GET /api/v1/knowledge                     200   a plain list, without docs
[ { "id": "2ecef1b8-…", "name": "Knowledge", "role": "owner", "count": 11, "quality": [40] } ]

GET /api/v1/knowledge/{id}                200   the same object, with docs
"docs": [ { "id": "…", "name": "iam_00010.jpg", "type": "JPG", "status": "live", "version": 1, "pages": 1,
            "quality": 0, "concerns": [ { "page": 1, "problem": "unsure" } ], "checked": false } ]
```

- A collection's `quality` is a list: pages first, then tables. It can be absent or have one item.
- A person sees only what their own searches can find. A collection they may not see answers 404
  `collection_not_found`, exactly like one that does not exist. Do not tell the two apart on screen.
- At most 500 files in force come back; `count` is all of them.

A knowledge owner or platform admin adds a file here with one call; the admin console's two calls
stay as they are and do the same.

```http
POST /api/v1/knowledge/{id}/docs          202   multipart/form-data, one part named "file"
{ "id": "5b0c…", "name": "order.pdf", "type": "PDF", "status": "processing" }
```

- Ask `GET /api/v1/knowledge/{id}` again every 3 seconds while a file is `processing`. It then becomes
  `live`, `held` (table numbers in doubt: an owner accepts or rejects it in the admin console) or
  `rejected`, with a code in `reason`. Only a knowledge owner is sent files that are not live.
- A file with the same name in the same collection replaces the live one, once it is read.
- 403: the role may not add. 413, 415, 422: Lens refused the file before storing it, with a `code`.
  The texts are in `web/chat/src/lib/knowledgeFiles.ts`.

## Not built yet: keep these hidden

- For employees who are not owners: suggest a file, and request access. Also review and remove in the
  Employee app. The routes are in `chat.yaml`, but nothing answers them. They wait for ADR 0036.
- Search inside one collection (`/api/v1/knowledge/{id}/search`).
- Google Drive, SharePoint and other sources. Files come from the browser only.
- Progress in percent while a file is read, and continuing a broken upload.

## Try it

`deploy/dgx-spark/README.md` starts everything on one machine: Employee on <http://localhost:18100>, Admin
on <http://localhost:18101>. Without sign-in set up, every request there is one development user who is
an owner, and no CSRF token is needed. Working code to copy: `web/admin/src/api/live/`.
