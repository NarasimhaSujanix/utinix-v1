"""Vault's public surface: the only way other layers get Vault adapters.

Owner: Vault (Indra).
"""

from __future__ import annotations

import base64
import binascii
import uuid
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Final, Literal, cast

from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from utinix.vault.internal.artifacts import PostgresArtifactRepository
from utinix.vault.internal.attachments import PostgresAttachmentRepository
from utinix.vault.internal.audit import PostgresAuditRepository
from utinix.vault.internal.audit_outbox import PostgresAuditOutbox
from utinix.vault.internal.audit_reader import (
    PostgresAuditReader,
    PostgresStaffDirectory,
    PostgresTraceStore,
)
from utinix.vault.internal.chat_files import PostgresChatFileStore
from utinix.vault.internal.chunks import PostgresChunkRepository
from utinix.vault.internal.collections import PostgresCollectionAdmin
from utinix.vault.internal.connections import PostgresConnectionStore
from utinix.vault.internal.conversations import (
    PostgresChatRepository,
    PostgresMessageRepository,
)
from utinix.vault.internal.crypto import KeyEncryptionKey
from utinix.vault.internal.departments import PostgresDepartmentDirectory
from utinix.vault.internal.files import PostgresFileSpace
from utinix.vault.internal.gateway_requests import (
    PostgresGatewayRequestReader,
    PostgresGatewayRequestRepository,
)
from utinix.vault.internal.held import PostgresHeldReview
from utinix.vault.internal.identity import PostgresSessionStore
from utinix.vault.internal.ingestion import (
    PostgresIngestionQueue,
    PostgresKnowledgeIntake,
)
from utinix.vault.internal.knowledge import PostgresKnowledgeReader
from utinix.vault.internal.monitoring import PostgresMonitoringStore
from utinix.vault.internal.objects import LocalObjectStore, S3ObjectStore, ensure_buckets, s3_client
from utinix.vault.internal.policy_changes import PostgresPolicyChanges
from utinix.vault.internal.policy_values import PostgresPolicyValueReader
from utinix.vault.internal.readings import PostgresReadingReview, PostgresReadingStore
from utinix.vault.internal.retrieval import PostgresRetrieval
from utinix.vault.internal.scanning import ClamdScanner, scan_pending
from utinix.vault.internal.shield_decisions import PostgresShieldDecisionRepository
from utinix.vault.internal.siem_feed import PostgresAuditFeed
from utinix.vault.internal.suggestions import PostgresKnowledgeSuggestions
from utinix.vault.internal.tool_policy import PostgresToolPolicyStore
from utinix.vault.internal.weave_events import PostgresMessageEventBuffer, PostgresWorkflowStepLog
from utinix.vault.ports import (
    ArtifactRepository,
    AttachmentRepository,
    AuditFeed,
    AuditOutbox,
    AuditReader,
    AuditRepository,
    ChatFileStore,
    ChatRepository,
    ChunkRepository,
    CollectionAdmin,
    ConnectionStore,
    DepartmentDirectory,
    FileSpace,
    GatewayRequestReader,
    GatewayRequestRepository,
    HeldReview,
    HeldVersions,
    IngestionQueue,
    KnowledgeIntake,
    KnowledgeReader,
    KnowledgeSuggestions,
    ManagedObjectStore,
    MessageEventBuffer,
    MessageRepository,
    MonitoringStore,
    ObjectStore,
    PolicyChanges,
    PolicyValueReader,
    ReadingReview,
    ReadingStore,
    RetrievalPort,
    ScannerStore,
    SessionStore,
    ShieldDecisionRepository,
    StaffDirectory,
    ToolPolicyStore,
    TraceStore,
    VirusScanner,
    WorkflowStepLog,
)

LOCK_TIMEOUT_MS: Final = 5_000  # a row or DDL lock is waited for this long, never forever
STATEMENT_TIMEOUT_MS: Final = 120_000  # per statement; retrieval sets its own, shorter one


def create_engine(
    database_url: str,
    *,
    lock_timeout_ms: int = LOCK_TIMEOUT_MS,
    statement_timeout_ms: int = STATEMENT_TIMEOUT_MS,
) -> AsyncEngine:
    """An async engine for the `utinix` database, as a user in `utinix_api` or `utinix_worker`.

    Every session carries `lock_timeout` and `statement_timeout` (#88): nothing waits forever.
    """
    limits = {"lock_timeout": lock_timeout_ms, "statement_timeout": statement_timeout_ms}
    for name, value in limits.items():
        if type(value) is not int or value < 0:
            raise ValueError(f"{name} must be a whole number of milliseconds, 0 or more")
    given = make_url(database_url).query.get("options", ())
    options = [given] if isinstance(given, str) else list(given)
    options += [f"-c {name}={value}" for name, value in limits.items()]  # libpq: last one wins
    return create_async_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=5,
        connect_args={"options": " ".join(options)},
    )


def create_retrieval(engine: AsyncEngine) -> RetrievalPort:
    return PostgresRetrieval(engine)


def create_chunk_repository(engine: AsyncEngine) -> ChunkRepository:
    """For Lens and Relay workers. The engine's user must be in `utinix_worker`."""
    return PostgresChunkRepository(engine)


def create_held_versions(engine: AsyncEngine) -> HeldVersions:
    """Where the Lens worker keeps a document it must not publish (ADR 0032). The engine's
    user must be in `utinix_worker`."""
    return PostgresChunkRepository(engine)


def create_held_review(engine: AsyncEngine) -> HeldReview:
    """Held ingestions for the people who decide them (ADR 0032). The engine's user must be
    in `utinix_api`; each call takes the verified caller, and the database checks the roles."""
    return PostgresHeldReview(engine)


def create_collection_admin(engine: AsyncEngine) -> CollectionAdmin:
    """Knowledge collections for the admin console (AD-KN-01/02/03). The engine's user must be
    in `utinix_api`; each call takes the verified caller, and row-level security decides."""
    return PostgresCollectionAdmin(engine)


def create_knowledge_reader(engine: AsyncEngine) -> KnowledgeReader:
    """The knowledge collections an employee may read in chat, by audience. The engine's user
    must be in `utinix_api`; each call takes the verified caller, and row-level security shows
    only collections whose audience overlaps the caller's groups (I-5)."""
    return PostgresKnowledgeReader(engine)


def create_monitoring_store(engine: AsyncEngine) -> MonitoringStore:
    """Usage totals and feedback review for the admin console (AD-MO-01). The engine's user must
    be in `utinix_api`; each call takes the verified caller, and the database checks its roles."""
    return PostgresMonitoringStore(engine)


def create_reading_store(engine: AsyncEngine, org_id: uuid.UUID) -> ReadingStore:
    """Where the Lens worker keeps how well each file was read. The engine's user must be in
    `utinix_worker`."""
    return PostgresReadingStore(engine, org_id)


def create_reading_review(engine: AsyncEngine) -> ReadingReview:
    """Read Quality for the people who answer it. The engine's user must be in `utinix_api`;
    each call takes the verified caller, and the database checks the roles."""
    return PostgresReadingReview(engine)


def create_knowledge_suggestions(engine: AsyncEngine) -> KnowledgeSuggestions:
    """Files employees send in for a collection, and a knowledge owner's answer (ADR 0042). The
    engine's user must be in `utinix_api`; each call takes the verified caller, and the database
    decides who may send, see and approve (I-5, I-8)."""
    return PostgresKnowledgeSuggestions(engine)


def create_gateway_request_repository(
    engine: AsyncEngine, org_id: uuid.UUID
) -> GatewayRequestRepository:
    """Conduit's request-log sink. The engine's user must be in `utinix_api`."""
    return PostgresGatewayRequestRepository(engine, org_id)


def create_shield_decision_repository(
    engine: AsyncEngine, org_id: uuid.UUID
) -> ShieldDecisionRepository:
    """Shield's decision-log sink (AD-SF-11). The engine's user must be in `utinix_api`."""
    return PostgresShieldDecisionRepository(engine, org_id)


def create_policy_value_reader(engine: AsyncEngine, org_id: uuid.UUID) -> PolicyValueReader:
    """Read-only access to the org's current policy values (I-9). The `utinix_api` engine."""
    return PostgresPolicyValueReader(engine, org_id)


def create_policy_changes(engine: AsyncEngine) -> PolicyChanges:
    """Four-eyes changes to policy values, Shield's custom patterns among them (I-9, #779). The
    `utinix_api` engine; the database checks the roles and the second admin."""
    return PostgresPolicyChanges(engine)


def create_gateway_request_reader(engine: AsyncEngine) -> GatewayRequestReader:
    """Conduit's request log for the admin console. The engine's user must be in `utinix_api`;
    each call takes the verified caller, and row-level security decides what it sees."""
    return PostgresGatewayRequestReader(engine)


def create_department_directory(engine: AsyncEngine) -> DepartmentDirectory:
    """The org's department codes for the LiteLLM team sync (#577); runs as `utinix_api`."""
    return PostgresDepartmentDirectory(engine)


def create_audit_repository(audit_engine: AsyncEngine) -> AuditRepository:
    """Writer for the separate `utinix_audit` database; the user must be in `utinix_audit_writer`.

    Build `audit_engine` with `create_engine(audit_database_url)`: a different database and
    login from the application engine.
    """
    return PostgresAuditRepository(audit_engine)


def create_audit_outbox(engine: AsyncEngine, actor_hmac: Callable[[str], str]) -> AuditOutbox:
    """Admin decisions waiting to reach the audit trail. The `utinix_worker` engine; `actor_hmac`
    is the keyed hash the API puts in its own audit rows."""
    return PostgresAuditOutbox(engine, actor_hmac)


def create_audit_feed(audit_engine: AsyncEngine) -> AuditFeed:
    """The SIEM shipper's reader for `utinix_audit`; the user must be in `utinix_audit_shipper`."""
    return PostgresAuditFeed(audit_engine)


def create_audit_reader(audit_engine: AsyncEngine) -> AuditReader:
    """The audit log's reader; the user must be in `utinix_auditor` (read only, RLS by org)."""
    return PostgresAuditReader(audit_engine)


def create_trace_store(engine: AsyncEngine) -> TraceStore:
    """Request-log and Shield-decision reads for a trace. The engine's user is in `utinix_api`."""
    return PostgresTraceStore(engine)


def create_staff_directory(engine: AsyncEngine) -> StaffDirectory:
    """Display names by user id, for audit labels. The engine's user must be in `utinix_api`."""
    return PostgresStaffDirectory(engine)


def create_chat_repository(engine: AsyncEngine) -> ChatRepository:
    """For Weave. The engine's user must be in `utinix_api`."""
    return PostgresChatRepository(engine)


def create_message_repository(engine: AsyncEngine) -> MessageRepository:
    """For Weave. Text is `MaskedText` only (I-6). The engine's user must be in `utinix_api`."""
    return PostgresMessageRepository(engine)


def create_ingestion_queue(
    engine: AsyncEngine, org_id: uuid.UUID, roles: Sequence[str] = ()
) -> IngestionQueue:
    """Lens's job queue for one organisation.

    The API's engine is in `utinix_api` and passes the caller's roles (creating and reading jobs
    needs `knowledge_owner` or `platform_admin`); the worker's engine is in `utinix_worker`.
    """
    return PostgresIngestionQueue(engine, org_id, roles)


def create_knowledge_intake(
    engine: AsyncEngine, org_id: uuid.UUID, roles: Sequence[str] = ()
) -> KnowledgeIntake:
    """Collections and family documents. The worker (`utinix_worker`) uses all of it; the API
    (`utinix_api`, with a knowledge owner's roles) only looks collections up."""
    return PostgresKnowledgeIntake(engine, org_id, roles)


def create_object_store(engine: AsyncEngine, org_id: uuid.UUID, root: Path) -> ObjectStore:
    """Uploads on a local folder, recorded in `storage.stored_object` (P0, one machine).

    Uploading needs `utinix_api` (new objects land in `ut-quarantine`); reading works for
    `utinix_api` and `utinix_worker`.
    """
    return LocalObjectStore(engine, org_id, root)


def create_session_store(engine: AsyncEngine) -> SessionStore:
    """Keystone's sessions. The engine's user must be in `utinix_api`."""
    return PostgresSessionStore(engine)


def create_s3_object_store(  # noqa: PLR0913 - connection settings plus the caller's roles
    engine: AsyncEngine,
    org_id: uuid.UUID,
    *,
    endpoint_url: str,
    access_key: str,
    secret_key: str,
    roles: Sequence[str] = (),
) -> ManagedObjectStore:
    """Uploads in SeaweedFS (S3 API), recorded in `storage.stored_object` (ADR 0014).

    `roles` are request-context roles: `scanner` for the scan job, `security_admin` for legal
    holds. They only work together with the database login that allows them."""
    client = s3_client(endpoint_url, access_key, secret_key)
    return S3ObjectStore(engine, org_id, client, roles)


def create_scanner_store_from_env(
    engine: AsyncEngine, org_id: uuid.UUID, env: Mapping[str, str], default_root: Path
) -> ScannerStore:
    """The scan job's store: `utinix_worker` with the `scanner` role. The only way to get a
    store that may read an object before its scan verdict."""
    store = create_object_store_from_env(engine, org_id, env, default_root, roles=("scanner",))
    return cast("ScannerStore", store)


OBJECT_STORE_ENV: Final = "UTINIX_OBJECT_STORE"
ObjectStoreKind = Literal["seaweedfs", "local"]
OBJECT_STORE_KINDS: Final[frozenset[str]] = frozenset({"seaweedfs", "local"})


def object_store_kind(env: Mapping[str, str]) -> ObjectStoreKind:
    """Where uploads are kept: `UTINIX_OBJECT_STORE` is `seaweedfs` or `local`.

    Unset, the old rule still holds (SeaweedFS when `UTINIX_S3_ENDPOINT` is set, otherwise
    the local folder), so a deployment that predates the setting keeps working. Any other
    value is an error, never a guess. `seaweedfs` needs `UTINIX_S3_ENDPOINT`,
    `UTINIX_S3_ACCESS_KEY` and `UTINIX_S3_SECRET_KEY`; a half-set S3 config is an error,
    never a silent fall back to local disk."""
    chosen = env.get(OBJECT_STORE_ENV, "").strip().lower()
    if chosen and chosen not in OBJECT_STORE_KINDS:
        raise ValueError(f"{OBJECT_STORE_ENV} must be seaweedfs or local")
    if not chosen:
        chosen = "seaweedfs" if env.get("UTINIX_S3_ENDPOINT", "") else "local"
    if chosen == "seaweedfs":
        if not env.get("UTINIX_S3_ENDPOINT", ""):
            raise ValueError(f"{OBJECT_STORE_ENV}=seaweedfs: set UTINIX_S3_ENDPOINT")
        if not env.get("UTINIX_S3_ACCESS_KEY", "") or not env.get("UTINIX_S3_SECRET_KEY", ""):
            raise ValueError("SeaweedFS: set UTINIX_S3_ACCESS_KEY and UTINIX_S3_SECRET_KEY")
        return "seaweedfs"
    return "local"


def create_object_store_from_env(
    engine: AsyncEngine,
    org_id: uuid.UUID,
    env: Mapping[str, str],
    default_root: Path,
    roles: Sequence[str] = (),
) -> ManagedObjectStore:
    """The store `object_store_kind` picks: SeaweedFS (S3 API) or the local folder.
    With `UTINIX_OBJECT_STORE=local` the S3 settings are ignored."""
    if object_store_kind(env) == "local":
        return LocalObjectStore(engine, org_id, default_root, roles)
    return create_s3_object_store(
        engine,
        org_id,
        endpoint_url=env["UTINIX_S3_ENDPOINT"],
        access_key=env["UTINIX_S3_ACCESS_KEY"],
        secret_key=env["UTINIX_S3_SECRET_KEY"],
        roles=roles,
    )


def prepare_object_buckets(*, endpoint_url: str, access_key: str, secret_key: str) -> list[str]:
    """Create the missing `ut-*` buckets (development and tests). Returns those created."""
    return ensure_buckets(s3_client(endpoint_url, access_key, secret_key))


def create_kek_from_env(env: Mapping[str, str]) -> KeyEncryptionKey:
    """The key-encryption key for `RST` columns (ADR 0013 rule 4).

    `UTINIX_VAULT_KEK` is 32 random bytes in base64 (a deployment secret, e.g. from
    `python -c "import os,base64;print(base64.b64encode(os.urandom(32)).decode())"`);
    `UTINIX_VAULT_KEK_ID` names it (default `local-1`). There is no built-in default key: a
    missing or malformed KEK is an error, never a fall back to plaintext.
    """
    raw = env.get("UTINIX_VAULT_KEK", "")
    if not raw:
        raise ValueError("UTINIX_VAULT_KEK is not set")
    try:
        key = base64.b64decode(raw, validate=True)
    except binascii.Error:
        raise ValueError("UTINIX_VAULT_KEK must be base64") from None
    return KeyEncryptionKey(key, env.get("UTINIX_VAULT_KEK_ID", "local-1"))


def create_connection_store(engine: AsyncEngine, kek: KeyEncryptionKey) -> ConnectionStore:
    """Connector connections. The `utinix_api` engine for people, `utinix_worker` for Relay."""
    return PostgresConnectionStore(engine, kek)


def create_attachment_repository(engine: AsyncEngine) -> AttachmentRepository:
    """Chat-attached documents (ADR 0023). For the API, pass a `utinix_api` engine; for the
    Lens worker, pass a `utinix_worker` engine. The adapter is one class; the role decides
    which methods make sense to call."""
    return PostgresAttachmentRepository(engine)


def create_artifact_repository(engine: AsyncEngine) -> ArtifactRepository:
    """Document and Code artifacts (ADR 0029). `utinix_api` engine; bodies are stored in
    Postgres with their version row. Matches ``FakeArtifactRepository`` behaviour-for-behaviour."""
    return PostgresArtifactRepository(engine)


def create_chat_file_store(engine: AsyncEngine, org_id: uuid.UUID | None = None) -> ChatFileStore:
    """Chunks of chat files, for the Lens file flow (migration 0027). The API passes a
    `utinix_api` engine and no organisation (each call names its caller); the Lens worker
    passes a `utinix_worker` engine and the one organisation it serves."""
    return PostgresChatFileStore(engine, org_id)


def create_tool_policy_store(engine: AsyncEngine) -> ToolPolicyStore:
    """Connector tool policy (#268). The `utinix_api` engine: people set their own, admins
    block for everyone, Conduit's gate reads the effective value on every tool call."""
    return PostgresToolPolicyStore(engine)


def create_message_event_buffer(engine: AsyncEngine) -> MessageEventBuffer:
    """Weave's 5-minute SSE replay buffer (#306). The `utinix_api` engine."""
    return PostgresMessageEventBuffer(engine)


def create_workflow_step_log(engine: AsyncEngine) -> WorkflowStepLog:
    """Weave's durable workflow log (#306), kept 180 days. The `utinix_api` engine."""
    return PostgresWorkflowStepLog(engine)


def create_file_space(
    engine: AsyncEngine, org_id: uuid.UUID, objects: ManagedObjectStore
) -> FileSpace:
    """People's own files and shares (Utinix Files). `utinix_api` for people; the trash purge runs
    on a `utinix_worker` engine. `objects` is the same organisation's object store."""
    return PostgresFileSpace(engine, org_id, objects)


def create_clamd_scanner(host: str, port: int = 3310) -> VirusScanner:
    """ClamAV's `clamd` over TCP (INSTREAM). Set its StreamMaxLength to the upload limit."""
    return ClamdScanner(host, port)


async def scan_uploads(
    store: ScannerStore, scanner: VirusScanner, limit: int = 50
) -> tuple[int, int]:
    """The scan job: verdicts for up to `limit` pending uploads; (clean, blocked). Run with a
    `utinix_worker` store built with `roles=("scanner",)`. A scanner outage raises
    `ScannerUnavailableError` and leaves the rest pending."""
    return await scan_pending(store, scanner, limit)
