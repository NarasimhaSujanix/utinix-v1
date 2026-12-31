"""The HTTP client behind Keystone's `OidcClient` port: what it sends the provider, and which
error each bad answer becomes (#98). An `httpx.MockTransport` plays the provider."""

from __future__ import annotations

import base64
import logging
from collections.abc import Callable
from urllib.parse import parse_qs

import httpx
import pytest

from utinix.relay.oidc import HttpOidcClient

ISSUER = "https://idp.test/realms/utinix"
DISCOVERY = "/realms/utinix/.well-known/openid-configuration"
METADATA: dict[str, object] = {
    "issuer": ISSUER,
    "authorization_endpoint": f"{ISSUER}/auth",
    "token_endpoint": f"{ISSUER}/token",
    "end_session_endpoint": f"{ISSUER}/logout",
}

type Handler = Callable[[httpx.Request], httpx.Response]


def provider(
    token: Handler | None = None, metadata: object = METADATA, secret: str | None = None
) -> tuple[HttpOidcClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == DISCOVERY:
            return httpx.Response(200, json=metadata)
        assert token is not None, f"unexpected request to {request.url.path}"
        return token(request)

    client = HttpOidcClient(ISSUER, "utinix-api", secret, transport=httpx.MockTransport(handle))
    return client, seen


def answers(status: int, body: object) -> Handler:
    return lambda _: httpx.Response(status, json=body)


def not_json(_: httpx.Request) -> httpx.Response:
    return httpx.Response(200, text="<html>")


def unreachable(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("refused", request=request)


async def exchange(client: HttpOidcClient) -> str:
    try:
        return await client.exchange_code(
            code="the-code", verifier="the-verifier", redirect_uri="https://t/auth/callback"
        )
    finally:
        await client.aclose()


async def test_endpoints_come_from_discovery_fetched_once() -> None:
    client, seen = provider()
    assert await client.authorization_endpoint() == f"{ISSUER}/auth"
    assert await client.end_session_endpoint() == f"{ISSUER}/logout"
    assert len(seen) == 1
    await client.aclose()


async def test_the_exchange_sends_the_code_the_verifier_and_the_same_callback() -> None:
    client, seen = provider(answers(200, {"id_token": "a.b.c"}))
    assert await exchange(client) == "a.b.c"
    assert parse_qs(seen[-1].content.decode()) == {
        "grant_type": ["authorization_code"],
        "code": ["the-code"],
        "redirect_uri": ["https://t/auth/callback"],
        "client_id": ["utinix-api"],
        "code_verifier": ["the-verifier"],
    }
    assert "authorization" not in seen[-1].headers  # a public client: PKCE alone


async def test_a_client_secret_goes_in_basic_auth_never_the_form() -> None:
    client, seen = provider(answers(200, {"id_token": "a.b.c"}), secret="not-a-real-one")  # noqa: S106 - test value
    await exchange(client)
    expected = base64.b64encode(b"utinix-api:not-a-real-one").decode()
    assert seen[-1].headers["authorization"] == f"Basic {expected}"
    assert b"not-a-real-one" not in seen[-1].content


@pytest.mark.parametrize(
    "metadata",
    [
        {**METADATA, "issuer": "https://evil.test/realms/utinix"},  # mix-up: another issuer
        {k: v for k, v in METADATA.items() if k != "issuer"},
        ["not", "an", "object"],
    ],
)
async def test_discovery_that_is_not_this_issuers_is_refused(metadata: object) -> None:
    client, _ = provider(metadata=metadata)
    with pytest.raises(ConnectionError):
        await client.authorization_endpoint()
    await client.aclose()


@pytest.mark.parametrize("endpoint", [None, "ftp://idp.test/token", 7])
async def test_a_missing_or_odd_token_endpoint_is_refused(endpoint: object) -> None:
    client, seen = provider(metadata={**METADATA, "token_endpoint": endpoint})
    with pytest.raises(ConnectionError):
        await exchange(client)
    assert len(seen) == 1  # the code was sent nowhere


async def test_a_provider_that_was_down_is_asked_again() -> None:
    up = False

    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=METADATA) if up else unreachable(request)

    client = HttpOidcClient(ISSUER, "c", transport=httpx.MockTransport(handle))
    with pytest.raises(ConnectionError):
        await client.authorization_endpoint()
    up = True
    assert await client.authorization_endpoint() == f"{ISSUER}/auth"
    await client.aclose()


@pytest.mark.parametrize("status", [400, 401, 403])
async def test_a_refused_code_is_a_permission_error(status: int) -> None:
    client, _ = provider(answers(status, {"error": "invalid_grant"}))
    with pytest.raises(PermissionError):
        await exchange(client)


@pytest.mark.parametrize(
    "token",
    [
        unreachable,
        answers(500, {}),
        answers(200, {"access_token": "x"}),  # no id_token
        answers(200, {"id_token": 7}),
        answers(200, ["not", "an", "object"]),
        not_json,
    ],
    ids=["unreachable", "500", "no-id-token", "odd-id-token", "not-an-object", "not-json"],
)
async def test_a_token_endpoint_that_fails_is_a_connection_error(token: Handler) -> None:
    client, _ = provider(token)
    with pytest.raises(ConnectionError):
        await exchange(client)


async def test_failures_log_neither_the_code_nor_the_answer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """I-1: codes, tokens and the provider's text never reach a log record."""
    client, _ = provider(answers(400, {"error_description": "user hr-staff is locked"}))
    with caplog.at_level(logging.DEBUG, logger="utinix"), pytest.raises(PermissionError):
        await exchange(client)
    assert caplog.records
    logged = " ".join(repr(vars(record)) for record in caplog.records)
    for secret in ("the-code", "the-verifier", "hr-staff"):
        assert secret not in logged
