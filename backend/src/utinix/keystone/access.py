"""Sign-in levels, the apps people sign in to and what roles allow (AD-SH-01, AD-US-17).

ADR 0011 decisions 10, 12 and 13.

A sign-in has a level: what the identity provider made the person prove. Keystone asks for the
level an app needs (`acr_values`) and then checks what the provider says it did (the ID token's
`acr` claim), so a weaker sign-in never opens a session that needs a stronger one.

Owner: Keystone (Rajesh).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from enum import IntEnum, StrEnum
from typing import Final

WORKSPACE: Final = "workspace"  # the staff chat
CONSOLE: Final = "console"  # the admin console


class Level(IntEnum):
    """How the person signed in. Higher is stronger."""

    PASSWORD = 1
    MFA = 2  # password and an authenticator code
    PHISHING_RESISTANT = 3  # a security key or passkey, asked for at every sign-in

    @property
    def acr(self) -> str:
        """The name the provider uses for this level (Keycloak's `acr.loa.map`)."""
        return _ACR[self]


_ACR: Final = {Level.PASSWORD: "pwd", Level.MFA: "mfa", Level.PHISHING_RESISTANT: "phr"}
_BY_NAME: Final = {name: level for level, name in _ACR.items()}


def level_from_name(name: str) -> Level:
    try:
        return _BY_NAME[name]
    except KeyError:
        raise ValueError(f"unknown sign-in level {name!r}; use pwd, mfa or phr") from None


def level_from_acr(acr: object) -> Level | None:
    """The level an ID token's `acr` claim proves, or None.

    Keycloak sends the level's name, or its number without a name map. "0" (a session cookie
    reused, no new proof), a missing claim or an unknown value prove nothing.
    """
    if not isinstance(acr, str):
        return None
    if acr in _BY_NAME:
        return _BY_NAME[acr]
    if acr.isdecimal() and int(acr) in {level.value for level in Level}:
        return Level(int(acr))
    return None


@dataclass(frozen=True, slots=True)
class AppPolicy:
    """How long an app's session may sit unused, and the weakest sign-in it accepts."""

    idle_timeout: timedelta
    min_level: Level


def default_apps() -> dict[str, AppPolicy]:
    return {
        # The chat needs a password only; the console, a second factor (ADR 0011 decision 12).
        WORKSPACE: AppPolicy(timedelta(hours=8), Level.PASSWORD),
        CONSOLE: AppPolicy(timedelta(minutes=30), Level.MFA),
    }


# --- roles and what they allow (AD-US-17, ADR 0011 decision 13) -------------------------------


class Permission(StrEnum):
    MANAGE_PLATFORM = "manage-platform"
    MANAGE_USERS = "manage-users"
    EDIT_GUARDRAILS = "edit-guardrails"
    EDIT_ASSISTANTS = "edit-assistants"
    EDIT_KNOWLEDGE = "edit-knowledge"
    VIEW_DASHBOARDS = "view-dashboards"
    VIEW_AUDIT_LOG = "view-audit-log"


_P = Permission
# The admin console's role table, as the prototype shows it. Members hold no role. Platform
# admins do not read the audit log: auditors and security admins do (separation of duties).
ROLE_PERMISSIONS: Final[Mapping[str, frozenset[Permission]]] = {
    "platform_admin": frozenset(set(_P) - {_P.VIEW_AUDIT_LOG}),
    "security_admin": frozenset(
        {_P.MANAGE_PLATFORM, _P.EDIT_GUARDRAILS, _P.VIEW_DASHBOARDS, _P.VIEW_AUDIT_LOG}
    ),
    "assistant_owner": frozenset({_P.EDIT_ASSISTANTS, _P.EDIT_KNOWLEDGE, _P.VIEW_DASHBOARDS}),
    "knowledge_owner": frozenset({_P.EDIT_KNOWLEDGE, _P.VIEW_DASHBOARDS}),
    "budget_owner": frozenset({_P.VIEW_DASHBOARDS}),
    "auditor": frozenset({_P.VIEW_DASHBOARDS, _P.VIEW_AUDIT_LOG}),
}
ADMIN_ROLES: Final = frozenset({"platform_admin", "security_admin"})


def default_role_levels() -> dict[str, Level]:
    """Roles that hold only after a stronger sign-in: the admins need a security key."""
    return dict.fromkeys(ADMIN_ROLES, Level.PHISHING_RESISTANT)


def permissions_for(roles: Iterable[str]) -> frozenset[Permission]:
    return frozenset(p for role in roles for p in ROLE_PERMISSIONS.get(role, ()))


def split_roles(
    roles: Iterable[str], level: Level, role_levels: Mapping[str, Level]
) -> tuple[frozenset[str], frozenset[str]]:
    """(held, withheld): a role whose level this sign-in did not reach is withheld, not lost.

    The console can then offer a step-up (`/auth/login?app=console&level=phr`).
    """
    roles = frozenset(roles)
    withheld = frozenset(r for r in roles if level < role_levels.get(r, Level.PASSWORD))
    return roles - withheld, withheld
