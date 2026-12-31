"""Start-up for the API process: builds the real adapters and serves ``utinix.api``.

It sits outside the ``utinix`` package on purpose. The module walls (import-linter) keep
drivers and HTTP inside their layers, even indirectly, so ``utinix.api`` cannot construct a
Vault engine or the Cortex client. This module is the one place that does, and then hands the
adapters to ``utinix.api.app.create_app`` through ports.

Owner: Bedrock (Lourdu Raju).
"""

from __future__ import annotations

import contextlib
import logging
import os
import secrets
import stat
import uuid
from collections.abc import Callable, Mapping, Sequence
from datetime import timedelta
from pathlib import Path

from utinix import __version__
from utinix.api.app import create_app
from utinix.api.dev_identity import dev_principal_from_env
from utinix.api.files import FileServices
from utinix.api.gateway_admin import GatewayAdmin, ProxyPin
from utinix.api.lens_adapters import VaultJobStore, build_api_deps
from utinix.api.shield_adapters import VaultDecisionSink
from utinix.api.wiring import (
    ChatServices,
    CortexSafetyClassifier,
    ManifestSources,
    UtcClock,
    answer_format_from_env,
)
from utinix.conduit.api import Gateway, department_keys_from_file
from utinix.conduit.config import GatewayConfig, general_route
from utinix.conduit.ports import AliasPricing, PricingLookup
from utinix.cortex.catalogue import Catalogue, load_catalogue
from utinix.cortex.client import VLLMCortex
from utinix.keystone import (
    ADMIN_ROLES,
    CONSOLE,
    WORKSPACE,
    AppPolicy,
    Keystone,
    KeystoneConfig,
    Principal,
    level_from_name,
)
from utinix.lens.api import IngestionDeps, JobStorePort
from utinix.pulse import PulseSettings, configure
from utinix.pulse.alerts import ALERTMANAGER_URL, PROMETHEUS_URL, AlertCentre, LocalAlertCentre
from utinix.relay.oidc import HttpOidcClient
from utinix.shield import api as shield
from utinix.shield.ports import DecisionRecord, DecisionSink, RailMode
from utinix.vault import api as vault
from utinix.vault.ports import (
    AuditReader,
    AuditRepository,
    CollectionAdmin,
    FileSpace,
    HeldReview,
    KnowledgeReader,
    KnowledgeSuggestions,
    MonitoringStore,
    ObjectStore,
    ReadingReview,
)
from utinix_server.flows import announce, file_flow
from utinix_server.gateway_engine import (
    KEYS_FILE_ENV,
    apply_gateway_engine,
    claude_enabled,
    proxy_auth,
)
from utinix_server.lens_worker import default_object_root
from utinix_server.litellm_config import pinned_settings

_log = logging.getLogger("utinix.server")

REPO = Path(__file__).resolve().parents[3]

_HMAC_KEY_BYTES = 32
# Owners (root plus the process user) may read; group and world must not.
_SECRET_BAD_PERMS = stat.S_IRWXG | stat.S_IRWXO


class StartupError(SystemExit):
    """Start-up is misconfigured in a way the operator must fix before serving a request."""


def _dev_identity_on(env: Mapping[str, str]) -> bool:
    """``UTINIX_DEV_IDENTITY=1`` means the server is running the dev loop on a workstation."""
    return env.get("UTINIX_DEV_IDENTITY") == "1"


def load_hmac_key(env: Mapping[str, str]) -> bytes:
    """Load the HMAC key from ``UTINIX_HMAC_KEY_FILE`` (fixes #73's key-rotates-on-restart bug).

    The audit's ``actor_hmac`` and Conduit's ``user_hmac`` both hash through this key; a key that
    changed on every restart broke the ability to link a user's rows across restarts.

    The file holds the raw 32-byte key. In dev (``UTINIX_DEV_IDENTITY=1``) a missing file is
    generated once and kept; outside dev a missing file refuses to start. A world-readable file
    is rejected either way (I-6-adjacent: a leaked HMAC key lets anyone forge audit actor rows).
    """
    file_env = env.get("UTINIX_HMAC_KEY_FILE", "").strip()
    if not file_env:
        if _dev_identity_on(env):
            msg = (
                "UTINIX_HMAC_KEY_FILE is not set. Dev identity needs a stable key path so "
                "actor_hmac does not change between restarts; set it to a path under "
                "~/.local/state/utinix-dev (cli/dev_chat.py does this automatically)."
            )
            raise StartupError(msg)
        msg = (
            "UTINIX_HMAC_KEY_FILE is not set. The HMAC key must live in a secret file so audit "
            "rows and gateway rows stay linkable across restarts; see docs/runbooks on HMAC."
        )
        raise StartupError(msg)
    path = Path(file_env)
    if not path.exists():
        if not _dev_identity_on(env):
            raise StartupError(f"UTINIX_HMAC_KEY_FILE {file_env!r} is missing")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(secrets.token_bytes(_HMAC_KEY_BYTES))
        with contextlib.suppress(OSError):
            path.chmod(0o600)  # Windows FS may not honour mode; dev only.
    try:
        mode = path.stat().st_mode
    except OSError as exc:
        raise StartupError(f"UTINIX_HMAC_KEY_FILE {file_env!r} cannot be read: {exc}") from exc
    if mode & _SECRET_BAD_PERMS and not _dev_identity_on(env):
        raise StartupError(
            f"UTINIX_HMAC_KEY_FILE {file_env!r} is readable by group or world; chmod 600 it"
        )
    data = path.read_bytes()
    if len(data) != _HMAC_KEY_BYTES:
        raise StartupError(
            f"UTINIX_HMAC_KEY_FILE {file_env!r} must hold {_HMAC_KEY_BYTES} raw bytes, "
            f"not {len(data)}"
        )
    return data


def audit_repository_from_env(env: Mapping[str, str]) -> AuditRepository | None:
    """Build the audit repository, or ``None`` when dev deliberately skips it.

    Non-dev must set ``UTINIX_AUDIT_DATABASE_URL``; a missing URL refuses to start, because CERT-In
    needs 180-day audit retention (I-11) and silently falling back to a no-op sink was the whole
    bug #73 fixes. Dev may omit it and log a one-line warning; the ``NoopAuditSink`` fallback in
    ``api.wiring`` still runs so the chat path works without the audit DB on a workstation.
    """
    url = env.get("UTINIX_AUDIT_DATABASE_URL", "").strip()
    if not url:
        if _dev_identity_on(env):
            _log.warning("server.audit.disabled")
            return None
        raise StartupError(
            "UTINIX_AUDIT_DATABASE_URL is not set. Audit is required outside dev identity (I-11)."
        )
    audit_engine = vault.create_engine(url)
    return vault.create_audit_repository(audit_engine)


def audit_reader_from_env(env: Mapping[str, str]) -> AuditReader | None:
    """The audit log's reader (Monitoring & audit > Audit log), or ``None``.

    ``UTINIX_AUDIT_READER_DATABASE_URL`` is a login in ``utinix_auditor`` on ``utinix_audit``:
    read only and separate from the writer, so a bug in the API cannot both write and read the
    trail with one login. Without it the audit log routes answer 503 and chat is unaffected.
    """
    url = env.get("UTINIX_AUDIT_READER_DATABASE_URL", "").strip()
    if not url:
        _log.info("server.audit_reader.disabled")
        return None
    return vault.create_audit_reader(vault.create_engine(url))


class DevLimits:
    """Dev-only ``GatewayPolicyPort``: fixed generous limits until Vault serves policy values."""

    async def get(self, key: str, scope: str) -> Mapping[str, object]:
        del scope
        if key != "gateway.limits":
            raise LookupError(key)
        return {
            "user_tokens_per_minute": 200_000,
            "user_burst_tokens": 200_000,
            "department_tokens_per_minute": 2_000_000,
            "department_burst_tokens": 2_000_000,
            "user_requests_per_minute": 30,  # POL-GW-01's default
        }


def _secret(env: Mapping[str, str], name: str) -> str | None:
    """``NAME`` from the environment, or the contents of the file named by ``NAME_FILE``."""
    path = env.get(f"{name}_FILE")
    if path:
        return Path(path).read_text(encoding="utf-8").strip() or None
    return env.get(name) or None


def keystone_config_from_env(env: Mapping[str, str]) -> KeystoneConfig | None:
    """Keystone's settings, or ``None`` when ``UTINIX_OIDC_ISSUER`` is not set (dev identity).

    The login-state key is new on each start unless ``UTINIX_STATE_KEY`` (hex) is set: a
    restart only cancels sign-ins in progress, never a session.
    """
    issuer = env.get("UTINIX_OIDC_ISSUER")
    if not issuer:
        return None
    needed = ("UTINIX_OIDC_CLIENT_ID", "UTINIX_OIDC_REDIRECT_URI", "UTINIX_ORG_ID")
    missing = [name for name in needed if not env.get(name)]
    if missing:
        raise ValueError(f"UTINIX_OIDC_ISSUER is set but {', '.join(missing)} is not")
    key = env.get("UTINIX_STATE_KEY")
    # One callback, or several separated by commas (the first is the default; the others are
    # the same API reached through a LAN proxy, one per web app's origin).
    redirects = [u.strip() for u in env["UTINIX_OIDC_REDIRECT_URI"].split(",") if u.strip()]
    return KeystoneConfig(
        issuer=issuer.rstrip("/"),
        client_id=env["UTINIX_OIDC_CLIENT_ID"],
        redirect_uri=redirects[0],
        redirect_uris=tuple(redirects[1:]),
        org_id=uuid.UUID(env["UTINIX_ORG_ID"]),
        state_key=bytes.fromhex(key) if key else secrets.token_bytes(32),
        session_ttl=timedelta(minutes=int(env.get("UTINIX_SESSION_TTL_MINUTES", "480"))),
        apps=_apps(env),
        role_levels=dict.fromkeys(
            ADMIN_ROLES, level_from_name(env.get("UTINIX_ADMIN_MIN_LEVEL", "phr"))
        ),
        subject_claim=env.get("UTINIX_OIDC_SUBJECT_CLAIM", "sub"),
        groups_claim=env.get("UTINIX_OIDC_GROUPS_CLAIM", "groups"),
    )


def _apps(env: Mapping[str, str]) -> dict[str, AppPolicy]:
    """Each app's idle sign-out and weakest sign-in (ADR 0011 decision 12).

    ``UTINIX_WORKSPACE_IDLE_MINUTES`` (480), ``UTINIX_CONSOLE_IDLE_MINUTES`` (30), and
    ``UTINIX_WORKSPACE_MIN_LEVEL`` / ``UTINIX_CONSOLE_MIN_LEVEL`` (``pwd``, ``mfa`` or ``phr``;
    ``pwd`` for the workspace, ``mfa`` for the console). The console refuses ``pwd``.
    """
    defaults = {WORKSPACE: ("480", "pwd"), CONSOLE: ("30", "mfa")}
    return {
        app: AppPolicy(
            idle_timeout=timedelta(
                minutes=int(env.get(f"UTINIX_{app.upper()}_IDLE_MINUTES", idle))
            ),
            min_level=level_from_name(env.get(f"UTINIX_{app.upper()}_MIN_LEVEL", level)),
        )
        for app, (idle, level) in defaults.items()
    }


def keystone_from_env(env: Mapping[str, str]) -> Keystone | None:
    """Sign-in through the OIDC provider, with sessions in Vault; ``None`` without an issuer."""
    config = keystone_config_from_env(env)
    database_url = env.get("UTINIX_DATABASE_URL")
    if config is None:
        return None
    if not database_url:
        raise ValueError("Keystone needs UTINIX_DATABASE_URL for its sessions")
    oidc = HttpOidcClient(
        config.issuer, config.client_id, _secret(env, "UTINIX_OIDC_CLIENT_SECRET")
    )
    return Keystone(config, oidc, vault.create_session_store(vault.create_engine(database_url)))


def _org_id(env: Mapping[str, str], principal: Principal | None) -> uuid.UUID | None:
    if env.get("UTINIX_OIDC_ISSUER"):
        return uuid.UUID(env["UTINIX_ORG_ID"])
    return principal.org_id if principal is not None else None


class _NullDecisionSink:
    """Drops Shield decision records when no org is known, so no log row could pass RLS."""

    async def record(self, records: Sequence[DecisionRecord]) -> None:
        return None


def _build_shield(
    cortex: VLLMCortex, catalogue: Catalogue, decisions: DecisionSink | None = None
) -> shield.Shield | None:
    """A Shield whose only wired model is the Qwen3Guard-Gen safety classifier, served through
    Cortex's ``guard`` alias. Returns ``None`` when the catalogue has no ``guard`` alias, so the
    chat FSM's gate stays a no-op until the guard model is served (the #358 seam).

    The input harm rail enforces — a genuinely unsafe question is refused before any model call.
    The output harm rail keeps its shadow default (log-only in P0, plan 03 s.10.4); Weave's own
    grounding and quote verification already constrain answers (I-4). Injection (Prompt Guard 2)
    and abuse (MuRIL) stay unwired until those models are served.

    Every decision goes to ``decisions``, Vault's ``shield_decision`` log (AD-SF-11, I-11),
    when the caller has an org to write it under."""
    if "guard" not in catalogue.aliases:
        return None
    ports = shield.ShieldPorts(
        sink=decisions if decisions is not None else _NullDecisionSink(),
        clock=UtcClock(),
        safety=CortexSafetyClassifier(cortex),
    )
    return shield.Shield(ports, modes={"harm": RailMode.ENFORCE})


def chat_services_from_env(env: Mapping[str, str]) -> ChatServices | None:
    """Real adapters for the chat path, or ``None`` when ``UTINIX_DATABASE_URL`` is not set.

    Identity comes from Keystone's sessions when ``UTINIX_OIDC_ISSUER`` is set, otherwise from
    the dev principal (``dev_identity``). Limits are fixed (``DevLimits``), titles come from
    the dev seed's manifest. The HMAC key is loaded from ``UTINIX_HMAC_KEY_FILE`` so
    ``actor_hmac`` stays stable across restarts (#73). Audit is wired through
    ``vault.create_audit_repository`` so every chat answer writes ``utinix_audit`` rows (I-11).
    """
    database_url = env.get("UTINIX_DATABASE_URL")
    if not database_url:
        return None

    principal = None if env.get("UTINIX_OIDC_ISSUER") else dev_principal_from_env(env)
    org_id = _org_id(env, principal)
    catalogue = env.get("UTINIX_CORTEX_CATALOGUE", str(REPO / "deploy/cortex/catalogue.yaml"))
    # The dev state folder (cli/dev_chat.py, utinix_synth.db): not tmpfs, so it survives a reboot.
    runtime = Path(env.get("UTINIX_DEV_STATE") or Path.home() / ".local/state/utinix-dev")
    sources = Path(env.get("UTINIX_DEV_SOURCES", str(runtime / "sources.json")))

    engine = vault.create_engine(database_url)
    cat = load_catalogue(catalogue)
    auth = proxy_auth(env)  # ADR 0027: Cortex sends the proxy key, to the proxy only
    claude = claude_enabled(env)  # ADR 0030: off unless UTINIX_CLAUDE=on, with the litellm engine
    engine_name = apply_gateway_engine(env)  # ADR 0027: optionally route reason via the proxy
    cortex = VLLMCortex(cat) if auth is None else VLLMCortex(cat, proxy_auth=auth)
    hmac_key = load_hmac_key(env)
    flow, store = announce(env)  # UTINIX_FILE_FLOW and UTINIX_OBJECT_STORE; a bad value stops here
    audit_repo = audit_repository_from_env(env)
    sink = vault.create_gateway_request_repository(engine, org_id) if org_id is not None else None
    decisions = (
        VaultDecisionSink(vault.create_shield_decision_repository(engine, org_id))
        if org_id is not None
        else None
    )
    gateway_config = GatewayConfig(
        hmac_key=hmac_key, route=general_route(external=claude), external_models=claude
    )
    policy = DevLimits()
    # #578: the departments' LiteLLM keys, from the file the #577 sync job writes. Unset, every
    # call uses the proxy's default key (no budgets), as before.
    keys_file = env.get(KEYS_FILE_ENV) if engine_name == "litellm" else None
    keys = department_keys_from_file(Path(keys_file)) if keys_file else None
    gateway = Gateway(
        gateway_config,
        model=cortex,
        policy=policy,
        sink=sink if sink is not None else _NoSink(),
        keys=keys,
        pricing=pricing_from_catalogue(cat),
    )
    gateway_admin = GatewayAdmin(
        config=gateway_config,
        catalogue=cat,
        policy=policy,
        engine=engine_name,
        proxy=ProxyPin(*pinned_settings()) if engine_name == "litellm" else None,
        requests=vault.create_gateway_request_reader(engine),
        keys=keys,
    )
    return ChatServices(
        principal=principal,
        gateway=gateway,
        retrieval=vault.create_retrieval(engine),
        embedder=cortex,
        reranker=cortex,
        sources=ManifestSources(sources),
        hmac_key=hmac_key,
        audit=audit_repo,
        chats=vault.create_chat_repository(engine),
        messages=vault.create_message_repository(engine),
        shield_engine=_build_shield(cortex, cat, decisions),
        objects=object_stores_from_env(engine, env),
        audit_reader=audit_reader_from_env(env),
        staff=vault.create_staff_directory(engine),
        traces=vault.create_trace_store(engine),
        answer_format=answer_format_from_env(env),
        object_store=store,
        file_flow=flow,
        attachments=vault.create_attachment_repository(engine),
        chat_files=vault.create_chat_file_store(engine) if flow == "lens" else None,
        claude_enabled=claude,
        gateway_admin=gateway_admin,
    )


def object_stores_from_env(
    engine: vault.AsyncEngine, env: Mapping[str, str]
) -> Callable[[uuid.UUID], ObjectStore]:
    """Vault's object store for an organisation, for POST /api/v1/uploads: the one
    ``UTINIX_OBJECT_STORE`` names (``seaweedfs``: ``UTINIX_S3_*``; ``local``:
    ``UTINIX_OBJECT_ROOT``; unset: SeaweedFS when ``UTINIX_S3_ENDPOINT`` is set).
    The workers use the same settings, so they read what the API
    stored. A half-set S3 configuration stops start-up here, not at the first upload."""
    root = default_object_root(env)
    vault.create_object_store_from_env(engine, uuid.UUID(int=0), env, root)  # validate once

    def for_org(org_id: uuid.UUID) -> ObjectStore:
        return vault.create_object_store_from_env(engine, org_id, env, root)

    return for_org


def ingestion_from_env(
    env: Mapping[str, str],
) -> tuple[IngestionDeps | None, Callable[[Principal], JobStorePort] | None]:
    """The ingestion routes on Vault's queue, or ``(None, None)`` (in-memory fakes).

    Each request gets a job store scoped to its caller's organisation and roles (from
    Keystone's session or the dev principal), so the queue's row-level security checks the
    caller, not the server. The API only queues jobs; the Lens worker runs them.
    """
    database_url = env.get("UTINIX_DATABASE_URL")
    principal = None if env.get("UTINIX_OIDC_ISSUER") else dev_principal_from_env(env)
    org_id = _org_id(env, principal)
    if not database_url or org_id is None:
        return None, None
    engine = vault.create_engine(database_url)

    def jobs_for(caller: Principal) -> JobStorePort:
        roles = tuple(sorted(caller.roles))
        return VaultJobStore(
            vault.create_ingestion_queue(engine, caller.org_id, roles),
            vault.create_knowledge_intake(engine, caller.org_id, roles),
        )

    no_roles: tuple[str, ...] = ()
    deps = build_api_deps(
        vault.create_ingestion_queue(engine, org_id, no_roles),
        vault.create_knowledge_intake(engine, org_id, no_roles),
    )
    return deps, jobs_for


def held_review_from_env(env: Mapping[str, str]) -> HeldReview | None:
    """Vault's held documents, for the routes that list, accept and reject them (ADR 0032), or
    None with no database. Every call takes the verified caller, and the database checks the
    organisation and the role again, so one store serves every request."""
    database_url = env.get("UTINIX_DATABASE_URL")
    if not database_url:
        return None
    return vault.create_held_review(vault.create_engine(database_url))


def collection_admin_from_env(env: Mapping[str, str]) -> CollectionAdmin | None:
    """Vault's knowledge collections, for the admin collection routes (AD-KN-01/02/03), or
    None with no database. Every call takes the verified caller, and row-level security checks
    the organisation and the roles again, so one store serves every request."""
    database_url = env.get("UTINIX_DATABASE_URL")
    if not database_url:
        return None
    return vault.create_collection_admin(vault.create_engine(database_url))


def knowledge_reader_from_env(env: Mapping[str, str]) -> KnowledgeReader | None:
    """The knowledge collections an employee may read, for the chat app's Knowledge section,
    or None with no database. Every call takes the verified caller, and row-level security
    shows only collections whose audience overlaps the caller's groups (I-5)."""
    database_url = env.get("UTINIX_DATABASE_URL")
    if not database_url:
        return None
    return vault.create_knowledge_reader(vault.create_engine(database_url))


def monitoring_from_env(env: Mapping[str, str]) -> MonitoringStore | None:
    """Vault's usage totals and feedback reviews, for Monitoring & audit (AD-MO-01), or None with
    no database. Every call takes the verified caller, and the database checks the roles."""
    database_url = env.get("UTINIX_DATABASE_URL")
    if not database_url:
        return None
    return vault.create_monitoring_store(vault.create_engine(database_url))


def knowledge_suggestions_from_env(env: Mapping[str, str]) -> KnowledgeSuggestions | None:
    """Files employees send in for a collection, and an owner's answer (ADR 0042), or None with
    no database. The database decides who may send, see and approve (I-5, I-8)."""
    database_url = env.get("UTINIX_DATABASE_URL")
    if not database_url:
        return None
    return vault.create_knowledge_suggestions(vault.create_engine(database_url))


def alerts_from_env(env: Mapping[str, str]) -> AlertCentre | None:
    """This machine's Alertmanager and Prometheus, when ``UTINIX_ALERTS=1`` (`make pulse-up` runs
    them). Another address than this machine's own stops start-up."""
    if env.get("UTINIX_ALERTS") != "1":
        return None
    return LocalAlertCentre(
        env.get("UTINIX_ALERTMANAGER_URL", ALERTMANAGER_URL),
        env.get("UTINIX_PROMETHEUS_URL", PROMETHEUS_URL),
    )


def readings_from_env(env: Mapping[str, str]) -> ReadingReview | None:
    """Vault's Read Quality, for the routes that show and answer it, or None with no database.
    As for held documents, one store serves every request: the database checks each caller."""
    database_url = env.get("UTINIX_DATABASE_URL")
    if not database_url:
        return None
    return vault.create_reading_review(vault.create_engine(database_url))


def knowledge_stores_from_env(
    env: Mapping[str, str],
) -> Callable[[Principal], ObjectStore] | None:
    """Vault's object store for a caller, for POST /admin/v1/uploads, or None with no database.

    The settings are the Lens and scan workers' (``UTINIX_S3_ENDPOINT`` or
    ``UTINIX_OBJECT_ROOT``), so they read what the API stored. A half-set S3 configuration
    stops start-up here, not at the first upload.
    """
    database_url = env.get("UTINIX_DATABASE_URL")
    if not database_url:
        return None
    engine = vault.create_engine(database_url)
    root = default_object_root(env)
    vault.create_object_store_from_env(engine, uuid.UUID(int=0), env, root)  # validate once

    def for_caller(caller: Principal) -> ObjectStore:
        roles = tuple(sorted(caller.roles))
        return vault.create_object_store_from_env(engine, caller.org_id, env, root, roles)

    return for_caller


def files_from_env(env: Mapping[str, str]) -> FileServices | None:
    """Each person's file space (Utinix Files, web/files), when ``UTINIX_FILES=1`` and a
    database is set.

    Bytes go where ``UTINIX_OBJECT_STORE`` says (SeaweedFS, or the local object folder).
    Uploads wait in quarantine until ``utinix-scan-worker`` scans them.
    """
    database_url = env.get("UTINIX_DATABASE_URL")
    if env.get("UTINIX_FILES") != "1" or not database_url:
        return None
    engine = vault.create_engine(database_url)
    root = default_object_root(env)
    spool = root / "spool"  # beside the stored files: on disk, and private like them (I-6)
    spool.mkdir(mode=0o700, parents=True, exist_ok=True)

    def space_for(org_id: uuid.UUID) -> FileSpace:
        objects = vault.create_object_store_from_env(engine, org_id, env, root)
        return vault.create_file_space(engine, org_id, objects)

    return FileServices(space_for, vault.object_store_kind(env), file_flow(env), spool)


class _NoSink:
    """No principal means no request can pass the gateway, so there is nothing to log."""

    async def write(self, record: object) -> None:
        del record


def main() -> None:
    import uvicorn  # noqa: PLC0415 - only needed when run as a script

    configure(PulseSettings.from_env("utinix-api", __version__))
    ingestion, jobs_for = ingestion_from_env(os.environ)
    services = chat_services_from_env(os.environ)
    app = create_app(
        services,
        ingestion,
        keystone=keystone_from_env(os.environ),
        jobs_for=jobs_for,
        stores_for=knowledge_stores_from_env(os.environ),
        held_review=held_review_from_env(os.environ),
        collections=collection_admin_from_env(os.environ),
        knowledge=knowledge_reader_from_env(os.environ),
        monitoring=monitoring_from_env(os.environ),
        alerts=alerts_from_env(os.environ),
        knowledge_suggestions=knowledge_suggestions_from_env(os.environ),
        files=files_from_env(os.environ),
        readings=readings_from_env(os.environ),
        gateway_admin=None if services is None else services.gateway_admin,
    )
    # log_config=None keeps Pulse's logging; the access log would print query strings.
    uvicorn.run(app, host="127.0.0.1", port=8000, log_config=None, access_log=False)


def pricing_from_catalogue(cat: Catalogue) -> PricingLookup:
    """Conduit's provider and price per alias, from the Cortex catalogue (ADR 0033, #579).

    An outside model is its provider (``anthropic``); any of our own servers is ``local``. The
    price is the catalogue's rupees per million tokens, or None when it sets none.
    """

    def lookup(alias: str) -> AliasPricing | None:
        spec = cat.aliases.get(alias)
        if spec is None:
            return None
        external = cat.external.get(spec.server)
        if external is not None:
            provider, price = external.provider.value, external.price
        else:
            server = cat.servers.get(spec.server)
            if server is None:
                return None
            provider, price = "local", server.price
        if price is None:
            return AliasPricing(provider=provider)
        return AliasPricing(provider, price.input_per_mtok, price.output_per_mtok)

    return lookup
