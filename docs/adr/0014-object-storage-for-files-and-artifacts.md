# 0014. Object storage for uploaded files and artifacts

- Status: Proposed
- Date: 2026-12-15
- Owner: Vault (Indra), with Bedrock (Lourdu Raju)
- Reviewers: Shield + Proof (Kartick), Lens (Narashimha), Keystone (Rajesh), leads

## Context

The chat app and admin console accept many kinds of files: knowledge documents and scans
(admin `#/knowledge/new`), chat attachments, project files (`#/project/:id`), generated
artifacts (`#/artifacts`), connector exports, evaluation sets, DSAR exports, audit evidence and
database backups. Plan 03 fixes the engine (SeaweedFS with S3 API and Object Lock; MinIO is
excluded for licence reasons) but not the layout, the upload path or the controls.

Files in Postgres (`bytea`) would bloat WAL and backups and slow restores. Files on a plain
volume have no versioning, no WORM, and no S3 API for Velero and CNPG backups.

## Decision

### Buckets (one SeaweedFS S3 endpoint per deployment, never public)

| Bucket | Contents | Versioning | Lock / retention | Lifecycle |
|---|---|---|---|---|
| `ut-quarantine` | Raw uploads before scanning | off | none | delete after 24 h |
| `ut-documents` | Knowledge originals after scanning | on | Governance lock while a legal hold exists | per collection policy |
| `ut-derived` | OCR text, page images, thumbnails (rebuildable) | off | none | delete with the source |
| `ut-user-files` | Chat attachments and project files | on | none | follows chat retention |
| `ut-artifacts` | Generated artifacts and exports | on | none | 90 days unless pinned |
| `ut-audit-worm` | Audit exports, signed chain heads, evidence | on | **Compliance** lock, 180 days minimum | never before lock expiry |
| `ut-backups` | CNPG WAL and base backups, Velero | on | Compliance lock 14 days | 35 days |

`ut-backups` is replicated to a second failure domain (another node in P3, an offsite copy at
the customer's DR site, or a removable encrypted disk for air-gapped sites).

### Keys and metadata

- Object keys are content-addressed: `sha256/<aa>/<bb>/<full-sha256>`. The same file uploaded
  twice is stored once; integrity is checkable at any time.
- File names, owners and permissions never appear in keys or S3 tags (they could leak through
  listings or logs). They live in `storage.stored_object` in Postgres: `id`, `org_id`, `bucket`,
  `object_key`, `sha256`, `size_bytes`, `sniffed_mime`, `scan_status`, `privacy_class`,
  `owner_kind` + `owner_id` (document version, message, project, artifact), `retention_until`,
  `legal_hold`, `created_at`. The display file name is `PER` and masked like any user text.
- Permission to read a file is the permission to read its owner row (document version via the
  audience rules of ADR 0006; chat attachment via the chat's owner and shares).

### Upload path

```
browser --(BFF cookie, multipart stream)--> api --> ut-quarantine
   api checks: size cap, extension allowlist, magic-byte MIME sniff, archive depth/ratio (zip bomb)
worker scan job:
   ClamAV signatures -> strip active content (PDF JavaScript, Office macros)
   -> extract text -> Shield ingress masking (I-6) and prompt-injection scan
   clean    -> copy to ut-documents / ut-user-files, scan_status = clean, delete quarantine copy
   infected -> keep in quarantine 24 h for the security admin, scan_status = blocked, alert
```

The browser never gets an S3 credential and never uploads straight to SeaweedFS.

### Download path

- Default: the API authorizes, then streams the object (`Content-Disposition: attachment`,
  `X-Content-Type-Options: nosniff`, a strict CSP). Model-supplied HTML is never rendered.
- Large `PUB`/`ORG` files only: a presigned GET valid for at most 5 minutes, single object,
  issued after authorization. `PER`, `CPI` and `RST` files are always streamed, never presigned,
  so their URLs cannot leak through browser history or proxies.

### Encryption

- At rest: disk encryption on every node (LUKS) plus SeaweedFS server-side encryption.
- `RST` files (HR, vigilance): additionally envelope-encrypted by the API with a per-org data
  key before upload, so a stolen bucket copy is unreadable without the key service.
- In transit: TLS between API, workers and SeaweedFS inside the cluster.

### Code boundary

A `BlobStore` port in `utinix.vault` (`put_stream`, `get_stream`, `presign_get`, `delete`,
`set_legal_hold`) with an in-memory fake. Only Vault holds the S3 client, like the database
driver. The same port runs on SeaweedFS (on-prem, air-gapped) and on a provider's S3 in an Indian
region (P5 sovereign cloud) without code changes.

## Alternatives considered

| Option | Why not |
|---|---|
| Files in Postgres `bytea` / large objects | WAL and backup bloat; slow restore; RTO suffers |
| Plain filesystem / NFS | No versioning, no Object Lock, no S3 API for CNPG and Velero backups |
| MinIO | Excluded by the licence policy (ADR 0002) |
| Ceph RGW | Strong, but a heavy operational footprint for a one- or three-node GB10 site |
| Direct browser-to-S3 presigned PUT | The bucket becomes internet-facing; scanning happens after the fact |

## Switch trigger

- SeaweedFS fails an Object Lock compliance test, or a restore drill misses RPO 15 min / RTO 4 h:
  evaluate Ceph RGW for P3 HA.
- Stored data above 70 % of usable capacity: add volume servers (P3) before anything else.

## Consequences

- Easier: one storage API on-prem and in the cloud; audit evidence is WORM; dedupe is free.
- Harder: a scan worker and a quarantine flow before a file is usable (a few seconds of delay,
  shown as "Checking file" in the UI); envelope keys must be backed up separately from data.
- Must verify: EICAR test file is blocked; a zip bomb is rejected; a `RST` object read straight
  from the bucket is ciphertext; a presigned URL expires; Object Lock refuses delete before expiry.
