"""Dev-only stand-in for Keystone: one fixed principal, configured on the server.

Used only when Keystone is not configured (no ``UTINIX_OIDC_ISSUER``): a developer can start the
API with ``UTINIX_DEV_IDENTITY=1`` and a fixed org, user, groups and roles. Every request then
acts as that principal. With Keystone configured, sessions decide and this is ignored.

Identity still never comes from a request (I-2): the principal is server configuration, and the
API binds 127.0.0.1 only. Without ``UTINIX_DEV_IDENTITY=1`` there is no principal and the chat
endpoint answers 401.

Owner: Weave (Madhan), with Keystone.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from uuid import UUID

from utinix.keystone import Principal

_log = logging.getLogger("utinix.api")


def dev_principal_from_env(env: Mapping[str, str]) -> Principal | None:
    """The configured dev principal, or ``None`` when dev identity is off.

    Raises ``ValueError`` when it is on but incomplete, so a half-set environment fails at
    startup instead of answering as nobody, and ``RuntimeError`` when ``UTINIX_ENV`` names a
    deployed profile: there every request would act as one configured user, with no CSRF
    check (#84).
    """
    if env.get("UTINIX_DEV_IDENTITY") != "1":
        return None
    # wiring imports this module; importing it at call time avoids the cycle.
    from utinix.api.wiring import DEPLOYED_PROFILES, ENV_VAR  # noqa: PLC0415

    profile = env.get(ENV_VAR, "").strip().lower()
    if profile in DEPLOYED_PROFILES:
        raise RuntimeError(
            f"UTINIX_DEV_IDENTITY=1 with {ENV_VAR}={profile!r}: dev identity makes every request "
            "one fixed user and must never run in a deployment. Configure Keycloak "
            "(UTINIX_OIDC_ISSUER) instead."
        )
    user = env.get("UTINIX_DEV_USER", "").strip()
    org = env.get("UTINIX_DEV_ORG_ID", "").strip()
    groups = frozenset(g.strip() for g in env.get("UTINIX_DEV_GROUPS", "").split(",") if g.strip())
    if not user or not org or not groups:
        raise ValueError(
            "UTINIX_DEV_IDENTITY=1 needs UTINIX_DEV_USER, UTINIX_DEV_ORG_ID and UTINIX_DEV_GROUPS"
        )
    department = env.get("UTINIX_DEV_DEPARTMENT", "").strip() or None
    roles = frozenset(r.strip() for r in env.get("UTINIX_DEV_ROLES", "").split(",") if r.strip())
    _log.warning("api.dev_identity.enabled", extra={"utinix.items": len(groups)})
    return Principal(
        user_id=user, org_id=UUID(org), groups=groups, department=department, roles=roles
    )


__all__ = ["Principal", "dev_principal_from_env"]
