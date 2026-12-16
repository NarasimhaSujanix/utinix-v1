"""Dev-only stand-in for Keystone: one fixed principal, configured on the server.

Keystone (login, session, directory sync) is not built yet. To exercise the chat path on the
Spark before it is, a developer can start the API with ``UTINIX_DEV_IDENTITY=1`` and a fixed
org, user and groups. Every request then acts as that principal.

Identity still never comes from a request (I-2): the principal is server configuration, and the
API binds 127.0.0.1 only. Without ``UTINIX_DEV_IDENTITY=1`` there is no principal and the chat
endpoint answers 401. Remove this module when Keystone lands.

Owner: Weave (Madhan), with Keystone.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from uuid import UUID

_log = logging.getLogger("utinix.api")


@dataclass(frozen=True, slots=True)
class Principal:
    """The verified caller. Satisfies ``conduit.ports.Caller`` structurally."""

    user_id: str
    org_id: UUID
    groups: frozenset[str]
    department: str | None = None


def dev_principal_from_env(env: Mapping[str, str]) -> Principal | None:
    """The configured dev principal, or ``None`` when dev identity is off.

    Raises ``ValueError`` when it is on but incomplete, so a half-set environment fails at
    startup instead of answering as nobody.
    """
    if env.get("UTINIX_DEV_IDENTITY") != "1":
        return None
    user = env.get("UTINIX_DEV_USER", "").strip()
    org = env.get("UTINIX_DEV_ORG_ID", "").strip()
    groups = frozenset(g.strip() for g in env.get("UTINIX_DEV_GROUPS", "").split(",") if g.strip())
    if not user or not org or not groups:
        raise ValueError(
            "UTINIX_DEV_IDENTITY=1 needs UTINIX_DEV_USER, UTINIX_DEV_ORG_ID and UTINIX_DEV_GROUPS"
        )
    department = env.get("UTINIX_DEV_DEPARTMENT", "").strip() or None
    _log.warning("api.dev_identity.enabled", extra={"utinix.items": len(groups)})
    return Principal(user_id=user, org_id=UUID(org), groups=groups, department=department)
