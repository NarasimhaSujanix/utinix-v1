"""Fakes for Keystone's ports. Unit tests in other layers sign users in with these.

Owner: Keystone (Rajesh).
"""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass, field


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def unsigned_id_token(claims: dict[str, object]) -> str:
    """An ID token shaped like the provider's; Keystone checks claims, not this signature."""
    header = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    return f"{header}.{_b64(json.dumps(claims).encode())}.c2lnbmF0dXJl"


@dataclass
class FakeOidcProvider:
    """An `OidcClient` that signs in whoever `next_user` names, and checks PKCE like a provider.

    `authorize(url)` plays the browser and the provider's login page: it reads the request,
    remembers the challenge and nonce, and returns the code and state the callback receives.
    """

    issuer: str
    client_id: str
    users: dict[str, dict[str, object]] = field(default_factory=lambda: {})
    next_user: str = ""
    _codes: dict[str, tuple[str, str, str, str]] = field(default_factory=lambda: {})
    _issued: int = 0  # codes are numbered from it, so a used one is never given out again
    exchanged: list[str] = field(default_factory=lambda: [])

    async def authorization_endpoint(self) -> str:
        return f"{self.issuer}/protocol/openid-connect/auth"

    async def end_session_endpoint(self) -> str | None:
        return f"{self.issuer}/protocol/openid-connect/logout"

    def authorize(self, url: str) -> tuple[str, str]:
        from urllib.parse import parse_qs, urlparse  # noqa: PLC0415 - test helper only

        query = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        if query.get("code_challenge_method") != "S256":
            raise ValueError("PKCE S256 is required")
        code = f"code-{self._issued}"
        self._issued += 1
        self._codes[code] = (
            self.next_user,
            query["code_challenge"],
            query["nonce"],
            query["redirect_uri"],
        )
        return code, query["state"]

    async def exchange_code(self, *, code: str, verifier: str, redirect_uri: str) -> str:
        from utinix.keystone.internal.oidc import pkce_challenge  # noqa: PLC0415

        issued = self._codes.pop(code, None)
        if issued is None:  # never issued, or already used (RFC 6749 4.1.2)
            raise PermissionError("unknown or used code")
        user, challenge, nonce, sent_to = issued
        if pkce_challenge(verifier) != challenge:
            raise PermissionError("PKCE verifier does not match")
        if redirect_uri != sent_to:  # as a provider does (RFC 6749 4.1.3)
            raise PermissionError("redirect_uri does not match the authorization request")
        self.exchanged.append(code)
        now = int(time.time())
        return unsigned_id_token(
            {
                "iss": self.issuer,
                "aud": self.client_id,
                "azp": self.client_id,
                "iat": now,
                "exp": now + 300,
                "nonce": nonce,
                **self.users[user],
            }
        )


@dataclass
class FakeDirectory:
    """A `Directory` in memory: each enabled person's group paths, and whose lookup fails."""

    people: dict[str, frozenset[str]] = field(default_factory=lambda: {})
    errors: dict[str, Exception] = field(default_factory=lambda: {})

    async def groups_of(self, subject: str) -> frozenset[str] | None:
        if subject in self.errors:
            raise self.errors[subject]
        return self.people.get(subject)
