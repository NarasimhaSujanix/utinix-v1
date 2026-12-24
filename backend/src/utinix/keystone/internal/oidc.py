"""OIDC pieces with no I/O: PKCE, the signed login-state cookie, and ID token checks.

The ID token's signature is not checked here, on purpose and by the rule OIDC Core 1.0 section
3.1.3.7 (6) allows: the token comes straight from the provider's token endpoint over a
back channel the API opened itself, never through the browser, so the channel authenticates the
issuer. Every claim that matters is still checked: issuer, audience, authorized party, expiry,
issue time and the nonce bound to this browser's login. ADR 0011 records the trade-off; when the
token endpoint is reached across a network rather than on the same host, verifying the JWKS
signature as well is the next step.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, cast

from utinix.keystone.access import WORKSPACE, Level
from utinix.keystone.ports import KeystoneConfig

LOGIN_STATE_SECONDS: Final = 600
CLOCK_SKEW_SECONDS: Final = 60
_GROUP: Final = re.compile(r"^[^,]{1,120}$")  # identity.user_group's name rule
_EMAIL: Final = re.compile(r"^[^@\s]+@[^@\s]+$")  # identity.app_user's email CHECK


class SignInError(Exception):
    """A sign-in that cannot complete. `code` is a stable slug; nothing from the token."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def new_secret() -> str:
    """256 random bits, URL-safe (I-10's floor is 128)."""
    return secrets.token_urlsafe(32)


def digest(value: str) -> bytes:
    """sha256 of the UTF-8 bytes: a non-ASCII cookie or header hashes to a value that matches
    nothing, instead of raising (#82)."""
    return hashlib.sha256(value.encode("utf-8")).digest()


def same(a: str, b: str) -> bool:
    """Constant-time equality for any text; `hmac.compare_digest` raises on non-ASCII `str`."""
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def pkce_challenge(verifier: str) -> str:
    return _b64(hashlib.sha256(verifier.encode("ascii")).digest())


@dataclass(frozen=True, slots=True)
class LoginState:
    """What the callback must match: kept in a signed, HttpOnly, 10-minute cookie."""

    state: str
    nonce: str
    verifier: str
    return_to: str
    issued_at: int
    redirect_uri: str  # the callback this sign-in was sent to; the code exchange must repeat it
    app: str = WORKSPACE  # the app the session will be for
    level: Level = Level.PASSWORD  # the weakest sign-in the callback accepts

    def seal(self, key: bytes) -> str:
        body = _b64(
            json.dumps(
                [
                    self.state,
                    self.nonce,
                    self.verifier,
                    self.return_to,
                    self.issued_at,
                    self.redirect_uri,
                    self.app,
                    int(self.level),
                ],
                separators=(",", ":"),
            ).encode()
        )
        mac = _b64(hmac.new(key, body.encode(), hashlib.sha256).digest())
        return f"{body}.{mac}"

    @classmethod
    def open(cls, sealed: str, key: bytes, *, now: float | None = None) -> LoginState:
        body, _, mac = sealed.partition(".")
        expected = _b64(hmac.new(key, body.encode(), hashlib.sha256).digest())
        if not mac or not same(mac, expected):
            raise SignInError("login_state_invalid")
        try:
            state, nonce, verifier, return_to, issued_at, redirect_uri, app, level = json.loads(
                _unb64(body)
            )
            level = Level(level)
        except (ValueError, TypeError):
            raise SignInError("login_state_invalid") from None
        current = time.time() if now is None else now
        if not isinstance(issued_at, int) or current - issued_at > LOGIN_STATE_SECONDS:
            raise SignInError("login_expired")
        return cls(
            str(state),
            str(nonce),
            str(verifier),
            str(return_to),
            issued_at,
            str(redirect_uri),
            str(app),
            level,
        )


@dataclass(frozen=True, slots=True)
class Identity:
    """Who the provider says this is. Names and email are PER: never logged (I-1)."""

    subject: str
    display_name: str
    email: str | None
    groups: frozenset[str]
    acr: object = None  # the `acr` claim: how the provider says the person signed in


def safe_return_to(value: str | None) -> str:
    """A path on this site only: one leading "/", no scheme, host or backslash tricks."""
    if not value or not value.startswith("/") or value.startswith("//") or "\\" in value:
        return "/"
    if any(ord(c) < 0x20 for c in value) or len(value) > 512:
        return "/"
    return value


def _claims(id_token: str) -> Mapping[str, object]:
    parts = id_token.split(".")
    if len(parts) != 3:
        raise SignInError("id_token_malformed")
    try:
        claims = json.loads(_unb64(parts[1]))
    except ValueError:
        raise SignInError("id_token_malformed") from None
    if not isinstance(claims, dict):
        raise SignInError("id_token_malformed")
    return cast("dict[str, object]", claims)


def _groups(raw: object) -> frozenset[str]:
    """Group names from the directory. Keycloak may send paths ("/hr"); the leaf is the name."""
    if not isinstance(raw, list):
        return frozenset()
    names = (str(g).rstrip("/").rsplit("/", 1)[-1] for g in cast("list[object]", raw))
    return frozenset(n for n in names if _GROUP.fullmatch(n))


def verify_id_token(
    id_token: str, config: KeystoneConfig, *, nonce: str, now: float | None = None
) -> Identity:
    """The identity in an ID token received from the token endpoint, or `SignInError`."""
    claims = _claims(id_token)
    current = time.time() if now is None else now
    audience = claims.get("aud")
    audiences = (
        [str(a) for a in cast("list[object]", audience)]
        if isinstance(audience, list)
        else [str(audience)]
    )
    checks = (
        (claims.get("iss") == config.issuer, "issuer_mismatch"),
        (config.client_id in audiences, "audience_mismatch"),
        (len(audiences) == 1 or claims.get("azp") == config.client_id, "azp_mismatch"),
        (same(str(claims.get("nonce", "")), nonce), "nonce_mismatch"),
    )
    for ok, code in checks:
        if not ok:
            raise SignInError(code)
    expires, issued = claims.get("exp"), claims.get("iat")
    if not isinstance(expires, int | float) or expires + CLOCK_SKEW_SECONDS < current:
        raise SignInError("id_token_expired")
    if not isinstance(issued, int | float) or issued - CLOCK_SKEW_SECONDS > current:
        raise SignInError("id_token_from_future")

    subject = claims.get(config.subject_claim)
    if not isinstance(subject, str) or not 1 <= len(subject) <= 255:
        raise SignInError("subject_missing")
    name = claims.get("name") or claims.get("preferred_username") or subject
    email = claims.get("email")
    return Identity(
        subject=subject,
        display_name=str(name)[:200],
        # Only an email the database accepts; any other is dropped, not a failed sign-in (#82).
        email=email if isinstance(email, str) and _EMAIL.fullmatch(email) else None,
        groups=_groups(claims.get(config.groups_claim)),
        acr=claims.get("acr"),
    )
