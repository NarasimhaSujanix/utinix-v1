# Relay (`backend/src/utinix/relay`)

Owners: **Joel, Ajith** · Team: `@SujanixPvtLtd/relay`

Gets documents in. Relay connects to where the utility keeps its circulars and rules (uploads and an
SMB share in P0), records who may see each document, and hands raw files to the ingestion worker that
Lens and Vault complete. Read-only toward source systems, always.

## Where you work

- `relay/`: connector adapters (upload, SMB), the ingestion job (queue, retries, status), audience mapping.
- Never: write to a source system, guess audience from file content, store unmasked identifiers (call `shield.mask()`).

## Ports

| Direction | Port | Counterpart |
|---|---|---|
| consumes | `shield.mask()` for any text stored outside the document body | Shield (Kartick) |
| consumes | `lens.parse(document)` | Lens (Narashimha) |
| writes via | Vault `DocumentRepository`, `ChunkRepository` with `audience text[]` and validity | Vault (Indra) |
| offers | ingestion job status for `/admin/v1/collections/*/documents` | Converse admin (Joel) |

## P0 scope

- **KN-06** Ingestion (L, with Lens): upload and SMB share sources; checksum dedupe; re-ingest on change
- **AD-KN-06** SMB share source, **AD-KN-17** Upload, job status for **AD-KN-15** Documents tab
- Audience comes from the **publish step** (the collection's access groups, AD-KN-10), never inferred
- Version metadata (circular number, effective-from, supersedes) captured at publish, not parsed from text
- Postgres-backed job queue with retries, idempotency per checksum, and a dead-letter list
- Files scanned for type and size before parsing; parser runs sandboxed (with Lens)

## P0 build order

| Day | Build |
|---|---|
| 1 | Pilot corpus intake with the PM: 2 collections (HR, Commercial), ~40 docs, version metadata sheet |
| 2–3 | `relay/ports.py` + fake; upload connector; checksum dedupe |
| 4 | Ingestion job: queue, retries, status; audience from the collection |
| 5 | SMB share connector (read-only service account) |
| 6–7 | Admin job-status endpoints with Joel's UI; re-ingest on change |
| 8 | Supersession: new circular version closes the old one's validity (with Indra) |

## Invariants you own

I-5 at the source (every chunk carries the audience it was published with; no audience means nobody),
I-6 (identifiers masked before storage outside the document body), I-7 (no OT/SCADA connector ever).

## Done for P0

Both pilot collections ingested from upload and SMB with counts that match in every admin screen;
the EX-01 circular supersedes the old Leave Rules clause; re-uploading the same file creates no duplicate.

## First tasks

1. Spec the ingestion job contract with Narashimha (Lens) and Indra (Vault): states, retries, idempotency key.
2. Ask the utility (via the PM) for a read-only SMB service account; use a local Samba container until then.
3. Contract PR for `/admin/v1/collections/{id}/documents` and upload with Joel.
