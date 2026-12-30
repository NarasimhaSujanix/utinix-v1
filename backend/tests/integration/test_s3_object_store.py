"""The SeaweedFS object store (ADR 0014) against a real SeaweedFS and the migrated Postgres."""

from __future__ import annotations

import asyncio
import hashlib
import re
import secrets
import tempfile
import time
import urllib.request
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import BinaryIO, Final, cast

import pytest
from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine
from testcontainers.core.container import DockerContainer
from types_boto3_s3 import S3Client

from utinix.contracts.text import MaskedText
from utinix.vault.api import (
    create_object_store_from_env,
    create_s3_object_store,
    prepare_object_buckets,
    scan_uploads,
)
from utinix.vault.fakes import EICAR, FakeVirusScanner
from utinix.vault.internal.objects import LocalObjectStore, s3_client
from utinix.vault.ports import (
    ManagedObjectStore,
    ObjectOwner,
    ObjectUsage,
    ScannerStore,
    ScanPending,
)

ENGINE = "clamav:1.4/27512"


def _scan(store: ManagedObjectStore) -> ScannerStore:
    """The scan job's view of a store built with the `scanner` role."""
    return cast("ScannerStore", store)


pytestmark = pytest.mark.integration

SEAWEEDFS_IMAGE: Final = "chrislusf/seaweedfs:4.58"  # Apache-2.0
KEY: Final = re.compile(r"^sha256/[0-9a-f]{2}/[0-9a-f]{2}/[0-9a-f]{64}$")


@pytest.fixture(scope="session")
def seaweed() -> Iterator[dict[str, str]]:
    """One SeaweedFS (master, volume, filer, S3 gateway) with an admin key, buckets created."""
    access, secret = "utinix-test", secrets.token_urlsafe(24)
    container = (
        DockerContainer(SEAWEEDFS_IMAGE)
        .with_env("AWS_ACCESS_KEY_ID", access)
        .with_env("AWS_SECRET_ACCESS_KEY", secret)
        .with_command("server -s3 -dir=/data -volume.max=0")
        .with_exposed_ports(8333)
    )
    with container:
        endpoint = f"http://{container.get_container_host_ip()}:{container.get_exposed_port(8333)}"
        settings = {"endpoint_url": endpoint, "access_key": access, "secret_key": secret}
        deadline = time.monotonic() + 60
        while True:  # the S3 gateway starts after the master, volume and filer
            try:
                prepare_object_buckets(**settings)
                break
            except (BotoCoreError, ClientError):
                if time.monotonic() > deadline:
                    raise
                time.sleep(1)
        yield settings


@pytest.fixture
def client(seaweed: dict[str, str]) -> S3Client:
    return s3_client(seaweed["endpoint_url"], seaweed["access_key"], seaweed["secret_key"])


def count_rows(engine: Engine, org_id: uuid.UUID) -> int:
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT count(*) FROM storage.stored_object WHERE org_id = :o"), {"o": org_id}
        ).scalar_one()


async def test_put_lands_in_quarantine_once_and_reads_back(
    api_engine: AsyncEngine, migrated_engine: Engine, seaweed: dict[str, str], client: S3Client
) -> None:
    org_id = uuid.uuid4()
    store = create_s3_object_store(api_engine, org_id, roles=("scanner",), **seaweed)
    data = b"Tariff order 2026-27, clause 6.3: readings every 30 days.\n" * 50
    first = await store.put(data, mime="text/plain", privacy_class="ORG")
    again = await store.put(data, mime="text/plain", privacy_class="ORG")
    assert first == again  # the same bytes in one org are one row
    assert count_rows(migrated_engine, org_id) == 1
    assert await _scan(store).get_for_scan(first) == data
    digest = hashlib.sha256(data).hexdigest()
    key = f"sha256/{digest[:2]}/{digest[2:4]}/{digest}"
    head = client.head_object(Bucket="ut-quarantine", Key=key)
    assert head["ContentLength"] == len(data)
    with migrated_engine.connect() as conn:
        row = conn.execute(
            text("SELECT bucket, scan_status FROM storage.stored_object WHERE id = :i"),
            {"i": first},
        ).one()
    assert (row.bucket, row.scan_status) == ("ut-quarantine", "pending")


async def test_a_file_on_disk_is_stored_like_its_bytes(
    api_engine: AsyncEngine, seaweed: dict[str, str]
) -> None:
    store = create_s3_object_store(api_engine, uuid.uuid4(), roles=("scanner",), **seaweed)
    data = secrets.token_bytes(3 * 1024 * 1024 + 7)  # several read blocks
    with tempfile.TemporaryFile() as opened:
        opened.write(data)  # left at its end: `put` reads from the start
        first = await store.put(cast("BinaryIO", opened), mime="text/plain", privacy_class="ORG")
        assert not opened.closed
    assert await store.put(data, mime="text/plain", privacy_class="ORG") == first
    assert await _scan(store).get_for_scan(first) == data


async def test_keys_carry_no_names_or_owners(
    api_engine: AsyncEngine, seaweed: dict[str, str], client: S3Client
) -> None:
    store = create_s3_object_store(api_engine, uuid.uuid4(), **seaweed)
    await store.put(b"Leave Rules 2024 for Priya Sen", mime="text/plain", privacy_class="PER")
    listed = client.list_objects_v2(Bucket="ut-quarantine").get("Contents", [])
    keys = [obj.get("Key", "") for obj in listed]
    assert keys
    assert all(KEY.fullmatch(k) for k in keys)


async def test_another_org_cannot_read_it(api_engine: AsyncEngine, seaweed: dict[str, str]) -> None:
    mine = create_s3_object_store(api_engine, uuid.uuid4(), **seaweed)
    object_id = await mine.put(b"HR circular C-17/2025", mime="text/plain", privacy_class="ORG")
    stranger = create_s3_object_store(api_engine, uuid.uuid4(), **seaweed)
    with pytest.raises(LookupError):
        await stranger.get(object_id)


async def test_damaged_bytes_are_an_error_not_an_answer(
    api_engine: AsyncEngine, seaweed: dict[str, str], client: S3Client
) -> None:
    store = create_s3_object_store(api_engine, uuid.uuid4(), roles=("scanner",), **seaweed)
    data = b"Supply Code amendment 3"
    object_id = await store.put(data, mime="text/plain", privacy_class="ORG")
    digest = hashlib.sha256(data).hexdigest()
    key = f"sha256/{digest[:2]}/{digest[2:4]}/{digest}"
    client.put_object(Bucket="ut-quarantine", Key=key, Body=b"Supply Code amendment 4")
    with pytest.raises(ValueError, match="sha256"):
        await _scan(store).get_for_scan(object_id)


async def test_bad_input_is_refused(api_engine: AsyncEngine, seaweed: dict[str, str]) -> None:
    store = create_s3_object_store(api_engine, uuid.uuid4(), **seaweed)
    with pytest.raises(ValueError, match="mime"):
        await store.put(b"x", mime="text", privacy_class="ORG")


def test_env_picks_the_store_and_refuses_half_a_config(
    api_engine: AsyncEngine, tmp_path: Path
) -> None:
    org_id = uuid.uuid4()
    assert isinstance(
        create_object_store_from_env(api_engine, org_id, {}, tmp_path), LocalObjectStore
    )
    with pytest.raises(ValueError, match="ACCESS_KEY"):
        create_object_store_from_env(
            api_engine, org_id, {"UTINIX_S3_ENDPOINT": "http://s3.internal:8333"}, tmp_path
        )


def fetch(url: str) -> tuple[bytes, str]:
    """GET a presigned link the way a browser would: no credentials, just the URL."""
    with urllib.request.urlopen(url, timeout=10) as response:  # noqa: S310 - test container URL
        return response.read(), str(response.headers.get("Content-Disposition", ""))


def key_of(data: bytes) -> str:
    digest = hashlib.sha256(data).hexdigest()
    return f"sha256/{digest[:2]}/{digest[2:4]}/{digest}"


def exists(client: S3Client, bucket: str, key: str) -> bool:
    try:
        client.head_object(Bucket=bucket, Key=key)
    except ClientError:
        return False
    return True


async def test_clean_verdict_moves_out_of_quarantine_and_only_the_scanner_may(
    api_engine: AsyncEngine, worker_engine: AsyncEngine, seaweed: dict[str, str], client: S3Client
) -> None:
    org_id, data = uuid.uuid4(), b"Safety SOP: isolate the 11 kV feeder " + secrets.token_bytes(8)
    object_id = await create_s3_object_store(api_engine, org_id, **seaweed).put(
        data, mime="text/plain", privacy_class="ORG"
    )
    plain_worker = create_s3_object_store(worker_engine, org_id, **seaweed)
    with pytest.raises(DBAPIError, match="only the scanner"):
        await plain_worker.record_verdict(object_id, "clean", move_to="ut-documents", engine=ENGINE)
    scanner = create_s3_object_store(worker_engine, org_id, roles=("scanner",), **seaweed)
    await scanner.record_verdict(object_id, "clean", move_to="ut-documents", engine=ENGINE)
    assert exists(client, "ut-documents", key_of(data))
    assert not exists(client, "ut-quarantine", key_of(data))
    assert await scanner.get(object_id) == data
    with pytest.raises(ValueError, match="final"):
        await scanner.record_verdict(
            object_id, "blocked", move_to="ut-documents", engine=ENGINE, reason="malware"
        )


async def test_blocked_stays_in_quarantine_and_gets_no_link(
    api_engine: AsyncEngine, worker_engine: AsyncEngine, seaweed: dict[str, str], client: S3Client
) -> None:
    org_id, data = uuid.uuid4(), b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR " + secrets.token_bytes(8)
    api = create_s3_object_store(api_engine, org_id, **seaweed)
    object_id = await api.put(data, mime="text/plain", privacy_class="ORG")
    scanner = create_s3_object_store(worker_engine, org_id, roles=("scanner",), **seaweed)
    await scanner.record_verdict(
        object_id, "blocked", move_to="ut-documents", engine=ENGINE, reason="malware"
    )
    assert exists(client, "ut-quarantine", key_of(data))
    assert not exists(client, "ut-documents", key_of(data))
    assert await api.download_link(object_id) is None


async def test_links_only_for_clean_public_or_org_files(
    api_engine: AsyncEngine, worker_engine: AsyncEngine, seaweed: dict[str, str]
) -> None:
    org_id = uuid.uuid4()
    api = create_s3_object_store(api_engine, org_id, **seaweed)
    scanner = create_s3_object_store(worker_engine, org_id, roles=("scanner",), **seaweed)
    org_data = b"ORG file " + secrets.token_bytes(8)
    org_file = await api.put(org_data, mime="text/plain", privacy_class="ORG")
    personal = await api.put(b"PER file " + secrets.token_bytes(8), mime="text/plain",
                             privacy_class="PER")  # fmt: skip
    for object_id in (org_file, personal):
        await scanner.record_verdict(object_id, "clean", move_to="ut-user-files", engine=ENGINE)
    link = await api.download_link(org_file, seconds=60)
    assert link is not None
    body, disposition = await asyncio.to_thread(fetch, link)
    assert body == org_data
    assert disposition == "attachment"
    assert await api.download_link(personal) is None  # personal data is always streamed
    with pytest.raises(ValueError, match="300"):
        await api.download_link(org_file, seconds=3600)


async def test_release_keeps_shared_bytes_and_respects_legal_hold(
    api_engine: AsyncEngine, worker_engine: AsyncEngine, seaweed: dict[str, str], client: S3Client
) -> None:
    data = b"Board note draft " + secrets.token_bytes(8)
    first, second = uuid.uuid4(), uuid.uuid4()
    one = await create_s3_object_store(api_engine, first, **seaweed).put(
        data, mime="text/plain", privacy_class="ORG"
    )
    two = await create_s3_object_store(api_engine, second, **seaweed).put(
        data, mime="text/plain", privacy_class="ORG"
    )
    admin = create_s3_object_store(api_engine, first, roles=("security_admin",), **seaweed)
    await admin.set_legal_hold(one, True)
    janitor_one = create_s3_object_store(worker_engine, first, **seaweed)
    with pytest.raises(PermissionError, match="legal hold"):
        await janitor_one.release(one)
    await admin.set_legal_hold(one, False)
    assert await janitor_one.release(one) is False  # the other org still uses the bytes
    assert exists(client, "ut-quarantine", key_of(data))
    with pytest.raises(LookupError):
        await janitor_one.get(one)
    janitor_two = create_s3_object_store(worker_engine, second, **seaweed)
    assert await janitor_two.release(two) is True  # last user: bytes go
    assert not exists(client, "ut-quarantine", key_of(data))


async def test_only_a_security_admin_sets_a_hold(
    api_engine: AsyncEngine, seaweed: dict[str, str]
) -> None:
    org_id = uuid.uuid4()
    api = create_s3_object_store(api_engine, org_id, **seaweed)
    object_id = await api.put(b"Vigilance file " + secrets.token_bytes(8), mime="text/plain",
                              privacy_class="RST")  # fmt: skip
    with pytest.raises(LookupError, match="not allowed"):
        await api.set_legal_hold(object_id, True)


async def test_local_store_keeps_the_bytes_a_clean_row_still_needs(
    api_engine: AsyncEngine, worker_engine: AsyncEngine, tmp_path: Path
) -> None:
    """The folder store keeps one copy for every bucket: leaving quarantine must not delete it."""
    org_id, data = uuid.uuid4(), b"Local SOP " + secrets.token_bytes(8)
    object_id = await LocalObjectStore(api_engine, org_id, tmp_path).put(
        data, mime="text/plain", privacy_class="ORG"
    )
    scanner = LocalObjectStore(worker_engine, org_id, tmp_path, roles=("scanner",))
    await scanner.record_verdict(object_id, "clean", move_to="ut-documents", engine=ENGINE)
    assert await scanner.get(object_id) == data
    assert await scanner.download_link(object_id) is None  # no links from a folder
    assert await LocalObjectStore(worker_engine, org_id, tmp_path).release(object_id) is True
    assert not (tmp_path / key_of(data)).exists()


async def test_same_file_in_two_chats_is_two_rows_with_separate_deletion(
    api_engine: AsyncEngine, worker_engine: AsyncEngine, seaweed: dict[str, str], client: S3Client
) -> None:
    org_id, data = uuid.uuid4(), b"Meter photo " + secrets.token_bytes(8)
    api = create_s3_object_store(api_engine, org_id, roles=("scanner",), **seaweed)
    chat_a = ObjectOwner("message", uuid.uuid4())
    in_a = await api.put(data, mime="image/jpeg", privacy_class="ORG", owner=chat_a)
    in_b = await api.put(
        data, mime="image/jpeg", privacy_class="ORG", owner=ObjectOwner("message", uuid.uuid4())
    )
    assert in_a != in_b
    assert await api.put(data, mime="image/jpeg", privacy_class="ORG", owner=chat_a) == in_a
    janitor = create_s3_object_store(worker_engine, org_id, **seaweed)
    assert await janitor.release(in_a) is False  # chat B still uses the bytes
    assert await _scan(api).get_for_scan(in_b) == data
    assert exists(client, "ut-quarantine", key_of(data))


async def test_a_stricter_privacy_class_never_reuses_a_linkable_row(
    api_engine: AsyncEngine, worker_engine: AsyncEngine, seaweed: dict[str, str]
) -> None:
    org_id, data = uuid.uuid4(), b"Pay slip " + secrets.token_bytes(8)
    api = create_s3_object_store(api_engine, org_id, **seaweed)
    scanner = create_s3_object_store(worker_engine, org_id, roles=("scanner",), **seaweed)
    as_org = await api.put(data, mime="text/plain", privacy_class="ORG")
    as_personal = await api.put(data, mime="text/plain", privacy_class="PER")
    assert as_org != as_personal
    for object_id in (as_org, as_personal):
        await scanner.record_verdict(object_id, "clean", move_to="ut-user-files", engine=ENGINE)
    assert await api.download_link(as_org) is not None
    assert await api.download_link(as_personal) is None


async def test_usage_counts_live_uploads_and_names_are_masked_only(
    api_engine: AsyncEngine, worker_engine: AsyncEngine, seaweed: dict[str, str]
) -> None:
    org_id, person = uuid.uuid4(), uuid.uuid4()
    api = create_s3_object_store(api_engine, org_id, **seaweed)
    first = await api.put(b"a" * 100 + secrets.token_bytes(8), mime="text/plain",
                          privacy_class="ORG", created_by=person,
                          display_name=MaskedText("leave-form.pdf"))  # fmt: skip
    await api.put(b"b" * 50 + secrets.token_bytes(8), mime="text/plain", privacy_class="ORG",
                  created_by=person)  # fmt: skip
    assert await api.usage(person) == ObjectUsage(files=2, bytes=166)
    await create_s3_object_store(worker_engine, org_id, **seaweed).release(first)
    assert await api.usage(person) == ObjectUsage(files=1, bytes=58)
    with pytest.raises(TypeError, match="MaskedText"):
        await api.put(b"c", mime="text/plain", privacy_class="ORG",
                      display_name="Priya Sen payslip.pdf")  # type: ignore[arg-type]  # fmt: skip


async def test_a_block_needs_a_known_reason_and_an_engine(
    api_engine: AsyncEngine, worker_engine: AsyncEngine, seaweed: dict[str, str]
) -> None:
    org_id = uuid.uuid4()
    object_id = await create_s3_object_store(api_engine, org_id, **seaweed).put(
        b"locked.pdf " + secrets.token_bytes(8), mime="application/pdf", privacy_class="ORG"
    )
    scanner = create_s3_object_store(worker_engine, org_id, roles=("scanner",), **seaweed)
    with pytest.raises(ValueError, match="reason"):
        await scanner.record_verdict(object_id, "blocked", move_to="ut-documents", engine=ENGINE)
    with pytest.raises(ValueError, match="engine"):
        await scanner.record_verdict(
            object_id, "blocked", move_to="ut-documents", engine="clam av", reason="encrypted"
        )
    await scanner.record_verdict(
        object_id, "blocked", move_to="ut-documents", engine=ENGINE, reason="encrypted"
    )


async def test_a_blocked_object_is_never_read_back(
    api_engine: AsyncEngine, worker_engine: AsyncEngine, seaweed: dict[str, str], tmp_path: Path
) -> None:
    """#90: an object the scanner blocked must not reach ingestion or a download."""
    org_id = uuid.uuid4()
    stores = [
        (create_s3_object_store(api_engine, org_id, **seaweed),
         create_s3_object_store(worker_engine, org_id, roles=("scanner",), **seaweed)),
        (LocalObjectStore(api_engine, org_id, tmp_path),
         LocalObjectStore(worker_engine, org_id, tmp_path, roles=("scanner",))),
    ]  # fmt: skip
    for api, scanner in stores:
        object_id = await api.put(b"EICAR " + secrets.token_bytes(8), mime="text/plain",
                                  privacy_class="ORG")  # fmt: skip
        await scanner.record_verdict(
            object_id, "blocked", move_to="ut-documents", engine=ENGINE, reason="malware"
        )
        with pytest.raises(PermissionError, match="blocked"):
            await api.get(object_id)


async def test_a_pending_object_is_not_read_until_the_scan_is_clean(
    api_engine: AsyncEngine, worker_engine: AsyncEngine, tmp_path: Path
) -> None:
    """#93: ingestion waits for a verdict; only the scan job may read a pending object."""
    org_id = uuid.uuid4()
    api = LocalObjectStore(api_engine, org_id, tmp_path)
    scanner = LocalObjectStore(worker_engine, org_id, tmp_path, roles=("scanner",))
    data = b"Supply Code " + secrets.token_bytes(8)
    object_id = await api.put(data, mime="text/plain", privacy_class="ORG")
    with pytest.raises(ScanPending):
        await api.get(object_id)
    assert await scanner.get_for_scan(object_id) == data
    await scanner.record_verdict(object_id, "clean", move_to="ut-documents", engine=ENGINE)
    assert await api.get(object_id) == data


async def test_only_the_scanner_role_reads_unscanned_bytes(
    api_engine: AsyncEngine, tmp_path: Path
) -> None:
    store = LocalObjectStore(api_engine, uuid.uuid4(), tmp_path)  # no scanner role
    object_id = await store.put(b"waiting " + secrets.token_bytes(8), mime="text/plain",
                                privacy_class="ORG")  # fmt: skip
    with pytest.raises(PermissionError, match="scanner"):
        await store.get_for_scan(object_id)


async def test_a_wrong_size_is_refused_before_the_body_is_read(
    api_engine: AsyncEngine, seaweed: dict[str, str], client: S3Client
) -> None:
    store = create_s3_object_store(api_engine, uuid.uuid4(), roles=("scanner",), **seaweed)
    data = b"Supply Code amendment 5 " + secrets.token_bytes(8)
    object_id = await store.put(data, mime="text/plain", privacy_class="ORG")
    client.put_object(Bucket="ut-quarantine", Key=key_of(data), Body=data + b" and more")
    with pytest.raises(ValueError, match="size"):
        await _scan(store).get_for_scan(object_id)


async def test_concurrent_puts_of_one_file_make_one_row(
    api_engine: AsyncEngine, migrated_engine: Engine, seaweed: dict[str, str]
) -> None:
    org_id, data = uuid.uuid4(), b"Tariff order " + secrets.token_bytes(8)
    store = create_s3_object_store(api_engine, org_id, **seaweed)
    ids = await asyncio.gather(
        *(store.put(data, mime="text/plain", privacy_class="ORG") for _ in range(6))
    )
    assert len(set(ids)) == 1
    assert count_rows(migrated_engine, org_id) == 1


async def test_retention_sweep_releases_only_expired_unheld_objects(
    api_engine: AsyncEngine, worker_engine: AsyncEngine, seaweed: dict[str, str], client: S3Client
) -> None:
    org_id, now = uuid.uuid4(), datetime.now(UTC)
    api = create_s3_object_store(api_engine, org_id, roles=("scanner",), **seaweed)
    admin = create_s3_object_store(api_engine, org_id, roles=("security_admin",), **seaweed)
    janitor = create_s3_object_store(worker_engine, org_id, **seaweed)
    files = {name: b"%s %s" % (name.encode(), secrets.token_hex(4).encode())
             for name in ("expired", "held", "future", "forever")}  # fmt: skip
    until = {"expired": now - timedelta(days=1), "held": now - timedelta(days=2),
             "future": now + timedelta(days=1), "forever": None}  # fmt: skip
    ids = {n: await api.put(d, mime="text/plain", privacy_class="ORG", retention_until=until[n])
           for n, d in files.items()}  # fmt: skip
    await admin.set_legal_hold(ids["held"], True)
    assert await janitor.release_expired(now) == 1
    assert not exists(client, "ut-quarantine", key_of(files["expired"]))
    with pytest.raises(LookupError):
        await api.get(ids["expired"])
    for kept in ("held", "future", "forever"):
        assert await _scan(api).get_for_scan(ids[kept]) == files[kept]
    assert await janitor.release_expired(now) == 0
    with pytest.raises(ValueError, match="limit"):
        await janitor.release_expired(now, limit=0)
    with pytest.raises(ValueError, match="aware"):
        await janitor.release_expired(datetime(2026, 12, 18))  # noqa: DTZ001 - the point


async def test_the_scan_job_judges_only_its_own_orgs_uploads(
    api_engine: AsyncEngine, worker_engine: AsyncEngine, seaweed: dict[str, str], client: S3Client
) -> None:
    org_id, other_org = uuid.uuid4(), uuid.uuid4()
    api = create_s3_object_store(api_engine, org_id, **seaweed)
    ok_data, bad_data = b"fine " + secrets.token_bytes(8), b"x" + EICAR + secrets.token_bytes(8)
    ok = await api.put(ok_data, mime="text/plain", privacy_class="ORG")
    bad = await api.put(bad_data, mime="text/plain", privacy_class="ORG")
    theirs = await create_s3_object_store(api_engine, other_org, **seaweed).put(
        b"theirs " + secrets.token_bytes(8), mime="text/plain", privacy_class="ORG"
    )
    scanner = create_s3_object_store(worker_engine, org_id, roles=("scanner",), **seaweed)
    assert {p.id for p in await scanner.pending()} == {ok, bad}
    assert await scan_uploads(_scan(scanner), FakeVirusScanner()) == (1, 1)
    assert exists(client, "ut-documents", key_of(ok_data))
    assert exists(client, "ut-quarantine", key_of(bad_data))
    assert await api.download_link(bad) is None
    assert await scanner.pending() == []
    other = create_s3_object_store(worker_engine, other_org, roles=("scanner",), **seaweed)
    assert [p.id for p in await other.pending()] == [theirs]
