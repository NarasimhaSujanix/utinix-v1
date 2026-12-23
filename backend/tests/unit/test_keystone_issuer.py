"""Keystone: the issuer must be https, or http on loopback only (#81)."""

from __future__ import annotations

from uuid import uuid4

import pytest

from utinix.keystone import KeystoneConfig


def config(issuer: str) -> KeystoneConfig:
    return KeystoneConfig(issuer, "utinix-api", "https://t/auth/callback", uuid4(), b"s" * 32)


@pytest.mark.parametrize(
    "issuer",
    [
        "https://keycloak.example/realms/utinix",
        "https://192.168.0.127:8443/realms/utinix",
        "http://localhost:8180/realms/utinix",
        "http://127.0.0.1:18080/realms/utinix",
        "http://[::1]:8180/realms/utinix",
    ],
)
def test_https_or_loopback_http_issuers_are_accepted(issuer: str) -> None:
    assert config(issuer).issuer == issuer


@pytest.mark.parametrize(
    "issuer",
    [
        "http://192.168.0.32:8080/realms/utinix",  # Spark B on the LAN: the audit's case
        "http://keycloak.internal/realms/utinix",
        "http://localhost.evil.test/realms/utinix",
        "ftp://127.0.0.1/realms/utinix",
        "https:///realms/utinix",
        "keycloak/realms/utinix",
    ],
)
def test_other_issuers_are_refused_at_start_up(issuer: str) -> None:
    with pytest.raises(ValueError, match="https, or http on loopback only"):
        config(issuer)
