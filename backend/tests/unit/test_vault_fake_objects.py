"""FakeObjectStore follows the same lifecycle rules as the S3 and folder adapters."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from utinix.vault.fakes import FakeObjectStore
from utinix.vault.ports import ManagedObjectStore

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
    await store.set_legal_hold(held, True)
    assert await store.release_expired(now) == 1
    with pytest.raises(LookupError):
        await store.get(expired)
    assert await store.get(held) == b"held"
    assert await store.get(kept) == b"new"
