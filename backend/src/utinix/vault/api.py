"""Vault's public surface: the only way other layers get Vault adapters.

Owner: Vault (Indra).
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from utinix.vault.internal.audit import PostgresAuditRepository
from utinix.vault.internal.chunks import PostgresChunkRepository
from utinix.vault.internal.gateway_requests import PostgresGatewayRequestRepository
from utinix.vault.internal.retrieval import PostgresRetrieval
from utinix.vault.ports import (
    AuditRepository,
    ChunkRepository,
    GatewayRequestRepository,
    RetrievalPort,
)


def create_engine(database_url: str) -> AsyncEngine:
    """An async engine for the `utinix` database, as a user in `utinix_api` or `utinix_worker`."""
    return create_async_engine(database_url, pool_pre_ping=True, pool_size=10, max_overflow=5)


def create_retrieval(engine: AsyncEngine) -> RetrievalPort:
    return PostgresRetrieval(engine)


def create_chunk_repository(engine: AsyncEngine) -> ChunkRepository:
    """For Lens and Relay workers. The engine's user must be in `utinix_worker`."""
    return PostgresChunkRepository(engine)


def create_gateway_request_repository(
    engine: AsyncEngine, org_id: uuid.UUID
) -> GatewayRequestRepository:
    """Conduit's request-log sink. The engine's user must be in `utinix_api`."""
    return PostgresGatewayRequestRepository(engine, org_id)


def create_audit_repository(audit_engine: AsyncEngine) -> AuditRepository:
    """Writer for the separate `utinix_audit` database; the user must be in `utinix_audit_writer`.

    Build `audit_engine` with `create_engine(audit_database_url)`: a different database and
    login from the application engine.
    """
    return PostgresAuditRepository(audit_engine)
