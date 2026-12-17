"""Keystone: sign-in through the organisation's OIDC provider, and the session behind a cookie.

The browser's view (BFF, ADR 0011):

1. `/auth/login` -> `begin_sign_in`: a PKCE verifier, state and nonce are sealed into a
   10-minute HttpOnly cookie; the browser goes to the provider.
2. `/auth/callback` -> `complete_sign_in`: the state must match the cookie; the API trades the
   code for an ID token over its own back channel, checks it, and Vault opens a session. The
   browser gets an opaque random session id (HttpOnly) and a CSRF token; the database keeps
   only their sha256.
3. Every request -> `session`: the verified `Principal`, its groups and live roles (I-2).
4. `/auth/logout` -> `sign_out`.

Owner: Keystone (Rajesh).
"""

from __future__ import annotations

import hmac
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from utinix.keystone.internal.oidc import (
    LoginState,
    SignInError,
    digest,
    new_secret,
    pkce_challenge,
    safe_return_to,
    verify_id_token,
)
from utinix.keystone.ports import KeystoneConfig, OidcClient, Principal
from utinix.vault.ports import SessionStore, SignIn


@dataclass(frozen=True, slots=True)
class SignInStart:
    redirect_url: str
    login_cookie: str


@dataclass(frozen=True, slots=True)
class NewSession:
    session_token: str
    csrf_token: str
    expires_at: datetime
    return_to: str


@dataclass(frozen=True, slots=True)
class Session:
    principal: Principal
    csrf_hash: bytes
    expires_at: datetime

    def csrf_ok(self, presented: str | None) -> bool:
        if not presented or len(presented) > 256:
            return False
        return hmac.compare_digest(digest(presented), self.csrf_hash)


class Keystone:
    def __init__(
        self,
        config: KeystoneConfig,
        oidc: OidcClient,
        sessions: SessionStore,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.config = config
        self._oidc = oidc
        self._sessions = sessions
        self._clock = clock

    async def begin_sign_in(self, return_to: str | None, host: str | None = None) -> SignInStart:
        """Start a sign-in that comes back to the origin in `host` (the Host header), if allowed."""
        redirect_uri = self.config.redirect_for(host)
        login = LoginState(
            state=new_secret(),
            nonce=new_secret(),
            verifier=new_secret(),
            return_to=safe_return_to(return_to),
            issued_at=int(self._clock()),
            redirect_uri=redirect_uri,
        )
        query = urllib.parse.urlencode(
            {
                "response_type": "code",
                "client_id": self.config.client_id,
                "redirect_uri": redirect_uri,
                "scope": " ".join(self.config.scopes),
                "state": login.state,
                "nonce": login.nonce,
                "code_challenge": pkce_challenge(login.verifier),
                "code_challenge_method": "S256",
            }
        )
        endpoint = await self._oidc.authorization_endpoint()
        return SignInStart(f"{endpoint}?{query}", login.seal(self.config.state_key))

    async def complete_sign_in(
        self, *, code: str | None, state: str | None, login_cookie: str | None
    ) -> NewSession:
        """Raises `SignInError` with a stable code; nothing from the provider is echoed."""
        if not login_cookie:
            raise SignInError("login_state_missing")
        login = LoginState.open(login_cookie, self.config.state_key, now=self._clock())
        if not state or not hmac.compare_digest(state, login.state):
            raise SignInError("state_mismatch")
        if not code:
            raise SignInError("code_missing")
        if not self.config.allows_redirect(login.redirect_uri):
            raise SignInError("login_state_invalid")
        try:
            id_token = await self._oidc.exchange_code(
                code=code, verifier=login.verifier, redirect_uri=login.redirect_uri
            )
        except PermissionError:
            raise SignInError("code_refused") from None
        except ConnectionError:
            raise SignInError("provider_unreachable") from None
        who = verify_id_token(id_token, self.config, nonce=login.nonce, now=self._clock())
        session_token, csrf_token = new_secret(), new_secret()
        expires_at = datetime.fromtimestamp(self._clock(), UTC) + self.config.session_ttl
        user = await self._sessions.sign_in(
            SignIn(
                org_id=self.config.org_id,
                subject=who.subject,
                display_name=who.display_name,
                email=who.email,
                groups=who.groups,
                session_hash=digest(session_token),
                csrf_hash=digest(csrf_token),
                expires_at=expires_at,
                idle_timeout=self.config.idle_timeout,
            )
        )
        if user is None:
            raise SignInError("account_inactive")
        return NewSession(session_token, csrf_token, expires_at, login.return_to)

    async def session(self, session_token: str | None) -> Session | None:
        if not session_token or len(session_token) > 256:
            return None
        found = await self._sessions.resolve(digest(session_token))
        if found is None:
            return None
        return Session(
            principal=Principal(
                user_id=str(found.user_id),
                org_id=found.org_id,
                groups=found.groups,
                department=found.department,
                roles=found.roles,
                display_name=found.display_name,
            ),
            csrf_hash=found.csrf_hash,
            expires_at=found.expires_at,
        )

    async def sign_out(self, session_token: str) -> str | None:
        """End the session; return the provider's sign-out page, if it has one."""
        await self._sessions.end(digest(session_token))
        return await self._oidc.end_session_endpoint()


__all__ = ["Keystone", "NewSession", "Session", "SignInError", "SignInStart"]
