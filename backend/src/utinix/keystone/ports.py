"""What Keystone offers and what it needs.

Offers: `Principal`, the verified caller (I-2). Every route takes identity from here and nowhere
else: never from a body, a query or a header the client sets.

Needs: an `OidcClient` that talks HTTP to the identity provider. Keystone is a domain layer and
may not import httpx (module walls), so the HTTP client lives in the composition root
(`utinix_server`) and arrives as this port.

Owner: Keystone (Rajesh).
"""

from __future__ import annotations

import ipaddress
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Final, Protocol
from urllib.parse import SplitResult, urlsplit
from uuid import UUID

from utinix.keystone.access import (
    CONSOLE,
    WORKSPACE,
    AppPolicy,
    Level,
    Permission,
    default_apps,
    default_role_levels,
    permissions_for,
)


@dataclass(frozen=True, slots=True)
class Principal:
    """The verified caller. Satisfies ``conduit.ports.Caller`` structurally."""

    user_id: str
    org_id: UUID
    groups: frozenset[str]
    department: str | None = None
    roles: frozenset[str] = field(default_factory=frozenset[str])
    display_name: str = ""
    app: str = WORKSPACE  # the app this session signed in to (ADR 0011 decision 12)
    level: Level = Level.PASSWORD  # what the sign-in proved (AD-SH-01)
    # Granted roles this sign-in was too weak for; not in `roles` (ADR 0011 decision 13).
    withheld_roles: frozenset[str] = field(default_factory=frozenset[str])

    def has_any_role(self, *roles: str) -> bool:
        return not self.roles.isdisjoint(roles)

    @property
    def permissions(self) -> frozenset[Permission]:
        return permissions_for(self.roles)


@dataclass(frozen=True, slots=True)
class KeystoneConfig:
    """One organisation signing in through one OIDC provider (P0, AD-US-28)."""

    issuer: str
    client_id: str
    redirect_uri: str  # the default callback, used when the request's origin is not listed
    org_id: UUID
    state_key: bytes  # signs the short-lived login-state cookie; random per deployment
    session_ttl: timedelta = timedelta(hours=8)
    # Each app's idle sign-out and weakest accepted sign-in (ADR 0011 decision 12).
    apps: Mapping[str, AppPolicy] = field(default_factory=default_apps)
    # Roles that hold only after a sign-in this strong (the admins: a security key).
    role_levels: Mapping[str, Level] = field(default_factory=default_role_levels)
    subject_claim: str = "sub"
    groups_claim: str = "groups"
    scopes: tuple[str, ...] = ("openid", "profile", "email")
    # Callbacks on other origins this API is reached through (a LAN proxy per web app). The
    # provider must allow each one; a sign-in comes back to the origin it started on.
    redirect_uris: tuple[str, ...] = ()

    def redirect_for(self, host: str | None) -> str:
        """The callback on the origin the browser used, if it is allowed; else the default.

        `host` is the request's Host header. It only chooses among configured URLs, so a forged
        header can at worst send the sign-in to another of this API's own callbacks.
        """
        if host:
            for uri in (self.redirect_uri, *self.redirect_uris):
                if urlsplit(uri).netloc == host.lower():
                    return uri
        return self.redirect_uri

    @property
    def allowed_origins(self) -> frozenset[str]:
        """The web origins this API serves: the scheme and host of each configured callback.

        Written as a browser writes `Origin`: lower case, and without the scheme's default
        port, so a callback configured as `https://host:443/...` still matches.
        """
        return frozenset(
            _origin(parts) for parts in map(urlsplit, (self.redirect_uri, *self.redirect_uris))
        )

    def allows_redirect(self, uri: str) -> bool:
        return uri in (self.redirect_uri, *self.redirect_uris)

    def __post_init__(self) -> None:
        if not _trusted_issuer(self.issuer):
            # The ID token's signature is not checked (ADR 0011 decision 2): only a channel the
            # API can trust may carry it. Plain http is allowed on loopback only (#81).
            raise ValueError("the issuer must be https, or http on loopback only")
        if len(self.state_key) < 32:
            raise ValueError("state_key must be at least 32 random bytes")
        if WORKSPACE not in self.apps:
            raise ValueError(f"apps must include {WORKSPACE!r}, the default")
        for policy in self.apps.values():
            if not timedelta(0) < policy.idle_timeout <= self.session_ttl:
                raise ValueError("need 0 < idle_timeout <= session_ttl for every app")
        console = self.apps.get(CONSOLE)
        if console is not None and console.min_level < Level.MFA:
            raise ValueError("the admin console needs at least a second factor (AD-SH-01)")


_DEFAULT_PORTS: Final = {"http": 80, "https": 443}


def _origin(parts: SplitResult) -> str:
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if ":" in host:
        host = f"[{host}]"  # IPv6
    port = parts.port
    keep = port is not None and port != _DEFAULT_PORTS.get(scheme)
    return f"{scheme}://{host}:{port}" if keep else f"{scheme}://{host}"


class OidcClient(Protocol):
    """The identity provider's endpoints, over a back channel the browser never sees."""

    async def authorization_endpoint(self) -> str: ...

    async def exchange_code(self, *, code: str, verifier: str, redirect_uri: str) -> str:
        """Trade the code (with the PKCE verifier) for tokens; return the raw ID token.

        The access and refresh tokens are dropped: Utinix calls no API as the user (P0).
        Raises `PermissionError` when the provider refuses the code, `ConnectionError` when it
        cannot be reached.
        """
        ...

    async def end_session_endpoint(self) -> str | None: ...


def _trusted_issuer(issuer: str) -> bool:
    parts = urlsplit(issuer)
    if parts.scheme == "https":
        return bool(parts.hostname)
    if parts.scheme != "http" or not parts.hostname:
        return False
    if parts.hostname == "localhost":
        return True
    try:
        return ipaddress.ip_address(parts.hostname).is_loopback
    except ValueError:
        return False


class Directory(Protocol):
    """The organisation's directory, read over a back channel."""

    async def groups_of(self, subject: str) -> frozenset[str] | None:
        """The full group paths of this person now, or None if they are disabled or not there.

        None signs the person out, so it needs a clear answer. `ConnectionError`: the directory
        could not be read. `LookupError`: no single answer (two people with one employee id).
        """
        ...


class DirectorySyncStore(Protocol):
    """What the job needs from Vault. Each call is one organisation's, and safe to repeat."""

    async def live_subjects(self, org_id: UUID) -> frozenset[str]:
        """Subjects with at least one session that has not ended."""
        ...

    async def sync_groups(self, org_id: UUID, subject: str, groups: frozenset[str]) -> None:
        """Make the user's directory groups exactly `groups` (full paths, matched on
        `external_id`; unknown ones map to nothing). Local groups stay."""
        ...

    async def end_user_sessions(self, org_id: UUID, subject: str) -> int:
        """End every session of this user; how many there were."""
        ...
