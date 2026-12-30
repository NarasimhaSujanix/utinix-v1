"""The scan job and the clamd client (ADR 0014): nothing leaves quarantine unscanned."""

from __future__ import annotations

import uuid

import pytest

from utinix.vault import api as vault
from utinix.vault.fakes import EICAR, FakeObjectStore, FakeVirusScanner
from utinix.vault.ports import ObjectOwner, ScannerUnavailableError

OWNER = ObjectOwner("message", uuid.uuid4())


async def test_clean_uploads_move_to_their_bucket_and_eicar_is_blocked() -> None:
    store, scanner = FakeObjectStore(), FakeVirusScanner()
    mine = await store.put(b"notes", mime="text/plain", privacy_class="PER", owner=OWNER)
    doc = await store.put(b"policy", mime="text/plain", privacy_class="ORG")
    bad = await store.put(b"x" + EICAR, mime="text/plain", privacy_class="PER", owner=OWNER)
    assert await vault.scan_uploads(store, scanner) == (2, 1)
    assert (store.buckets[mine], store.status[mine]) == ("ut-user-files", "clean")
    assert (store.buckets[doc], store.status[doc]) == ("ut-documents", "clean")
    assert (store.buckets[bad], store.status[bad], store.reasons[bad]) == (
        "ut-quarantine", "blocked", "malware"
    )  # fmt: skip
    assert await store.pending() == []


async def test_a_scanner_outage_judges_nothing() -> None:
    store = FakeObjectStore()
    waiting = await store.put(b"notes", mime="text/plain", privacy_class="PER", owner=OWNER)
    with pytest.raises(ScannerUnavailableError):
        await vault.scan_uploads(store, FakeVirusScanner(up=False))
    assert store.status[waiting] == "pending"


async def test_a_personal_upload_with_no_owner_yet_is_a_users_file() -> None:
    store = FakeObjectStore()
    upload = await store.put(b"my notes", mime="text/plain", privacy_class="PER")
    knowledge = await store.put(b"policy", mime="text/plain", privacy_class="ORG")
    assert await vault.scan_uploads(store, FakeVirusScanner()) == (2, 0)
    assert store.buckets[upload] == "ut-user-files"
    assert store.buckets[knowledge] == "ut-documents"


async def test_a_file_in_someones_file_space_is_a_users_file() -> None:
    """Utinix Files: a clean file owned by `user_space` goes to `ut-user-files`, never with the
    knowledge documents."""
    store = FakeObjectStore()
    mine = await store.put(
        b"report", mime="text/plain", privacy_class="PER",
        owner=ObjectOwner("user_space", uuid.uuid4()),
    )  # fmt: skip
    assert await vault.scan_uploads(store, FakeVirusScanner()) == (1, 0)
    assert (store.buckets[mine], store.status[mine]) == ("ut-user-files", "clean")
