"""`ObjectStore` adapters: the BlobStore of ADR 0014.

Bytes live under a content-addressed key (`sha256/ab/cd/<sha256>`, the table's own check) and
carry no names or owners. Who owns them, their privacy class and their scan state live in
`storage.stored_object`, under the organisation's row-level security. Both adapters share
that bookkeeping and differ only in where the bytes go:

- `LocalObjectStore`: a folder on one machine (P0 development).
- `S3ObjectStore`: SeaweedFS (or any S3 API) in the `ut-*` buckets.

Bytes are written before their row: a crash in between leaves unreferenced bytes, which the
reconciler removes, never a row without bytes. Reads check the bytes against the recorded
sha256, so a swapped or damaged object is an error, not an answer.

Owner: Vault (Indra).
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import os
import shutil
import uuid
from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO, Final, Protocol, cast

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from utinix.contracts.text import MaskedText
from utinix.vault.internal.outages import outages_as_connection_error
from utinix.vault.ports import (
    LINK_SECONDS_MAX,
    MIME,
    SCAN_ENGINE,
    BlockReason,
    CleanBucket,
    ObjectOwner,
    ObjectUsage,
    PendingObject,
    PrivacyClass,
    ScanPending,
    ScanVerdict,
    Upload,
    require_aware,
    require_masked,
)

if TYPE_CHECKING:
    from types_boto3_s3 import S3Client

QUARANTINE: Final = "ut-quarantine"
BUCKETS: Final = ("ut-quarantine", "ut-documents", "ut-derived", "ut-user-files", "ut-artifacts")
MAX_NAME: Final = 255  # the column's length check
PRIVATE_DIR: Final = 0o700
PRIVATE_FILE: Final = 0o600
_BINARY: Final[int] = getattr(os, "O_BINARY", 0)  # Windows only; 0 elsewhere
MAX_SWEEP: Final = 1000  # objects one retention sweep releases
MAX_OBJECT_BYTES: Final = 200 * 1024 * 1024  # the upload limit shown to staff (200 MB a file)


def upload_size(data: Upload) -> int:
    return len(data) if isinstance(data, bytes) else data.seek(0, os.SEEK_END)


def _rewound(data: Upload) -> BinaryIO:
    if isinstance(data, bytes):
        return io.BytesIO(data)
    data.seek(0)
    return data


def _digest(data: Upload) -> str:
    source, digest = _rewound(data), hashlib.sha256()
    while block := source.read(1024 * 1024):
        digest.update(block)
    return digest.hexdigest()


def object_key(digest: str) -> str:
    return f"sha256/{digest[:2]}/{digest[2:4]}/{digest}"


class _Bytes(Protocol):
    """Where the bytes go. Keys are content-addressed, so a second write of a key is a no-op."""

    @property
    def shared_by_buckets(self) -> bool:
        """True when every bucket's copy of a key is the same bytes (one folder)."""
        ...

    async def write(self, bucket: str, key: str, data: Upload) -> None: ...
    async def read(self, bucket: str, key: str, size: int) -> bytes:
        """The bytes, refused before reading when the stored size is not `size`."""
        ...

    async def copy(self, key: str, source: str, target: str) -> None: ...
    async def delete(self, bucket: str, key: str) -> None: ...
    async def link(self, bucket: str, key: str, seconds: int) -> str | None: ...


@dataclass(frozen=True, slots=True)
class _State:
    bucket: str
    key: str
    scan_status: str
    privacy_class: str
    legal_hold: bool


@asynccontextmanager
async def _scoped(
    engine: AsyncEngine, org_id: uuid.UUID, roles: Sequence[str] = ()
) -> AsyncGenerator[AsyncConnection]:
    with outages_as_connection_error():  # a database outage is retryable, not a bad row
        async with engine.begin() as conn:
            await conn.execute(
                sql(
                    "SELECT set_config('app.org_id', :o, true), "
                    "set_config('app.user_roles', :r, true)"
                ),
                {"o": str(org_id), "r": ",".join(roles)},
            )
            yield conn


class _RecordedObjectStore:
    """`ObjectStore` bookkeeping in `storage.stored_object`, over any `_Bytes`."""

    def __init__(
        self, engine: AsyncEngine, org_id: uuid.UUID, store: _Bytes, roles: Sequence[str] = ()
    ) -> None:
        self._engine = engine
        self._org = org_id
        self._bytes = store
        self._roles = tuple(roles)

    async def put(  # noqa: PLR0913 - the row's metadata, all keyword-only
        self,
        data: Upload,
        *,
        mime: str,
        privacy_class: PrivacyClass,
        owner: ObjectOwner | None = None,
        display_name: MaskedText | None = None,
        created_by: uuid.UUID | None = None,
        retention_until: datetime | None = None,
    ) -> uuid.UUID:
        if not MIME.fullmatch(mime):
            raise ValueError("mime must look like type/subtype")
        size = upload_size(data)
        if size > MAX_OBJECT_BYTES:
            raise ValueError("object is larger than the upload limit")
        if display_name is not None:
            require_masked(display_name, "file name")
            if not 1 <= len(display_name) <= MAX_NAME:
                raise ValueError("a file name is 1 to 255 characters")
        digest = await asyncio.to_thread(_digest, data)
        same: dict[str, object] = {
            "o": self._org,
            "s": digest,
            "p": privacy_class,
            "ok": owner.kind if owner else None,
            "oi": owner.id if owner else None,
        }
        async with _scoped(self._engine, self._org, self._roles) as conn:
            if (found := await self._same(conn, same)) is not None:
                return found
            await self._bytes.write(QUARANTINE, object_key(digest), data)
            created = (
                await conn.execute(
                    sql(
                        "INSERT INTO storage.stored_object (org_id, bucket, object_key, sha256, "
                        "size_bytes, sniffed_mime, privacy_class, owner_kind, owner_id, "
                        "display_name, created_by, retention_until) VALUES (:o, :b, :k, :s, :n, "
                        ":m, :p, :ok, :oi, :d, :c, :r) ON CONFLICT (org_id, owner_kind, owner_id, "
                        "privacy_class, sha256) WHERE deleted_at IS NULL DO NOTHING RETURNING id"
                    ),
                    same
                    | {
                        "b": QUARANTINE,
                        "k": object_key(digest),
                        "n": size,
                        "m": mime,
                        "d": display_name.value if display_name else None,
                        "c": created_by,
                        "r": retention_until,
                    },
                )
            ).first()
            if created is not None:
                return cast("uuid.UUID", created.id)
            found = await self._same(conn, same)  # a concurrent put won the race
            if found is None:
                raise LookupError("object vanished during upload")
            return found

    @staticmethod
    async def _same(conn: AsyncConnection, same: dict[str, object]) -> uuid.UUID | None:
        """The live row for this owner, privacy class and content, if any."""
        found = (
            await conn.execute(
                sql(
                    "SELECT id FROM storage.stored_object WHERE org_id = :o AND sha256 = :s "
                    "AND privacy_class = :p AND owner_kind IS NOT DISTINCT FROM :ok "
                    "AND owner_id IS NOT DISTINCT FROM :oi AND deleted_at IS NULL"
                ),
                same,
            )
        ).first()
        return None if found is None else cast("uuid.UUID", found.id)

    async def get(self, object_id: uuid.UUID) -> bytes:
        return await self._read(object_id, scanning=False)

    async def get_for_scan(self, object_id: uuid.UUID) -> bytes:
        if "scanner" not in self._roles:  # only the scan job reads what has no verdict yet
            raise PermissionError("reading an unscanned object needs the scanner role")
        return await self._read(object_id, scanning=True)

    async def _read(self, object_id: uuid.UUID, *, scanning: bool) -> bytes:
        async with _scoped(self._engine, self._org, self._roles) as conn:
            row = (
                await conn.execute(
                    sql(
                        "SELECT bucket, object_key, sha256, size_bytes, scan_status "
                        "FROM storage.stored_object WHERE id = :i AND deleted_at IS NULL"
                    ),
                    {"i": object_id},
                )
            ).first()
        if row is None:
            raise LookupError("no such object")
        if row.scan_status == "blocked":  # never ingest or serve what the scanner refused
            raise PermissionError("the scanner blocked this object")
        if row.scan_status != "clean" and not scanning:  # no verdict yet: wait, never read early
            raise ScanPending("the scan has not finished")
        data = await self._bytes.read(str(row.bucket), str(row.object_key), int(row.size_bytes))
        if hashlib.sha256(data).hexdigest() != row.sha256:
            raise ValueError("stored bytes do not match their recorded sha256")
        return data

    async def _row(self, conn: AsyncConnection, object_id: uuid.UUID) -> _State:
        row = (
            await conn.execute(
                sql(
                    "SELECT bucket, object_key, scan_status, privacy_class, legal_hold "
                    "FROM storage.stored_object WHERE id = :i AND deleted_at IS NULL"
                ),
                {"i": object_id},
            )
        ).first()
        if row is None:
            raise LookupError("no such object")
        return _State(
            str(row.bucket), str(row.object_key), str(row.scan_status), str(row.privacy_class),
            bool(row.legal_hold),
        )  # fmt: skip

    async def _releasable(self, conn: AsyncConnection, bucket: str, key: str) -> bool:
        """No row in any org uses or holds these bytes. Where buckets share one copy, that
        must hold in every bucket, or deleting one bucket's copy deletes another's."""
        for each in BUCKETS if self._bytes.shared_by_buckets else (bucket,):
            found = await conn.execute(
                sql("SELECT storage.bytes_releasable(:b, :k)"), {"b": each, "k": key}
            )
            if not found.scalar_one():
                return False
        return True

    async def record_verdict(
        self,
        object_id: uuid.UUID,
        verdict: ScanVerdict,
        *,
        move_to: CleanBucket,
        engine: str,
        reason: BlockReason | None = None,
    ) -> None:
        if not SCAN_ENGINE.fullmatch(engine):
            raise ValueError("engine must name the scanner and signature version")
        if (verdict == "blocked") != (reason is not None):
            raise ValueError("a block needs a reason; a clean verdict has none")
        async with _scoped(self._engine, self._org, self._roles) as conn:
            row = await self._row(conn, object_id)
            if row.scan_status != "pending":
                raise ValueError("a scan verdict is final")
            key = row.key
            if verdict == "blocked":
                await conn.execute(
                    sql("UPDATE storage.stored_object SET scan_status = 'blocked', "
                        "scan_engine = :e, scan_reason = :r, scanned_at = now() WHERE id = :i"),
                    {"i": object_id, "e": engine, "r": reason},
                )  # fmt: skip
                return
            await self._bytes.copy(key, QUARANTINE, move_to)
            await conn.execute(
                sql("UPDATE storage.stored_object SET bucket = :b, scan_status = 'clean', "
                    "scan_engine = :e, scanned_at = now() WHERE id = :i"),
                {"i": object_id, "b": move_to, "e": engine},
            )  # fmt: skip
            if await self._releasable(conn, QUARANTINE, key):
                await self._bytes.delete(QUARANTINE, key)

    async def usage(self, created_by: uuid.UUID) -> ObjectUsage:
        async with _scoped(self._engine, self._org, self._roles) as conn:
            row = (
                await conn.execute(
                    sql(
                        "SELECT count(*) AS files, coalesce(sum(size_bytes), 0) AS bytes "
                        "FROM storage.stored_object WHERE org_id = :o AND created_by = :c "
                        "AND deleted_at IS NULL"
                    ),
                    {"o": self._org, "c": created_by},
                )
            ).one()
        return ObjectUsage(files=int(row.files), bytes=int(row.bytes))

    async def release(self, object_id: uuid.UUID) -> bool:
        async with _scoped(self._engine, self._org, self._roles) as conn:
            row = await self._row(conn, object_id)
            if row.legal_hold:
                raise PermissionError("the object is under a legal hold")
            await conn.execute(
                sql("UPDATE storage.stored_object SET deleted_at = now() WHERE id = :i"),
                {"i": object_id},
            )
            bucket, key = row.bucket, row.key
            if not await self._releasable(conn, bucket, key):
                return False
        # After commit: a crash here leaves orphan bytes for the reconciler, never a live row
        # without bytes.
        await self._bytes.delete(bucket, key)
        return True

    async def release_expired(self, now: datetime, limit: int = 100) -> int:
        require_aware(now)
        if not 1 <= limit <= MAX_SWEEP:
            raise ValueError(f"limit must be 1 to {MAX_SWEEP}")
        async with _scoped(self._engine, self._org, self._roles) as conn:
            due = (
                await conn.execute(
                    sql("SELECT id FROM storage.stored_object WHERE org_id = :o "
                        "AND deleted_at IS NULL AND NOT legal_hold AND retention_until <= :t "
                        "ORDER BY retention_until, id LIMIT :n"),
                    {"o": self._org, "t": now, "n": limit},
                )
            ).scalars().all()  # fmt: skip
        released = 0
        for object_id in due:
            try:
                await self.release(object_id)
            except PermissionError:  # put under a legal hold since the select: keep it
                continue
            released += 1
        return released

    async def pending(self, limit: int = 50) -> list[PendingObject]:
        if not 1 <= limit <= MAX_SWEEP:
            raise ValueError(f"limit must be 1 to {MAX_SWEEP}")
        async with _scoped(self._engine, self._org, self._roles) as conn:
            rows = await conn.execute(
                sql(
                    "SELECT id, owner_kind, size_bytes, privacy_class FROM storage.stored_object "
                    "WHERE org_id = :o AND scan_status = 'pending' AND deleted_at IS NULL "
                    "ORDER BY created_at, id LIMIT :n"
                ),
                {"o": self._org, "n": limit},
            )
            return [
                PendingObject(r.id, r.owner_kind, int(r.size_bytes), r.privacy_class) for r in rows
            ]

    async def set_legal_hold(self, object_id: uuid.UUID, held: bool) -> None:
        async with _scoped(self._engine, self._org, self._roles) as conn:
            done = await conn.execute(
                sql("UPDATE storage.stored_object SET legal_hold = :h "
                    "WHERE id = :i AND deleted_at IS NULL"),
                {"i": object_id, "h": held},
            )  # fmt: skip
            if done.rowcount != 1:
                raise LookupError("no such object, or not allowed to hold it")

    async def download_link(
        self, object_id: uuid.UUID, seconds: int = LINK_SECONDS_MAX
    ) -> str | None:
        if not 1 <= seconds <= LINK_SECONDS_MAX:
            raise ValueError("a download link lives 1 to 300 seconds")
        async with _scoped(self._engine, self._org, self._roles) as conn:
            row = await self._row(conn, object_id)
        if row.scan_status != "clean" or row.privacy_class not in {"PUB", "ORG"}:
            return None
        return await self._bytes.link(row.bucket, row.key, seconds)


class _FolderBytes:
    """Bytes at `root/<key>`; the bucket is not part of the path (P0, one machine)."""

    def __init__(self, root: Path) -> None:
        self._root = root
        # Originals hold unmasked text (I-6): only the service account may list or read them.
        # chmod also tightens a root made earlier with the default umask (#90).
        root.mkdir(mode=PRIVATE_DIR, parents=True, exist_ok=True)
        root.chmod(PRIVATE_DIR)

    @property
    def shared_by_buckets(self) -> bool:
        return True

    def _path(self, key: str) -> Path:
        path = (self._root / key).resolve()
        if self._root.resolve() not in path.parents:
            raise ValueError("object key escapes the store")
        return path

    def _write_once(self, path: Path, data: Upload) -> None:
        """Write once, atomically: a reader sees the whole file or none of it."""
        if path.exists():
            return
        self._private_folders(path.parent)
        partial = path.with_suffix(f".partial.{uuid.uuid4().hex}")
        fd = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _BINARY, PRIVATE_FILE)
        with os.fdopen(fd, "wb") as out:
            shutil.copyfileobj(_rewound(data), out)
        partial.replace(path)

    def _private_folders(self, folder: Path) -> None:
        """Make each missing folder below the root 0700 (`mkdir(parents=True)` gives only the
        last one the mode)."""
        for level in reversed([folder, *folder.parents]):
            if level == self._root or self._root not in level.parents:
                continue
            level.mkdir(mode=PRIVATE_DIR, exist_ok=True)

    @staticmethod
    def _read_sized(path: Path, size: int) -> bytes:
        if path.stat().st_size != size:
            raise ValueError("stored bytes do not match their recorded size")
        return path.read_bytes()

    async def write(self, bucket: str, key: str, data: Upload) -> None:
        await asyncio.to_thread(self._write_once, self._path(key), data)

    async def read(self, bucket: str, key: str, size: int) -> bytes:
        return await asyncio.to_thread(self._read_sized, self._path(key), size)

    async def copy(self, key: str, source: str, target: str) -> None:
        return  # one folder for every bucket: the bytes are already there

    async def delete(self, bucket: str, key: str) -> None:
        await asyncio.to_thread(self._path(key).unlink, missing_ok=True)

    async def link(self, bucket: str, key: str, seconds: int) -> str | None:
        return None  # no links from a local folder: the API streams


async def _s3[T](call: Callable[..., T], *args: object, **kwargs: object) -> T:
    """One blocking S3 call off the event loop; an unreachable store is a `ConnectionError`."""
    with outages_as_connection_error():
        return await asyncio.to_thread(call, *args, **kwargs)


class _S3Bytes:
    """Bytes in an S3 bucket. boto3 is synchronous, so each call runs on a worker thread."""

    def __init__(self, client: S3Client) -> None:
        self._client = client

    @property
    def shared_by_buckets(self) -> bool:
        return False

    def _exists(self, bucket: str, key: str) -> bool:
        try:
            self._client.head_object(Bucket=bucket, Key=key)
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                return False
            raise
        return True

    def _write(self, bucket: str, key: str, data: Upload) -> None:
        if not self._exists(bucket, key):
            self._client.put_object(
                Bucket=bucket,
                Key=key,
                Body=_rewound(data),
                ContentType="application/octet-stream",
            )

    def _read(self, bucket: str, key: str, size: int) -> bytes:
        found = self._client.get_object(Bucket=bucket, Key=key)
        if found.get("ContentLength") != size:
            found["Body"].close()  # refuse before reading the body
            raise ValueError("stored bytes do not match their recorded size")
        return found["Body"].read()

    def _link(self, bucket: str, key: str, seconds: int) -> str:
        return self._client.generate_presigned_url(
            "get_object",
            Params={"Bucket": bucket, "Key": key, "ResponseContentDisposition": "attachment",
                    "ResponseContentType": "application/octet-stream"},
            ExpiresIn=seconds,
        )  # fmt: skip

    async def write(self, bucket: str, key: str, data: Upload) -> None:
        await _s3(self._write, bucket, key, data)

    async def copy(self, key: str, source: str, target: str) -> None:
        await _s3(
            self._client.copy_object,
            Bucket=target,
            Key=key,
            CopySource={"Bucket": source, "Key": key},
        )

    async def delete(self, bucket: str, key: str) -> None:
        await _s3(self._client.delete_object, Bucket=bucket, Key=key)

    async def link(self, bucket: str, key: str, seconds: int) -> str | None:
        return await _s3(self._link, bucket, key, seconds)

    async def read(self, bucket: str, key: str, size: int) -> bytes:
        return await _s3(self._read, bucket, key, size)


class LocalObjectStore(_RecordedObjectStore):
    """`ObjectStore` on a local folder. P0 only: one machine, no replication."""

    def __init__(
        self, engine: AsyncEngine, org_id: uuid.UUID, root: Path, roles: Sequence[str] = ()
    ) -> None:
        super().__init__(engine, org_id, _FolderBytes(root), roles)


class S3ObjectStore(_RecordedObjectStore):
    """`ObjectStore` on SeaweedFS through its S3 API (ADR 0014)."""

    def __init__(
        self, engine: AsyncEngine, org_id: uuid.UUID, client: S3Client, roles: Sequence[str] = ()
    ) -> None:
        super().__init__(engine, org_id, _S3Bytes(client), roles)


def s3_client(endpoint_url: str, access_key: str, secret_key: str) -> S3Client:
    """A client for the in-network S3 endpoint. Path-style addressing (SeaweedFS has no
    per-bucket DNS); checksums only when an operation requires them, which every S3-compatible
    server accepts. Our own sha256 check on read covers integrity."""
    config = Config(
        signature_version="s3v4",
        s3={"addressing_style": "path"},
        request_checksum_calculation="when_required",
        response_checksum_validation="when_required",
        retries={"max_attempts": 3, "mode": "standard"},
        connect_timeout=5,
        read_timeout=60,
    )
    client: S3Client = boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="us-east-1",  # SeaweedFS ignores it; SigV4 needs one
        config=config,
    )
    return client


def ensure_buckets(client: S3Client) -> list[str]:
    """Create any missing `ut-*` bucket (development and tests; Bedrock provisions production
    with versioning and locks). Returns the buckets it created."""
    have = {b.get("Name") for b in client.list_buckets().get("Buckets", [])}
    created = [b for b in BUCKETS if b not in have]
    for bucket in created:
        client.create_bucket(Bucket=bucket)
    return created
