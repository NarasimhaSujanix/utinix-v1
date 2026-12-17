"""Dev-only chat path on the Spark: a local database, sample documents, the API, a question.

    cli/utinix chat db        start Postgres on 127.0.0.1:15432, migrate, create the API login
    cli/utinix chat seed      embed the sample documents with Forge and publish them in Vault
    cli/utinix chat api       run the API with the dev identity (foreground; `chat start` = bg)
    cli/utinix chat ask TEXT  ask through POST /api/v1/chats/{id}/messages and print the events

Everything here is local and synthetic. The documents are made-up samples, not regulations.
The dev identity (one fixed user, org and groups) stands in for Keystone until it lands.
Passwords are random, kept in $XDG_RUNTIME_DIR/utinix-dev (tmpfs, mode 600), never printed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import yaml
from sqlalchemy import create_engine as create_sync_engine
from sqlalchemy import text

from utinix.cortex.catalogue import load_catalogue
from utinix.cortex.client import VLLMCortex
from utinix.vault.api import create_chunk_repository, create_engine
from utinix.vault.ports import NewChunk

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR", str(Path.home() / ".local/state"))) / "utinix-dev"
CONTAINER = "utinix-dev-db"
VOLUME = "utinix-dev-db-data"
IMAGE = "pgvector/pgvector:0.8.7-pg17"
PORT = 15432
API_LOGIN = "utinix_dev_api"
DEV = uuid.uuid5(uuid.NAMESPACE_URL, "https://utinix.ai/dev")
ORG_ID = uuid.uuid5(DEV, "org")
USER = "dev-user"
GROUPS = "all-staff,billing,field-staff"
FORGE_PORT_OFFSET = 10000  # catalogue port 8000 -> local 18000 (cli/console.py OFFSET)

# Made-up sample documents. Each paragraph is one clause and one chunk.
SAMPLES = [
    {
        "title": "Sample Supply Code: theft and tampering (synthetic)",
        "audience": ["billing", "field-staff"],
        "clauses": [
            "Clause 4.1. Meter tampering means any act that makes the meter record less energy "
            "than is consumed, including bypassing, opening the seal or using a magnet.",
            "Clause 4.2. Where tampering is established, the consumer shall pay three times the "
            "assessed energy charge for the period of tampering, limited to twelve months.",
            "Clause 4.3. The assessing officer shall give the consumer seven days to file "
            "objections before the final assessment order is passed.",
        ],
    },
    {
        "title": "Sample New Connection Procedure (synthetic)",
        "audience": ["billing", "field-staff"],
        "clauses": [
            "Step 1. A low-tension domestic connection is released within seven days of a "
            "complete application where no network extension is needed.",
            "Step 2. Where a network extension is needed, the connection is released within "
            "thirty days of payment of the estimate.",
            "Step 3. The security deposit for a domestic connection is two months of the "
            "average expected bill.",
        ],
    },
    {
        "title": "Sample Leave Rules for Staff (synthetic)",
        "audience": ["hr"],
        "clauses": [
            "Rule 7. Earned leave accrues at thirty days a year and may be accumulated up to "
            "three hundred days.",
        ],
    },
]


def local_cortex() -> None:
    """Point Cortex at the Forge servers on this machine, as ``cli/console.py`` does."""
    raw = yaml.safe_load((ROOT / "deploy/cortex/catalogue.yaml").read_text(encoding="utf-8"))
    for name, spec in raw["servers"].items():
        os.environ.setdefault(
            f"UTINIX_CORTEX_URL_{name.upper().replace('-', '_')}",
            f"http://127.0.0.1:{int(spec['port']) + FORGE_PORT_OFFSET}",
        )


def secret(name: str) -> str:
    RUNTIME.mkdir(parents=True, exist_ok=True)
    RUNTIME.chmod(0o700)
    path = RUNTIME / name
    if not path.exists():
        path.write_text(secrets.token_urlsafe(24), encoding="utf-8")
        path.chmod(0o600)
    return path.read_text(encoding="utf-8").strip()


def db_url(user: str, password: str) -> str:
    return f"postgresql+psycopg://{user}:{password}@127.0.0.1:{PORT}/utinix"


def _docker(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *args], check=check, capture_output=True, text=True)  # noqa: S603, S607 - fixed argv


def cmd_db() -> None:
    admin = secret("db-admin-password")
    state = _docker("inspect", "-f", "{{.State.Running}}", CONTAINER, check=False)
    if state.returncode != 0:
        _docker(
            "run", "-d", "--name", CONTAINER, "-p", f"127.0.0.1:{PORT}:5432",
            "-e", f"POSTGRES_PASSWORD={admin}", "-e", "POSTGRES_DB=utinix",
            "-v", f"{VOLUME}:/var/lib/postgresql/data", IMAGE,
        )  # fmt: skip
    elif state.stdout.strip() != "true":
        _docker("start", CONTAINER)
    for _ in range(60):
        if _docker("exec", CONTAINER, "pg_isready", "-U", "postgres", check=False).returncode == 0:
            break
        time.sleep(1)
    else:
        sys.exit("Postgres did not become ready")
    time.sleep(1)
    env = {**os.environ, "UTINIX_MIGRATOR_URL": db_url("postgres", admin)}
    migrate = ["uv", "run", "--quiet", "alembic", "upgrade", "head"]
    subprocess.run(migrate, cwd=BACKEND, env=env, check=True)  # noqa: S603 - fixed argv
    password = secret("db-api-password")  # urlsafe characters only: safe inside quotes
    with create_sync_engine(db_url("postgres", admin)).begin() as conn:
        exists = conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": API_LOGIN})
        verb = "ALTER" if exists.first() else "CREATE"
        conn.execute(text(f"{verb} ROLE {API_LOGIN} LOGIN PASSWORD '{password}'"))
        conn.execute(text(f"GRANT utinix_api TO {API_LOGIN}"))
    sys.stdout.write(f"dev database ready on 127.0.0.1:{PORT} (container {CONTAINER})\n")


async def _seed() -> None:
    local_cortex()
    engine = create_engine(db_url("postgres", secret("db-admin-password")))
    cortex = VLLMCortex(load_catalogue(ROOT / "deploy/cortex/catalogue.yaml"))
    repo = create_chunk_repository(engine)
    collection = uuid.uuid5(DEV, "collection")
    manifest_path = RUNTIME / "sources.json"
    manifest: dict[str, dict[str, str]] = {}
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text("INSERT INTO knowledge.collection (id, org_id, name, privacy_class) "
                     "VALUES (:id, :org, 'Dev samples', 'ORG') ON CONFLICT (id) DO NOTHING"),
                {"id": collection, "org": ORG_ID},
            )  # fmt: skip
        for doc in SAMPLES:
            document = uuid.uuid5(DEV, str(doc["title"]))
            async with engine.begin() as conn:
                await conn.execute(
                    text("INSERT INTO knowledge.document (id, org_id, collection_id, title) "
                         "VALUES (:id, :org, :c, :t) ON CONFLICT (id) DO NOTHING"),
                    {"id": document, "org": ORG_ID, "c": collection, "t": doc["title"]},
                )  # fmt: skip
            clauses = list(doc["clauses"])
            vectors = await cortex.embed(clauses, kind="document")
            chunks = [
                NewChunk(
                    content=content,
                    embedding=vector,
                    audience=frozenset(doc["audience"]),
                    clause_key=f"c{i}",
                )
                for i, (content, vector) in enumerate(zip(clauses, vectors, strict=True), 1)
            ]
            version = await repo.publish_version(
                ORG_ID, document, chunks, datetime.now(UTC) - timedelta(minutes=1)
            )
            manifest[str(version)] = {"document_id": str(document), "title": str(doc["title"])}
            sys.stdout.write(f"published {len(chunks)} chunks: {doc['title']}\n")
    finally:
        await cortex.aclose()
        await engine.dispose()
    RUNTIME.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=1), encoding="utf-8")


def cmd_api() -> None:
    local_cortex()
    env = {
        **os.environ,
        "UTINIX_DATABASE_URL": db_url(API_LOGIN, secret("db-api-password")),
        "UTINIX_DEV_IDENTITY": "1",
        "UTINIX_DEV_USER": USER,
        "UTINIX_DEV_ORG_ID": str(ORG_ID),
        "UTINIX_DEV_GROUPS": GROUPS,
        "UTINIX_DEV_SOURCES": str(RUNTIME / "sources.json"),
        "UTINIX_METRICS_PORT": "19464",
        "UTINIX_OTLP_ENDPOINT": "http://127.0.0.1:14318",
    }
    os.chdir(BACKEND)
    os.execvpe("uv", ["uv", "run", "--quiet", "utinix-api"], env)  # noqa: S606, S607 - fixed argv


async def _ask(question: str) -> None:
    url = f"http://127.0.0.1:8000/api/v1/chats/{uuid.uuid4()}/messages"
    started = time.monotonic()
    async with (
        httpx.AsyncClient(timeout=120) as client,
        client.stream("POST", url, json={"content": question}) as response,
    ):
        if response.status_code != 200:
            body = await response.aread()
            sys.exit(f"HTTP {response.status_code}: {body.decode()}")
        async for line in response.aiter_lines():
            if not line.startswith("data: "):
                continue
            event = json.loads(line[6:])
            kind = event.pop("type")
            for key in ("seq", "message_id", "ts"):
                event.pop(key, None)
            took = f"{time.monotonic() - started:5.1f}s"
            if kind == "text.delta":
                sys.stdout.write(f"{took}  answer    {event['text']}\n")
            elif kind == "citation":
                sys.stdout.write(f"{took}  [{event['ref']}] {event['title']}\n"
                                 f"         \"{event['quote']}\"\n")  # fmt: skip
            else:
                sys.stdout.write(f"{took}  {kind:9} {json.dumps(event) if event else ''}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("db")
    sub.add_parser("seed")
    sub.add_parser("api")
    ask = sub.add_parser("ask")
    ask.add_argument("text", nargs="+")
    args = parser.parse_args()
    if args.cmd == "db":
        cmd_db()
    elif args.cmd == "seed":
        asyncio.run(_seed())
    elif args.cmd == "api":
        cmd_api()
    else:
        asyncio.run(_ask(" ".join(args.text)))


if __name__ == "__main__":
    main()
