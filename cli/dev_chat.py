"""Dev-only chat path on the Spark: a local database, sample documents, the API, a question.

    cli/utinix chat db        start Postgres on 127.0.0.1:15432, migrate, create the API login
    cli/utinix chat seed      embed the sample documents with Forge and publish them in Vault
    cli/utinix chat api       run the API (foreground; `chat start` = bg): it signs users in through
                              Keycloak when `keystone up` has run, else uses the dev identity
    cli/utinix chat ask [--as USER] TEXT   ask through POST /api/v1/chats/{id}/messages
    cli/utinix lens worker    run the Lens worker (foreground; `lens start` = background)
    cli/utinix lens add FILE --collection NAME   store a file and queue it for ingestion
    cli/utinix lens jobs      recent ingestion jobs (ids, states, counts; never content)

Everything here is local and synthetic. The documents are made-up samples, not regulations.
With Keycloak up, the CLI signs in as a test user (`cli/keystone_dev.py`) and sends the
session cookie and CSRF token like a browser; otherwise the dev identity (one fixed user, org
and groups) answers every request.
Passwords are random, kept in ~/.local/state/utinix-dev (mode 600), never printed.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import json
import mimetypes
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

from utinix.cortex.catalogue import Catalogue, load_catalogue
from utinix.cortex.client import VLLMCortex
from utinix.vault.api import create_chunk_repository, create_engine, create_object_store
from utinix.vault.ports import NewChunk
from utinix_server import gateway_engine
from utinix_synth.db import RUNTIME, ensure_runtime, secret

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
CONTAINER = "utinix-dev-db"
VOLUME = "utinix-dev-db-data"
IMAGE = "pgvector/pgvector:0.8.7-pg17"
PORT = 15432
API_LOGIN = "utinix_dev_api"
WORKER_LOGIN = "utinix_dev_worker"
AUDIT_LOGIN = "utinix_dev_audit"
AUDIT_DB = "utinix_audit"
API_URL = "http://127.0.0.1:8000"
DEV_ROLES = "knowledge_owner"  # the dev user's admin role, until Keystone issues roles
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


# `utinix litellm on|off` writes the engine here, so a restart from the console keeps it.
ENGINE_FILE = RUNTIME / "gateway-engine"


def litellm_on() -> bool:
    """True when the engine is ``litellm`` (ADR 0027): generation goes via the proxy.

    ``UTINIX_GATEWAY_ENGINE`` wins; otherwise the saved choice in ``ENGINE_FILE``, which is
    copied into the environment so the API started from here sees the same engine.
    """
    if gateway_engine.ENGINE_ENV not in os.environ and ENGINE_FILE.exists():
        saved = ENGINE_FILE.read_text(encoding="utf-8").strip()
        os.environ[gateway_engine.ENGINE_ENV] = saved or "vllm"
    return os.environ.get(gateway_engine.ENGINE_ENV, "vllm") == "litellm"


# `utinix litellm claude on|off` writes the Claude mode here (ADR 0030).
CLAUDE_FILE = RUNTIME / "claude"


def claude_on() -> bool:
    """True when Claude is in the model menu; ``UTINIX_CLAUDE`` wins over the saved mode."""
    if gateway_engine.CLAUDE_ENV not in os.environ and CLAUDE_FILE.exists():
        saved = CLAUDE_FILE.read_text(encoding="utf-8").strip()
        os.environ[gateway_engine.CLAUDE_ENV] = saved or "off"
    return os.environ.get(gateway_engine.CLAUDE_ENV, "off") == "on"


def local_cortex() -> None:
    """Point Cortex at the Forge servers on this machine, as ``cli/console.py`` does.

    With the LiteLLM switch on, the ``reason`` server is left to the gateway engine, which points
    it at the proxy, and the proxy key comes from the dev state (``litellm-master-key``, mode 600)
    unless set: ``cli/utinix litellm up`` starts the proxy with the same key.
    """
    raw = yaml.safe_load((ROOT / "deploy/cortex/catalogue.yaml").read_text(encoding="utf-8"))
    claude_on()  # copies the saved mode into the environment; the API checks it at start-up
    if litellm_on():
        os.environ.setdefault(gateway_engine.KEY_ENV, secret("litellm-master-key"))
    for name, spec in raw["servers"].items():
        if name == "reason" and litellm_on():
            continue
        os.environ.setdefault(
            f"UTINIX_CORTEX_URL_{name.upper().replace('-', '_')}",
            f"http://127.0.0.1:{int(spec['port']) + FORGE_PORT_OFFSET}",
        )


def dev_cortex(catalogue: Catalogue) -> VLLMCortex:
    """Cortex as the API builds it (``utinix_server.main``): via the LiteLLM proxy, with its
    key, when the switch is on; straight to vLLM otherwise. Call ``local_cortex`` first."""
    auth = gateway_engine.proxy_auth(os.environ)
    gateway_engine.apply_gateway_engine(os.environ)
    return VLLMCortex(catalogue) if auth is None else VLLMCortex(catalogue, proxy_auth=auth)


def db_url(user: str, password: str, database: str = "utinix") -> str:
    return f"postgresql+psycopg://{user}:{password}@127.0.0.1:{PORT}/{database}"


def hmac_key_file() -> Path:
    """The dev HMAC key, stable across restarts (#73)."""
    path = ensure_runtime() / "api-hmac-key"
    if not path.exists():
        path.write_bytes(secrets.token_bytes(32))
        with contextlib.suppress(OSError):
            path.chmod(0o600)  # Windows may not honour the mode; dev only.
    return path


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
    # The utinix (application) database keeps its own migrations; the utinix_audit database is
    # separate so its writer role can only INSERT and its retention runs on its own schedule.
    env = {**os.environ, "UTINIX_MIGRATOR_URL": db_url("postgres", admin)}
    migrate = ["uv", "run", "--quiet", "alembic", "upgrade", "head"]
    subprocess.run(migrate, cwd=BACKEND, env=env, check=True)  # noqa: S603 - fixed argv
    # Audit database: create it on first run, then apply its own migrations (#73).
    sync_url = db_url("postgres", admin, "postgres")
    with create_sync_engine(sync_url, isolation_level="AUTOCOMMIT").begin() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM pg_database WHERE datname = :d"), {"d": AUDIT_DB}
        ).first()
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{AUDIT_DB}"'))
    audit_env = {
        **os.environ,
        "UTINIX_AUDIT_MIGRATOR_URL": db_url("postgres", admin, AUDIT_DB),
    }
    audit_migrate = [
        "uv", "run", "--quiet", "alembic", "-c", "migrations/audit/alembic.ini", "upgrade", "head",
    ]  # fmt: skip
    subprocess.run(audit_migrate, cwd=BACKEND, env=audit_env, check=True)  # noqa: S603 - fixed argv
    logins = [
        (API_LOGIN, "utinix_api", "db-api-password", "utinix"),
        (WORKER_LOGIN, "utinix_worker", "db-worker-password", "utinix"),
        (AUDIT_LOGIN, "utinix_audit_writer", "db-audit-password", AUDIT_DB),
    ]
    # Roles live on the cluster, so ALTER/CREATE ROLE runs on the utinix connection as before.
    with create_sync_engine(db_url("postgres", admin)).begin() as conn:
        for login, group, secret_name, _ in logins:
            password = secret(secret_name)  # urlsafe characters only: safe inside quotes
            exists = conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": login})
            verb = "ALTER" if exists.first() else "CREATE"
            conn.execute(text(f"{verb} ROLE {login} LOGIN PASSWORD '{password}'"))
            conn.execute(text(f"GRANT {group} TO {login}"))
    hmac_key_file()  # create the HMAC key file once, so the first restart doesn't scramble it.
    sys.stdout.write(
        f"dev databases ready on 127.0.0.1:{PORT}: utinix + {AUDIT_DB} (container {CONTAINER})\n"
    )


async def _seed() -> None:
    local_cortex()
    engine = create_engine(db_url("postgres", secret("db-admin-password")))
    cortex = dev_cortex(load_catalogue(ROOT / "deploy/cortex/catalogue.yaml"))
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


def _identity_env() -> dict[str, str]:
    """Keystone's settings when Keycloak is set up, else the dev identity."""
    from keystone_dev import api_env  # noqa: PLC0415 - it imports this module

    keystone = api_env()
    if keystone:
        sys.stderr.write("identity: Keystone sessions through Keycloak\n")
        return keystone
    sys.stderr.write("identity: the fixed dev user (run `cli/utinix keystone up` for sign-in)\n")
    return {
        "UTINIX_DEV_IDENTITY": "1",
        "UTINIX_DEV_USER": USER,
        "UTINIX_DEV_ORG_ID": str(ORG_ID),
        "UTINIX_DEV_GROUPS": GROUPS,
        "UTINIX_DEV_ROLES": DEV_ROLES,
    }


def _auth(user: str | None, *, mutating: bool) -> dict[str, str]:
    """Headers for a request as `user`: a fresh Keystone session, or none (dev identity)."""
    from keystone_dev import api_env, sign_in  # noqa: PLC0415 - it imports this module

    if not api_env():
        return {}
    return sign_in(user or "knowledge-owner").headers(mutating=mutating)


def pulse_env() -> dict[str, str]:
    """Logs to the folder the collector tails into Loki, and traces to the collector (#95).

    Same defaults as the Makefile (``make pulse-up``, ``make dev-api``); a value already in the
    environment wins.
    """
    return {
        "UTINIX_LOG_DIR": os.environ.get(
            "UTINIX_LOG_DIR", str(Path.home() / ".local/state/utinix/logs")
        ),
        "UTINIX_OTLP_ENDPOINT": os.environ.get("UTINIX_OTLP_ENDPOINT", "http://127.0.0.1:14318"),
    }


def cmd_api() -> None:
    local_cortex()
    env = {
        **os.environ,
        "UTINIX_DATABASE_URL": db_url(API_LOGIN, secret("db-api-password")),
        "UTINIX_AUDIT_DATABASE_URL": db_url(AUDIT_LOGIN, secret("db-audit-password"), AUDIT_DB),
        "UTINIX_HMAC_KEY_FILE": str(hmac_key_file()),
        **_identity_env(),
        "UTINIX_DEV_SOURCES": str(RUNTIME / "sources.json"),
        **pulse_env(),
        "UTINIX_METRICS_PORT": "19464",
    }
    os.chdir(BACKEND)
    os.execvpe("uv", ["uv", "run", "--quiet", "utinix-api"], env)  # noqa: S606, S607 - fixed argv


def cmd_lens_worker() -> None:
    local_cortex()
    env = {
        **os.environ,
        "UTINIX_WORKER_DATABASE_URL": db_url(WORKER_LOGIN, secret("db-worker-password")),
        "UTINIX_DEV_ORG_ID": str(ORG_ID),
        "UTINIX_DEV_SOURCES": str(RUNTIME / "sources.json"),
        **pulse_env(),
        "UTINIX_METRICS_PORT": "19467",  # the utinix-lens-worker job in prometheus.yml
    }
    os.chdir(BACKEND)
    os.execvpe("uv", ["uv", "run", "--quiet", "utinix-lens-worker"], env)  # noqa: S606, S607 - fixed argv


TERMINAL = {"succeeded", "quarantined"}


async def _lens_add(  # noqa: PLR0913 - keyword-only after the file
    name: str, data: bytes, collection: str, family: str | None, *, wait: bool, user: str | None
) -> None:
    """Store FILE as the dev user, then queue it through the real admin endpoint."""
    # Imported here: the worker module pulls in the Cortex client this command does not need.
    from utinix.lens.api import PIPELINE_VERSION  # noqa: PLC0415
    from utinix_server.lens_worker import default_object_root  # noqa: PLC0415

    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    engine = create_engine(db_url(API_LOGIN, secret("db-api-password")))
    try:
        store = create_object_store(engine, ORG_ID, default_object_root(os.environ))
        object_id = await store.put(data, mime=mime, privacy_class="ORG")
    finally:
        await engine.dispose()
    body: dict[str, str] = {"collection_id": collection, "object_ref": str(object_id),
                            "filename": name}  # fmt: skip
    if family:
        body["doc_family_id"] = family
    # Same file, collection and family: same key, so re-running `lens add` returns the first job.
    # A new pipeline version is a new key: the job runs again and refreshes the stored passages.
    asked = json.dumps([PIPELINE_VERSION, body], sort_keys=True)
    key = hashlib.sha256(asked.encode()).hexdigest()[:40]
    auth = _auth(user, mutating=True)
    async with httpx.AsyncClient(base_url=API_URL, timeout=30, headers=auth) as client:
        response = await client.post(
            "/admin/v1/ingestions", json=body, headers={"Idempotency-Key": key}
        )
        if response.status_code != 202:
            sys.exit(f"HTTP {response.status_code}: {response.text}")
        job = response.json()
        sys.stdout.write(f"queued job {job['job_id']} ({job['state']})\n")
        started = time.monotonic()
        while wait and job["state"] not in TERMINAL and time.monotonic() - started < 600:
            await asyncio.sleep(2)
            job = (await client.get(f"/admin/v1/ingestions/{job['job_id']}")).json()
        if wait:
            sys.stdout.write(json.dumps(job, indent=1) + "\n")
            if job["state"] != "succeeded":
                sys.exit(1)


def cmd_lens_jobs(limit: int) -> None:
    query = (
        "SELECT j.id, j.status, j.attempts, coalesce(j.error_code, ''), "
        "coalesce(j.failure_detail, ''), coalesce(j.chunk_count, 0), coalesce(c.name, ''), "
        "to_char(j.created_at, 'YYYY-MM-DD HH24:MI') FROM knowledge.ingestion_job j "
        "LEFT JOIN knowledge.collection c ON c.id = j.collection_id "
        "ORDER BY j.created_at DESC LIMIT :n"
    )
    with create_sync_engine(db_url("postgres", secret("db-admin-password"))).connect() as conn:
        rows = conn.execute(text(query), {"n": limit}).all()
    if not rows:
        sys.stdout.write("no ingestion jobs yet\n")
    for r in rows:
        failure = f"  {r[3]}:{r[4]}" if r[3] else ""
        sys.stdout.write(f"{r[7]}  {r[0]}  {r[1]:<11} try {r[2]}  {r[5]:>4} chunks  "
                         f"{r[6]}{failure}\n")  # fmt: skip


async def _ask(question: str, user: str | None) -> None:
    base = "http://127.0.0.1:8000/api/v1/chats"
    auth = _auth(user, mutating=True)
    started = time.monotonic()
    async with httpx.AsyncClient(timeout=120, headers=auth) as client:
        created = await client.post(base, json={"prompt": question})  # the server picks the id
        if created.status_code != 201:
            sys.exit(f"HTTP {created.status_code}: {created.text}")
        chat_id = created.json()["id"]
        sys.stdout.write(f"chat {chat_id}\n")
        await _stream(client, f"{base}/{chat_id}/messages", question, started)


async def _stream(client: httpx.AsyncClient, url: str, question: str, started: float) -> None:
    async with client.stream("POST", url, json={"content": question}) as response:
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
    ask.add_argument("--as", dest="user", help="Keycloak test user, e.g. hr-staff")
    ask.add_argument("text", nargs="+")
    sub.add_parser("lens-worker")
    add = sub.add_parser("lens-add")
    add.add_argument("file", type=Path)
    add.add_argument("--collection", required=True, help="collection name or id, e.g. HR")
    add.add_argument("--family", help="document family id; a new file in it supersedes the old")
    add.add_argument("--wait", action="store_true", help="wait for the worker and show the result")
    add.add_argument("--as", dest="user", help="Keycloak test user (default knowledge-owner)")
    jobs = sub.add_parser("lens-jobs")
    jobs.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    if args.cmd == "db":
        cmd_db()
    elif args.cmd == "seed":
        asyncio.run(_seed())
    elif args.cmd == "api":
        cmd_api()
    elif args.cmd == "lens-worker":
        cmd_lens_worker()
    elif args.cmd == "lens-add":
        data = args.file.read_bytes()
        asyncio.run(
            _lens_add(
                args.file.name, data, args.collection, args.family, wait=args.wait, user=args.user
            )
        )
    elif args.cmd == "lens-jobs":
        cmd_lens_jobs(args.limit)
    else:
        asyncio.run(_ask(" ".join(args.text), args.user))


if __name__ == "__main__":
    main()
