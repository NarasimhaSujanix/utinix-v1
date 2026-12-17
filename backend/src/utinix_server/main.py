"""Start-up for the API process: builds the real adapters and serves ``utinix.api``.

It sits outside the ``utinix`` package on purpose. The module walls (import-linter) keep
drivers and HTTP inside their layers, even indirectly, so ``utinix.api`` cannot construct a
Vault engine or the Cortex client. This module is the one place that does, and then hands the
adapters to ``utinix.api.app.create_app`` through ports.

Owner: Bedrock (Lourdu Raju).
"""

from __future__ import annotations

import os
import secrets
import uuid
from collections.abc import Callable, Mapping
from datetime import timedelta
from pathlib import Path

from utinix import __version__
from utinix.api.app import create_app
from utinix.api.dev_identity import dev_principal_from_env
from utinix.api.lens_adapters import VaultJobStore, build_api_deps
from utinix.api.wiring import ChatServices, ManifestSources
from utinix.conduit.api import Gateway
from utinix.conduit.config import GatewayConfig
from utinix.cortex.catalogue import load_catalogue
from utinix.cortex.client import VLLMCortex
from utinix.keystone import Keystone, KeystoneConfig, Principal
from utinix.lens.api import IngestionDeps, JobStorePort
from utinix.pulse import PulseSettings, configure
from utinix.relay.oidc import HttpOidcClient
from utinix.vault import api as vault

REPO = Path(__file__).resolve().parents[3]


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
        idle_timeout=timedelta(minutes=int(env.get("UTINIX_SESSION_IDLE_MINUTES", "30"))),
        subject_claim=env.get("UTINIX_OIDC_SUBJECT_CLAIM", "sub"),
        groups_claim=env.get("UTINIX_OIDC_GROUPS_CLAIM", "groups"),
    )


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


def chat_services_from_env(env: Mapping[str, str]) -> ChatServices | None:
    """Real adapters for the chat path, or ``None`` when ``UTINIX_DATABASE_URL`` is not set.

    Identity comes from Keystone's sessions when ``UTINIX_OIDC_ISSUER`` is set, otherwise from
    the dev principal (``dev_identity``). Limits are fixed (``DevLimits``), titles come from
    the dev seed's manifest, and the HMAC key is new on each start.
    """
    database_url = env.get("UTINIX_DATABASE_URL")
    if not database_url:
        return None

    principal = None if env.get("UTINIX_OIDC_ISSUER") else dev_principal_from_env(env)
    org_id = _org_id(env, principal)
    catalogue = env.get("UTINIX_CORTEX_CATALOGUE", str(REPO / "deploy/cortex/catalogue.yaml"))
    runtime = Path(env.get("XDG_RUNTIME_DIR", "/tmp")) / "utinix-dev"  # noqa: S108 - dev fallback
    sources = Path(env.get("UTINIX_DEV_SOURCES", str(runtime / "sources.json")))

    engine = vault.create_engine(database_url)
    cortex = VLLMCortex(load_catalogue(catalogue))
    hmac_key = secrets.token_bytes(32)
    sink = vault.create_gateway_request_repository(engine, org_id) if org_id is not None else None
    gateway = Gateway(
        GatewayConfig(hmac_key=hmac_key),
        model=cortex,
        policy=DevLimits(),
        sink=sink if sink is not None else _NoSink(),
    )
    return ChatServices(
        principal=principal,
        gateway=gateway,
        retrieval=vault.create_retrieval(engine),
        embedder=cortex,
        reranker=cortex,
        sources=ManifestSources(sources),
        hmac_key=hmac_key,
    )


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


class _NoSink:
    """No principal means no request can pass the gateway, so there is nothing to log."""

    async def write(self, record: object) -> None:
        del record


def main() -> None:
    import uvicorn  # noqa: PLC0415 - only needed when run as a script

    configure(PulseSettings.from_env("utinix-api", __version__))
    ingestion, jobs_for = ingestion_from_env(os.environ)
    app = create_app(
        chat_services_from_env(os.environ),
        ingestion,
        keystone=keystone_from_env(os.environ),
        jobs_for=jobs_for,
    )
    # log_config=None keeps Pulse's logging; the access log would print query strings.
    uvicorn.run(app, host="127.0.0.1", port=8000, log_config=None, access_log=False)
