"""SIEM shipper against the real utinix_audit database and a local syslog/TLS receiver."""

from __future__ import annotations

import asyncio
import ipaddress
import ssl
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from sqlalchemy import Connection, Engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_audit_database import (
    as_role,
    audit_engine,  # noqa: F401  # pyright: ignore[reportUnusedImport] - pytest fixture used by name
    conn,  # noqa: F401  # pyright: ignore[reportUnusedImport] - pytest fixture used by name
    write,
)
from utinix.audit.siem import (
    ShipConfig,
    SiemUnavailableError,
    TlsSyslogSender,
    ship_once,
    tls_context,
)
from utinix.pulse import Metrics
from utinix.vault import api as vault
from utinix.vault.ports import AuditEvent

pytestmark = pytest.mark.integration

LOGINS = {
    "shipper": ("siem_shipper_test", "siem-shipper-test-only", "utinix_audit_shipper"),
    "writer": ("siem_writer_test", "siem-writer-test-only", "utinix_audit_writer"),
}
CONFIG = ShipConfig(version="0.1.0", hostname="test-node", batch=500)


# ------------------------------------------------------------------------------------ fixtures


@pytest.fixture(scope="module")
def urls(audit_engine: Engine) -> Iterator[dict[str, str]]:  # noqa: F811 - pytest fixture injection
    out: dict[str, str] = {}
    with audit_engine.begin() as c:
        for key, (login, password, role) in LOGINS.items():
            c.execute(text(f"DROP ROLE IF EXISTS {login}"))
            c.execute(text(f"CREATE ROLE {login} LOGIN PASSWORD '{password}' IN ROLE {role}"))
            url = make_url(str(audit_engine.url)).set(username=login, password=password)
            out[key] = url.render_as_string(hide_password=False)
    yield out
    with audit_engine.begin() as c:
        for login, _, _ in LOGINS.values():
            c.execute(text(f"DROP ROLE {login}"))


@pytest.fixture
async def engines(urls: dict[str, str]) -> AsyncIterator[dict[str, AsyncEngine]]:
    made = {key: vault.create_engine(url) for key, url in urls.items()}
    yield made
    for engine in made.values():
        await engine.dispose()


def _cert(directory: Path, name: str) -> tuple[Path, Path]:
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName(name), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    cert_path, key_path = directory / f"{name}.crt", directory / f"{name}.key"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


@dataclass
class Receiver:
    """A syslog/TLS receiver that parses RFC 5425 octet-counted frames."""

    port: int = 0
    messages: list[str] = field(default_factory=list[str])
    got: asyncio.Event = field(default_factory=asyncio.Event)
    want: int = 0

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                length = await reader.readuntil(b" ")
                body = await reader.readexactly(int(length[:-1]))
                self.messages.append(body.decode())
                if len(self.messages) >= self.want:
                    self.got.set()
        except (asyncio.IncompleteReadError, ConnectionError, ssl.SSLError):
            pass  # the client closed or failed the handshake; nothing more to read
        finally:
            writer.close()


@pytest.fixture
async def receiver(tmp_path: Path) -> AsyncIterator[tuple[Receiver, Path]]:
    cert, key = _cert(tmp_path, "localhost")
    server_ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    server_ctx.load_cert_chain(cert, key)
    r = Receiver()
    server = await asyncio.start_server(r.handle, "127.0.0.1", 0, ssl=server_ctx)
    r.port = server.sockets[0].getsockname()[1]
    yield r, cert
    server.close()
    await server.wait_closed()


async def _write(engine: AsyncEngine, org: uuid.UUID, n: int) -> None:
    repo = vault.create_audit_repository(engine)
    for i in range(n):
        await repo.record(
            AuditEvent(org_id=org, action="chat.answer.answered", object_type="chat.message",
                       outcome="success", actor_kind="user", actor_hmac="k3J9xQ2mT8vW1zYb",
                       object_id=f"m-{i}", details={"turn": i})
        )  # fmt: skip


def _cursor(audit_engine: Engine, org: uuid.UUID) -> tuple[int, str | None]:  # noqa: F811
    with audit_engine.connect() as c:
        row = c.execute(
            text("SELECT seq, last_error_code FROM audit.siem_cursor WHERE org_id = :o"), {"o": org}
        ).one()
    return row[0], row[1]


# ------------------------------------------------------------------------------------ shipping


async def test_rows_reach_the_siem_over_tls_in_order_and_the_cursor_moves(
    engines: dict[str, AsyncEngine],
    receiver: tuple[Receiver, Path],
    audit_engine: Engine,  # noqa: F811 - pytest fixture injection
) -> None:
    r, ca = receiver
    org = uuid.uuid4()
    await _write(engines["writer"], org, 3)
    feed = vault.create_audit_feed(engines["shipper"])
    sender = TlsSyslogSender("127.0.0.1", r.port, tls_context(str(ca)), server_name="localhost")
    r.want = 3
    try:
        await ship_once(feed, sender, CONFIG, metrics=Metrics())
        await asyncio.wait_for(r.got.wait(), timeout=10)
    finally:
        await sender.close()
    mine = [m for m in r.messages if f"externalId={org}:" in m]
    assert [m.split(f"externalId={org}:")[1].split(" ")[0] for m in mine] == ["1", "2", "3"]
    assert all(m.startswith("<110>1 ") and " test-node utinix - audit - CEF:0|" in m for m in mine)
    assert _cursor(audit_engine, org) == (3, None)


async def test_a_siem_with_an_untrusted_certificate_gets_nothing(
    engines: dict[str, AsyncEngine],
    receiver: tuple[Receiver, Path],
    audit_engine: Engine,  # noqa: F811 - pytest fixture injection
    tmp_path: Path,
) -> None:
    r, _ = receiver
    other_ca, _ = _cert(tmp_path, "someone-else")
    org = uuid.uuid4()
    await _write(engines["writer"], org, 2)
    feed = vault.create_audit_feed(engines["shipper"])
    sender = TlsSyslogSender(
        "127.0.0.1", r.port, tls_context(str(other_ca)), server_name="localhost"
    )
    try:
        with pytest.raises(SiemUnavailableError) as raised:
            await ship_once(feed, sender, CONFIG, metrics=Metrics())
    finally:
        await sender.close()
    assert raised.value.reason == "tls"
    assert not [m for m in r.messages if str(org) in m]
    assert _cursor(audit_engine, org) == (0, "siem_tls")


async def test_an_org_starts_after_the_rows_retention_removed(
    engines: dict[str, AsyncEngine],
    audit_engine: Engine,  # noqa: F811 - pytest fixture injection
) -> None:
    """Every row aged out before the SIEM was set up: nothing is behind. An org whose rows are
    missing with no anchor to explain it stays behind, so the alert fires."""
    removed, partly, missing = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with audit_engine.begin() as c:
        for org in (removed, partly, missing):
            c.execute(text("INSERT INTO audit.chain_head (org_id, seq, hash) "
                           "VALUES (:o, 4, repeat('a', 64))"), {"o": org})  # fmt: skip
        for org, seq in ((removed, 4), (partly, 3)):
            c.execute(text("INSERT INTO audit.chain_anchor (org_id, seq, hash, dropped_through) "
                           "VALUES (:o, :s, repeat('a', 64), current_date - 365)"),
                      {"o": org, "s": seq})  # fmt: skip
    feed = vault.create_audit_feed(engines["shipper"])
    for _ in range(2):  # the second call must not move anything again
        behind = {p.org_id: p.behind for p in await feed.positions()}
        assert (behind[removed], behind[partly], behind[missing]) == (0, 1, 4)
    assert [_cursor(audit_engine, o)[0] for o in (removed, partly, missing)] == [4, 3, 0]


# -------------------------------------------------------------------------------- database rules


def test_the_shipper_reads_only_the_org_it_set_and_cannot_write_events(conn: Connection) -> None:  # noqa: F811
    mine, other = uuid.uuid4(), uuid.uuid4()
    for org in (mine, other):
        as_role(conn, "utinix_audit_writer", org)
        write(conn, org)
        conn.execute(text("RESET ROLE"))
    as_role(conn, "utinix_audit_shipper", mine)
    orgs = conn.execute(text("SELECT DISTINCT org_id FROM audit.audit_event")).scalars().all()
    assert orgs == [mine]
    heads = conn.execute(text("SELECT org_id FROM audit.chain_head")).scalars().all()
    assert {mine, other} <= set(heads)  # it serves every org, so it may list their heads
    conn.execute(text("SAVEPOINT s"))
    with pytest.raises(DBAPIError, match="permission denied"):
        write(conn, mine)
    conn.execute(text("ROLLBACK TO SAVEPOINT s"))


def test_the_cursor_only_moves_forward_and_cannot_be_deleted(conn: Connection) -> None:  # noqa: F811
    org = uuid.uuid4()
    as_role(conn, "utinix_audit_shipper", org)
    conn.execute(text("INSERT INTO audit.siem_cursor (org_id, seq) VALUES (:o, 5)"), {"o": org})
    conn.execute(text("SAVEPOINT s"))
    with pytest.raises(DBAPIError, match="only moves forward"):
        conn.execute(text("UPDATE audit.siem_cursor SET seq = 4 WHERE org_id = :o"), {"o": org})
    conn.execute(text("ROLLBACK TO SAVEPOINT s"))
    with pytest.raises(DBAPIError):
        conn.execute(text("DELETE FROM audit.siem_cursor WHERE org_id = :o"), {"o": org})


def test_retention_keeps_a_month_until_the_siem_has_been_sent_it(conn: Connection) -> None:  # noqa: F811
    org = uuid.uuid4()
    old = datetime.now(UTC).date().replace(day=1) - timedelta(days=800)
    conn.execute(text("SELECT audit.ensure_month_partitions('audit.audit_event', :d, 1)"),
                 {"d": old})  # fmt: skip
    # An old first link, seeded as the owner with the hash the database computes.
    conn.execute(text("SET LOCAL session_replication_role = replica"))
    conn.execute(
        text("INSERT INTO audit.audit_event (org_id, at, seq, actor_kind, action, object_type, "
             "outcome, prev_hash) VALUES (:o, :at, 1, 'system', 'retention.test', 'partition', "
             "'success', repeat('0', 64))"),
        {"o": org, "at": old},
    )  # fmt: skip
    conn.execute(
        text("UPDATE audit.audit_event e SET hash = audit.event_hash(e) WHERE org_id = :o"),
        {"o": org},
    )
    conn.execute(text("INSERT INTO audit.chain_head (org_id, seq, hash) SELECT org_id, seq, hash "
                      "FROM audit.audit_event WHERE org_id = :o"), {"o": org})  # fmt: skip
    conn.execute(text("SET LOCAL session_replication_role = origin"))
    as_role(conn, "utinix_audit_shipper", org)
    conn.execute(text("INSERT INTO audit.siem_cursor (org_id) VALUES (:o)"), {"o": org})
    conn.execute(text("RESET ROLE"))

    drop = text(
        "SELECT audit.drop_month_partitions_before('audit.audit_event', current_date - 365)"
    )
    conn.execute(text("SET LOCAL ROLE utinix_audit_retention"))
    conn.execute(text("SAVEPOINT s"))
    with pytest.raises(DBAPIError, match="the SIEM has not been sent"):
        conn.execute(drop)
    conn.execute(text("ROLLBACK TO SAVEPOINT s"))
    conn.execute(text("RESET ROLE"))

    as_role(conn, "utinix_audit_shipper", org)
    conn.execute(text("UPDATE audit.siem_cursor SET seq = 1 WHERE org_id = :o"), {"o": org})
    conn.execute(text("RESET ROLE"))
    conn.execute(text("SET LOCAL ROLE utinix_audit_retention"))
    assert conn.execute(drop).scalar_one() >= 1
