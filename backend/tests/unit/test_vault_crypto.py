"""Envelope encryption for RST columns: what opens where, and what never prints (I-1)."""

from __future__ import annotations

import base64
import os
import uuid

import pytest

from utinix.vault.api import create_kek_from_env
from utinix.vault.internal.crypto import (
    FieldCipher,
    KeyEncryptionKey,
    SealedValueError,
    field_aad,
    sealed_version,
)

ORG_A, ORG_B, ROW = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
SECRET = b"ya29.not-a-real-token"


def kek() -> KeyEncryptionKey:
    return KeyEncryptionKey(os.urandom(32), "test-1")


def aad(org: uuid.UUID = ORG_A, row: uuid.UUID = ROW, epoch: int = 1, col: str = "access") -> bytes:
    return field_aad("integration.connection", col, org, row, epoch)


def test_seal_hides_the_value_and_opens_in_place() -> None:
    cipher = FieldCipher({1: os.urandom(32)})
    blob = cipher.seal(SECRET, aad())
    assert SECRET not in blob
    assert sealed_version(blob) == 1
    assert cipher.open(blob, aad()) == SECRET


def test_same_value_seals_differently_each_time() -> None:
    cipher = FieldCipher({1: os.urandom(32)})
    assert cipher.seal(SECRET, aad()) != cipher.seal(SECRET, aad())


@pytest.mark.parametrize(
    "elsewhere",
    [
        aad(org=ORG_B),
        aad(row=uuid.uuid4()),
        aad(epoch=2),
        aad(col="refresh"),
    ],
    ids=["other-org", "other-row", "newer-epoch", "other-column"],
)
def test_value_does_not_open_anywhere_else(elsewhere: bytes) -> None:
    cipher = FieldCipher({1: os.urandom(32)})
    blob = cipher.seal(SECRET, aad())
    with pytest.raises(SealedValueError):
        cipher.open(blob, elsewhere)


def test_tampered_or_foreign_values_fail_closed() -> None:
    cipher = FieldCipher({1: os.urandom(32)})
    blob = bytearray(cipher.seal(SECRET, aad()))
    blob[-1] ^= 1
    with pytest.raises(SealedValueError):
        cipher.open(bytes(blob), aad())
    with pytest.raises(SealedValueError, match="not a sealed value"):
        cipher.open(SECRET, aad())
    other_org_key = FieldCipher({1: os.urandom(32)}).seal(SECRET, aad())
    with pytest.raises(SealedValueError):
        cipher.open(other_org_key, aad())


def test_rotation_seals_with_newest_and_still_opens_old() -> None:
    old, new = os.urandom(32), os.urandom(32)
    before = FieldCipher({1: old}).seal(SECRET, aad())
    rotated = FieldCipher({1: old, 2: new})
    assert sealed_version(rotated.seal(SECRET, aad())) == 2
    assert rotated.open(before, aad()) == SECRET
    with pytest.raises(SealedValueError, match="does not have"):
        FieldCipher({2: new}).open(before, aad())


def test_wrapped_key_is_bound_to_org_and_version() -> None:
    k, dek = kek(), os.urandom(32)
    wrapped = k.wrap(dek, ORG_A, 1)
    assert dek not in wrapped
    assert k.unwrap(wrapped, ORG_A, 1) == dek
    with pytest.raises(SealedValueError):
        k.unwrap(wrapped, ORG_B, 1)
    with pytest.raises(SealedValueError):
        k.unwrap(wrapped, ORG_A, 2)
    with pytest.raises(SealedValueError):
        KeyEncryptionKey(os.urandom(32), "test-1").unwrap(wrapped, ORG_A, 1)


def test_keys_never_print() -> None:
    raw = os.urandom(32)
    k = KeyEncryptionKey(raw, "test-1")
    cipher = FieldCipher({1: raw})
    for shown in (repr(k), str(k), repr(cipher), str(cipher)):
        assert raw.hex() not in shown
        assert base64.b64encode(raw).decode() not in shown


def test_kek_from_env_has_no_default_key() -> None:
    with pytest.raises(ValueError, match="not set"):
        create_kek_from_env({})
    with pytest.raises(ValueError, match="base64"):
        create_kek_from_env({"UTINIX_VAULT_KEK": "not base64!"})
    with pytest.raises(ValueError, match="32 bytes"):
        create_kek_from_env({"UTINIX_VAULT_KEK": base64.b64encode(b"short").decode()})
    good = create_kek_from_env({"UTINIX_VAULT_KEK": base64.b64encode(os.urandom(32)).decode()})
    assert good.kek_id == "local-1"
