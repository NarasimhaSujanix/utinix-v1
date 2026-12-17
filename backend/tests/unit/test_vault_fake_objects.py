"""FakeObjectStore follows the same lifecycle rules as the S3 and folder adapters."""

from __future__ import annotations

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
