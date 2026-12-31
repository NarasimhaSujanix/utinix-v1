"""Keystone: sign-in through the organisation's OIDC provider, and the session behind a cookie.

The browser's view (BFF, ADR 0011):

1. `/auth/login` -> `begin_sign_in`: a PKCE verifier, state and nonce are sealed into a
   10-minute HttpOnly cookie; the browser goes to the provider, asked for the sign-in level the
   app needs (`acr_values`).
2. `/auth/callback` -> `complete_sign_in`: the state must match the cookie; the API trades the
   code for an ID token over its own back channel, checks it and the level it proves, and Vault
   opens a session with the app's idle timeout. The browser gets an opaque session id (HttpOnly)
   and a CSRF token; the database keeps only their sha256.

The session id ends in the app and the level (`<random>~<app>~<level>`). The database keeps the
hash of the whole id, so changing either part finds no session: they need no column of their
own and cannot be forged.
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

from utinix.keystone.access import (
    CONSOLE,
    WORKSPACE,
    Level,
    level_from_acr,
    level_from_name,
    split_roles,
)
from utinix.keystone.internal.oidc import (
    LoginState,
    SignInError,
    digest,
    new_secret,
    pkce_challenge,
    safe_return_to,
    same,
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

    async def begin_sign_in(
        self,
        return_to: str | None,
        host: str | None = None,
        *,
        app: str = WORKSPACE,
        level: Level | None = None,
    ) -> SignInStart:
        """Start a sign-in that comes back to the origin in `host` (the Host header), if allowed.

        The provider is asked for the stronger of the app's minimum and `level` (a step-up).
        An app this server does not know raises `SignInError("sign_in_option_unknown")`.
        """
        policy = self.config.apps.get(app)
        if policy is None:
            raise SignInError("sign_in_option_unknown")
        required = max(policy.min_level, level or Level.PASSWORD)
        redirect_uri = self.config.redirect_for(host)
        login = LoginState(
            state=new_secret(),
            nonce=new_secret(),
            verifier=new_secret(),
            return_to=safe_return_to(return_to),
            issued_at=int(self._clock()),
            redirect_uri=redirect_uri,
            app=app,
            level=required,
        )
        params = {
            "response_type": "code",
            "client_id": self.config.client_id,
            "redirect_uri": redirect_uri,
            "scope": " ".join(self.config.scopes),
            "state": login.state,
            "nonce": login.nonce,
            "code_challenge": pkce_challenge(login.verifier),
            "code_challenge_method": "S256",
            "acr_values": required.acr,
        }
        if required >= Level.PHISHING_RESISTANT:
            params["max_age"] = "0"  # prove it now: no earlier sign-in at the provider counts
        if app == CONSOLE:
            # The provider's session belongs to whoever last signed in to the chat in this
            # browser. Reusing it put an employee (hr-staff) into the console's second-factor
            # set-up on Spark A, 31 Dec. The console always asks who is signing in.
            params["prompt"] = "login"
        query = urllib.parse.urlencode(params)
        endpoint = await self._oidc.authorization_endpoint()
        return SignInStart(f"{endpoint}?{query}", login.seal(self.config.state_key))

    def began_here(self, login_cookie: str | None) -> bool:
        """Whether this browser holds an unexpired login cookie this API signed.

        Only then is a refused callback a sign-in worth auditing: anyone can call the callback
        without one (#432). An expired cookie does not count, so `login_expired` is logged but
        never audited: an old cookie could be sent again for ever.
        """
        if not login_cookie:
            return False
        try:
            LoginState.open(login_cookie, self.config.state_key, now=self._clock())
        except SignInError:
            return False
        return True

    def provider_refusal(self, *, state: str | None, login_cookie: str | None) -> str:
        """The code to record for a callback with `error=`.

        `provider_refused` only when `state` shows that the provider answered this browser's own
        sign-in (RFC 6749 4.1.2.1 makes it send `state` back). Anyone could have made any other
        such link, so the code then says what was wrong with it.
        """
        try:
            self._own_sign_in(state, login_cookie)
        except SignInError as failure:
            return failure.code
        return "provider_refused"

    def _own_sign_in(self, state: str | None, login_cookie: str | None) -> LoginState:
        """The sign-in this browser started, if the callback's `state` answers it."""
        if not login_cookie:
            raise SignInError("login_state_missing")
        login = LoginState.open(login_cookie, self.config.state_key, now=self._clock())
        if not state or not same(state, login.state):
            raise SignInError("state_mismatch")
        return login

    async def complete_sign_in(
        self, *, code: str | None, state: str | None, login_cookie: str | None
    ) -> NewSession:
        """Raises `SignInError` with a stable code; nothing from the provider is echoed."""
        login = self._own_sign_in(state, login_cookie)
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
        policy = self.config.apps.get(login.app)
        if policy is None:
            raise SignInError("login_state_invalid")
        proved = level_from_acr(who.acr)
        if login.level > Level.PASSWORD and (proved is None or proved < login.level):
            raise SignInError("stronger_sign_in_required")
        level = proved or Level.PASSWORD
        session_token = f"{new_secret()}~{login.app}~{level.acr}"
        csrf_token = new_secret()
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
                idle_timeout=policy.idle_timeout,
            )
        )
        if user is None:
            raise SignInError("account_inactive")
        return NewSession(session_token, csrf_token, expires_at, login.return_to)

    async def session(self, session_token: str | None) -> Session | None:
        if not session_token or len(session_token) > 256:
            return None
        attributes = _attributes(session_token)
        if attributes is None or attributes[0] not in self.config.apps:
            return None
        found = await self._sessions.resolve(digest(session_token))
        if found is None:
            return None
        roles, withheld = split_roles(found.roles, attributes[1], self.config.role_levels)
        return Session(
            principal=Principal(
                user_id=str(found.user_id),
                org_id=found.org_id,
                groups=found.groups,
                department=found.department,
                roles=roles,
                display_name=found.display_name,
                app=attributes[0],
                level=attributes[1],
                withheld_roles=withheld,
            ),
            csrf_hash=found.csrf_hash,
            expires_at=found.expires_at,
        )

    async def end_session(self, session_token: str | None) -> None:
        """End a session if there is one; used when the same browser signs in again (#82)."""
        if session_token and len(session_token) <= 256:
            await self._sessions.end(digest(session_token))

    async def sign_out(self, session_token: str | None, host: str | None = None) -> str | None:
        """End the session; return the provider's sign-out page, if it can be reached.

        The page names this client and where to come back to (the origin the browser used),
        so the provider ends its own session too. The provider being down never stops the
        Utinix session from ending (#82).
        """
        await self.end_session(session_token)
        try:
            endpoint = await self._oidc.end_session_endpoint()
        except ConnectionError:
            return None
        if endpoint is None:
            return None
        parts = urllib.parse.urlsplit(self.config.redirect_for(host))
        query = urllib.parse.urlencode(
            {
                "client_id": self.config.client_id,
                "post_logout_redirect_uri": f"{parts.scheme}://{parts.netloc}/",
            }
        )
        return f"{endpoint}?{query}"


def _attributes(session_token: str) -> tuple[str, Level] | None:
    """The app and level at the end of a session id; a session from before them is a password
    sign-in to the workspace, the weakest it can be."""
    parts = session_token.split("~")
    if len(parts) == 1:
        return WORKSPACE, Level.PASSWORD
    if len(parts) != 3:
        return None
    try:
        return parts[1], level_from_name(parts[2])
    except ValueError:
        return None


__all__ = ["Keystone", "NewSession", "Session", "SignInError", "SignInStart"]
