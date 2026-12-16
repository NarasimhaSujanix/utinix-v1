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
from collections.abc import Mapping
from pathlib import Path

from utinix import __version__
from utinix.api.app import create_app
from utinix.api.dev_identity import dev_principal_from_env
from utinix.api.wiring import ChatServices, ManifestSources
from utinix.conduit.api import Gateway
from utinix.conduit.config import GatewayConfig
from utinix.cortex.catalogue import load_catalogue
from utinix.cortex.client import VLLMCortex
from utinix.pulse import PulseSettings, configure
from utinix.vault import api as vault

REPO = Path(__file__).resolve().parents[3]


class _DevLimits:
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


def chat_services_from_env(env: Mapping[str, str]) -> ChatServices | None:
    """Real adapters for the chat path, or ``None`` when ``UTINIX_DATABASE_URL`` is not set.

    P0: identity is the dev principal (``dev_identity``), limits are fixed (``_DevLimits``),
    titles come from the dev seed's manifest, and the HMAC key is new on each start.
    """
    database_url = env.get("UTINIX_DATABASE_URL")
    if not database_url:
        return None

    principal = dev_principal_from_env(env)
    catalogue = env.get("UTINIX_CORTEX_CATALOGUE", str(REPO / "deploy/cortex/catalogue.yaml"))
    runtime = Path(env.get("XDG_RUNTIME_DIR", "/tmp")) / "utinix-dev"  # noqa: S108 - dev fallback
    sources = Path(env.get("UTINIX_DEV_SOURCES", str(runtime / "sources.json")))

    engine = vault.create_engine(database_url)
    cortex = VLLMCortex(load_catalogue(catalogue))
    hmac_key = secrets.token_bytes(32)
    sink = (
        vault.create_gateway_request_repository(engine, principal.org_id)
        if principal is not None
        else None
    )
    gateway = Gateway(
        GatewayConfig(hmac_key=hmac_key),
        model=cortex,
        policy=_DevLimits(),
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


class _NoSink:
    """No principal means no request can pass the gateway, so there is nothing to log."""

    async def write(self, record: object) -> None:
        del record


def main() -> None:
    import uvicorn  # noqa: PLC0415 - only needed when run as a script

    configure(PulseSettings.from_env("utinix-api", __version__))
    app = create_app(chat_services_from_env(os.environ))
    # log_config=None keeps Pulse's logging; the access log would print query strings.
    uvicorn.run(app, host="127.0.0.1", port=8000, log_config=None, access_log=False)
