"""Sign-in levels and the apps people sign in to (AD-SH-01, ADR 0011 decisions 10 and 12).

A sign-in has a level: what the identity provider made the person prove. Keystone asks for the
level an app needs (`acr_values`) and then checks what the provider says it did (the ID token's
`acr` claim), so a weaker sign-in never opens a session that needs a stronger one.

Owner: Keystone (Rajesh).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from enum import IntEnum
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
        WORKSPACE: AppPolicy(timedelta(hours=8), Level.MFA),
        CONSOLE: AppPolicy(timedelta(minutes=30), Level.MFA),
    }
