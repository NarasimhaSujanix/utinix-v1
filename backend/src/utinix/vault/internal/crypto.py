"""Envelope encryption for `RST` columns (ADR 0013 rule 4).

Two keys, both AES-256-GCM:

- The **key-encryption key** (KEK) is a deployment secret, never in Postgres. It only wraps
  and unwraps data keys.
- Each organisation's **data key** (DEK) is 32 random bytes, stored in `ops.data_key` wrapped
  by the KEK, and unwrapped in memory only for the transaction that needs it.

A sealed value is `0x01 | key version (4 bytes) | nonce (12) | ciphertext + tag (16)`. The
associated data names *where* the value belongs (table, column, row, token epoch), so a value
copied into another row, another organisation or an older epoch fails to open instead of
being read in the wrong place. Nonces are random; 96-bit random nonces are safe far beyond the
number of values one organisation will ever seal with one key.

Nothing here logs a key, a plaintext or a ciphertext (I-1).

Owner: Vault (Indra).
"""

from __future__ import annotations

import os
import re
import uuid
from typing import Final

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncConnection

FORMAT: Final = 1
KEY_BYTES: Final = 32
NONCE_BYTES: Final = 12
TAG_BYTES: Final = 16
_HEADER: Final = 1 + 4 + NONCE_BYTES
_KEK_ID: Final = re.compile(r"^[a-z0-9][a-z0-9._:-]{0,63}$")


class SealedValueError(ValueError):
    """A sealed value is malformed, was sealed elsewhere, or its key is gone. Never retried."""


def _seal(key: bytes, prefix: bytes, plain: bytes, aad: bytes) -> bytes:
    nonce = os.urandom(NONCE_BYTES)
    return prefix + nonce + AESGCM(key).encrypt(nonce, plain, aad)


def _open(key: bytes, blob: bytes, aad: bytes) -> bytes:
    try:
        return AESGCM(key).decrypt(blob[5:_HEADER], blob[_HEADER:], aad)
    except InvalidTag:
        raise SealedValueError("sealed value does not open here") from None


def sealed_version(blob: bytes) -> int:
    """The data-key version a sealed value names; raises if it is not a sealed value."""
    if len(blob) < _HEADER + TAG_BYTES or blob[0] != FORMAT:
        raise SealedValueError("not a sealed value")
    return int.from_bytes(blob[1:5], "big")


class KeyEncryptionKey:
    """Wraps and unwraps organisations' data keys. Holds the KEK; never prints it."""

    __slots__ = ("_key", "kek_id")

    def __init__(self, key: bytes, kek_id: str) -> None:
        if len(key) != KEY_BYTES:
            raise ValueError("the KEK must be 32 bytes")
        if not _KEK_ID.match(kek_id):
            raise ValueError("kek_id must be 1-64 of a-z 0-9 . _ : -")
        self._key = key
        self.kek_id = kek_id

    def __repr__(self) -> str:
        return f"KeyEncryptionKey(kek_id={self.kek_id!r})"

    def _aad(self, org_id: uuid.UUID, version: int) -> bytes:
        return b"utinix/dek|" + org_id.bytes + version.to_bytes(4, "big") + self.kek_id.encode()

    def wrap(self, dek: bytes, org_id: uuid.UUID, version: int) -> bytes:
        return _seal(
            self._key, bytes([FORMAT]) + version.to_bytes(4, "big"), dek, self._aad(org_id, version)
        )

    def unwrap(self, wrapped: bytes, org_id: uuid.UUID, version: int) -> bytes:
        if sealed_version(wrapped) != version:
            raise SealedValueError("wrapped key names another version")
        return _open(self._key, wrapped, self._aad(org_id, version))


class FieldCipher:
    """One organisation's data keys, unwrapped for one unit of work. Seals with the newest."""

    __slots__ = ("_keys", "_newest")

    def __init__(self, keys: dict[int, bytes]) -> None:
        if not keys:
            raise ValueError("no data key")
        self._keys = keys
        self._newest = max(keys)

    def __repr__(self) -> str:
        return f"FieldCipher(versions={sorted(self._keys)})"

    def seal(self, plain: bytes, aad: bytes) -> bytes:
        prefix = bytes([FORMAT]) + self._newest.to_bytes(4, "big")
        return _seal(self._keys[self._newest], prefix, plain, aad)

    def open(self, blob: bytes, aad: bytes) -> bytes:
        key = self._keys.get(sealed_version(blob))
        if key is None:
            raise SealedValueError("sealed with a data key this organisation does not have")
        return _open(key, blob, aad)


def field_aad(table: str, column: str, org_id: uuid.UUID, row_id: uuid.UUID, epoch: int) -> bytes:
    """Where a value belongs: it opens only in this table, column, organisation, row and epoch."""
    return (
        f"utinix/{table}.{column}|".encode()
        + org_id.bytes
        + row_id.bytes
        + epoch.to_bytes(8, "big")
    )


async def org_cipher(
    conn: AsyncConnection, kek: KeyEncryptionKey, org_id: uuid.UUID
) -> FieldCipher:
    """The organisation's data keys, made on first use (version 1). Runs under the org's RLS.

    Two transactions racing to make the first key both insert version 1; one wins, the other's
    insert does nothing, and both read the winner's key.
    """
    rows = (
        await conn.execute(
            sql("SELECT version, kek_id, wrapped_key FROM ops.data_key WHERE org_id = :o"),
            {"o": org_id},
        )
    ).all()
    if not rows:
        dek = AESGCM.generate_key(bit_length=256)
        await conn.execute(
            sql(
                "INSERT INTO ops.data_key (org_id, version, kek_id, wrapped_key) "
                "VALUES (:o, 1, :k, :w) ON CONFLICT DO NOTHING"
            ),
            {"o": org_id, "k": kek.kek_id, "w": kek.wrap(dek, org_id, 1)},
        )
        rows = (
            await conn.execute(
                sql("SELECT version, kek_id, wrapped_key FROM ops.data_key WHERE org_id = :o"),
                {"o": org_id},
            )
        ).all()
    keys: dict[int, bytes] = {}
    for version, kek_id, wrapped in rows:
        if kek_id != kek.kek_id:
            raise SealedValueError("data key was wrapped by another KEK")
        keys[int(version)] = kek.unwrap(bytes(wrapped), org_id, int(version))
    return FieldCipher(keys)
