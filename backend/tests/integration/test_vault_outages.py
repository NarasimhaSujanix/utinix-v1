"""#86 on real drivers: an unreachable database or object store is a retryable
`ConnectionError`, so Lens retries the job instead of quarantining a good document."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault.api import (
    create_engine,
    create_ingestion_queue,
    create_knowledge_intake,
    create_object_store,
    create_s3_object_store,
)

pytestmark = pytest.mark.integration

NOWHERE = "postgresql+psycopg://nobody:nothing@127.0.0.1:9/utinix"  # port 9: nothing listens


@pytest.fixture
async def dead_engine() -> AsyncIterator[AsyncEngine]:
    engine = create_engine(NOWHERE)
    yield engine
    await engine.dispose()


async def test_a_database_outage_is_a_connection_error(
    dead_engine: AsyncEngine, tmp_path: Path
) -> None:
    org = uuid.uuid4()
    with pytest.raises(ConnectionError, match="database"):
        await create_ingestion_queue(dead_engine, org, ("knowledge_owner",)).find_by_key("k")
    with pytest.raises(ConnectionError, match="database"):
        await create_knowledge_intake(dead_engine, org).collection("safety")
    with pytest.raises(ConnectionError, match="database"):
        await create_object_store(dead_engine, org, tmp_path).get(uuid.uuid4())


async def test_an_object_store_outage_is_a_connection_error(api_engine: AsyncEngine) -> None:
    store = create_s3_object_store(
        api_engine, uuid.uuid4(), endpoint_url="http://127.0.0.1:9",
        access_key="nobody", secret_key="not-a-secret",  # noqa: S106 - unreachable endpoint
    )  # fmt: skip
    with pytest.raises(ConnectionError, match="object store"):
        await store.put(b"Safety SOP", mime="text/plain", privacy_class="ORG")
