"""FakeObjectStore follows the same lifecycle rules as the S3 and folder adapters."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from utinix.vault.fakes import FakeObjectStore
from utinix.vault.ports import ManagedObjectStore, ScanPending

ENGINE = "clamav:1.4/27512"


async def test_fake_lifecycle_matches_the_adapters() -> None:
    store: ManagedObjectStore = FakeObjectStore()
    org_file = await store.put(b"tariff order", mime="text/plain", privacy_class="ORG")
    personal = await store.put(b"leave record", mime="text/plain", privacy_class="PER")
    assert await store.download_link(org_file) is None  # not scanned yet
    await store.record_verdict(org_file, "clean", move_to="ut-documents", engine=ENGINE)
    await store.record_verdict(personal, "clean", move_to="ut-user-files", engine=ENGINE)
    assert await store.download_link(org_file, seconds=60) is not None
    assert await store.download_link(personal) is None
    with pytest.raises(ValueError, match="final"):
        await store.record_verdict(
            org_file, "blocked", move_to="ut-documents", engine=ENGINE, reason="malware"
        )
    await store.set_legal_hold(org_file, True)
    with pytest.raises(PermissionError):
        await store.release(org_file)
    await store.set_legal_hold(org_file, False)
    assert await store.release(org_file)
    with pytest.raises(LookupError):
        await store.get(org_file)


async def test_fake_refuses_blocked_objects_and_sweeps_expired_ones() -> None:
    store = FakeObjectStore()
    now = datetime(2026, 12, 18, tzinfo=UTC)
    blocked = await store.put(b"eicar", mime="text/plain", privacy_class="ORG")
    await store.record_verdict(
        blocked, "blocked", move_to="ut-documents", engine=ENGINE, reason="malware"
    )
    with pytest.raises(PermissionError, match="blocked"):
        await store.get(blocked)
    expired = await store.put(b"old", mime="text/plain", privacy_class="ORG",
                              retention_until=now - timedelta(days=1))  # fmt: skip
    held = await store.put(b"held", mime="text/plain", privacy_class="ORG",
                           retention_until=now - timedelta(days=2))  # fmt: skip
    kept = await store.put(b"new", mime="text/plain", privacy_class="ORG",
                           retention_until=now + timedelta(days=1))  # fmt: skip
    for each in (expired, held, kept):
        await store.record_verdict(each, "clean", move_to="ut-documents", engine=ENGINE)
    await store.set_legal_hold(held, True)
    assert await store.release_expired(now) == 1
    with pytest.raises(LookupError):
        await store.get(expired)
    assert await store.get(held) == b"held"
    assert await store.get(kept) == b"new"


async def test_get_waits_for_a_clean_scan_but_the_scan_job_may_read() -> None:
    store = FakeObjectStore()
    waiting = await store.put(b"notes", mime="text/plain", privacy_class="ORG")
    with pytest.raises(ScanPending):
        await store.get(waiting)
    assert await store.get_for_scan(waiting) == b"notes"
    await store.record_verdict(waiting, "clean", move_to="ut-documents", engine=ENGINE)
    assert await store.get(waiting) == b"notes"
    bad = await store.put(b"eicar", mime="text/plain", privacy_class="ORG")
    await store.record_verdict(
        bad, "blocked", move_to="ut-documents", engine=ENGINE, reason="malware"
    )
    with pytest.raises(PermissionError):
        await store.get_for_scan(bad)
