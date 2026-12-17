"""The identity provider's HTTP endpoints, for Keystone (its `OidcClient` port).

Relay owns outbound HTTP (module walls: only cortex and relay import httpx); Keystone receives
this client from the composition root and never sees httpx. Nothing here logs a code, a token or
a response body (I-1).

Errors follow the port: `ConnectionError` when the provider cannot be reached or answers
nonsense, `PermissionError` when it refuses the code.

Owner: Relay (Joel), for Keystone (Rajesh).
"""

from __future__ import annotations

import logging
from typing import Final, cast

import httpx

_log = logging.getLogger("utinix.relay.oidc")
_TIMEOUT: Final = httpx.Timeout(10.0, connect=5.0)


class HttpOidcClient:
    """OIDC discovery and the token endpoint of one issuer.

    `client_secret` makes this a confidential client (HTTP Basic at the token endpoint); PKCE is
    sent either way.
    """

    def __init__(
        self,
        issuer: str,
        client_id: str,
        client_secret: str | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._issuer = issuer.rstrip("/")
        self._client_id = client_id
        self._secret = client_secret
        self._http = httpx.AsyncClient(timeout=_TIMEOUT, transport=transport)
        self._metadata: dict[str, object] | None = None

    async def _discover(self) -> dict[str, object]:
        if self._metadata is None:
            url = f"{self._issuer}/.well-known/openid-configuration"
            try:
                response = await self._http.get(url)
                response.raise_for_status()
                metadata = response.json()
            except (httpx.HTTPError, ValueError) as failure:
                _log.warning(
                    "relay.oidc.discovery_failed", extra={"error.type": type(failure).__name__}
                )
                raise ConnectionError("OIDC discovery failed") from failure
            if not isinstance(metadata, dict):
                raise ConnectionError("OIDC discovery returned no object")
            found = cast("dict[str, object]", metadata)
            if found.get("issuer") != self._issuer:
                raise ConnectionError("OIDC discovery returned another issuer")
            self._metadata = found
        return self._metadata

    async def _endpoint(self, name: str) -> str:
        value = (await self._discover()).get(name)
        if not isinstance(value, str) or not value.startswith(("https://", "http://")):
            raise ConnectionError(f"OIDC discovery has no {name}")
        return value

    async def authorization_endpoint(self) -> str:
        return await self._endpoint("authorization_endpoint")

    async def end_session_endpoint(self) -> str | None:
        value = (await self._discover()).get("end_session_endpoint")
        return value if isinstance(value, str) else None

    async def exchange_code(self, *, code: str, verifier: str, redirect_uri: str) -> str:
        token_url = await self._endpoint("token_endpoint")
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": self._client_id,
            "code_verifier": verifier,
        }
        try:
            if self._secret:
                auth = httpx.BasicAuth(self._client_id, self._secret)
                response = await self._http.post(token_url, data=form, auth=auth)
            else:
                response = await self._http.post(token_url, data=form)
        except httpx.HTTPError as failure:
            _log.warning(
                "relay.oidc.token_unreachable", extra={"error.type": type(failure).__name__}
            )
            raise ConnectionError("token endpoint unreachable") from failure
        if response.status_code in {400, 401, 403}:
            _log.warning("relay.oidc.code_refused", extra={"utinix.outcome": response.status_code})
            raise PermissionError("the provider refused the code")
        try:
            response.raise_for_status()
            body: object = response.json()
        except (httpx.HTTPError, ValueError) as failure:
            _log.warning("relay.oidc.token_failed", extra={"error.type": type(failure).__name__})
            raise ConnectionError("token endpoint failed") from failure
        id_token = (
            cast("dict[str, object]", body).get("id_token") if isinstance(body, dict) else None
        )
        if not isinstance(id_token, str):
            raise ConnectionError("token response has no id_token")
        return id_token

    async def aclose(self) -> None:
        await self._http.aclose()
