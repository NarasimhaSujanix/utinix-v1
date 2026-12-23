"""Keystone: a mutation from a browser on another origin is refused (threat model O2)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from tests.unit.test_keystone import CONFIG, CSRF_COOKIE, CSRF_HEADER, client, setup, sign_in


@pytest.mark.parametrize(
    ("origin", "status", "code"),
    [
        ("https://testserver", 200, None),  # this API's own origin (the callback's)
        ("HTTPS://TESTSERVER", 200, None),  # origins compare case-insensitively
        (None, 200, None),  # no Origin: a non-browser client, still needs the CSRF token
        ("https://evil.test", 403, "origin_not_allowed"),
        ("null", 403, "origin_not_allowed"),  # sandboxed frames and file pages
        ("http://testserver", 403, "origin_not_allowed"),  # another scheme is another origin
    ],
)
async def test_sign_out_checks_the_origin_before_the_csrf_token(
    origin: str | None, status: int, code: str | None
) -> None:
    provider, _, keystone = setup()
    async with client(keystone) as http:
        await sign_in(http, provider, "hr-staff")
        headers = {CSRF_HEADER: http.cookies[CSRF_COOKIE]}
        if origin is not None:
            headers["Origin"] = origin
        reply = await http.post("/auth/logout", headers=headers)
    assert reply.status_code == status
    if code is not None:
        assert reply.json()["code"] == code


async def test_reads_do_not_check_the_origin() -> None:
    provider, _, keystone = setup()
    async with client(keystone) as http:
        await sign_in(http, provider, "hr-staff")
        me = await http.get("/api/v1/me", headers={"Origin": "https://evil.test"})
    assert me.status_code == 200


def test_allowed_origins_come_from_the_configured_callbacks() -> None:

    config = replace(CONFIG, redirect_uris=("https://192.168.0.127:5444/auth/callback",))
    assert config.allowed_origins == {"https://testserver", "https://192.168.0.127:5444"}


def test_a_default_port_in_a_callback_still_matches_the_browser_origin() -> None:
    config = replace(
        CONFIG,
        redirect_uris=(
            "https://Spark.Local:443/auth/callback",
            "http://127.0.0.1:80/auth/callback",
            "https://[::1]:8443/auth/callback",
        ),
    )
    assert {
        "https://spark.local",
        "http://127.0.0.1",
        "https://[::1]:8443",
    } <= config.allowed_origins
