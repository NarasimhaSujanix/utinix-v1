"""Start-up for the containers of the Utinix_AI_DGX_Spark stack (compose.yaml).

    stack.py secrets        write the random passwords and keys, once
    stack.py setup          migrate both databases, create the logins and the first collection
    stack.py api            the API            (utinix-api)
    stack.py lens-worker    the Lens worker    (utinix-lens-worker)
    stack.py scan-worker    the upload scanner (utinix-scan-worker)

Passwords live in files on a volume, are never printed, and are never in the compose file or in
an image: each process builds its database address from them here, just before it starts.

The same steps as `cli/utinix chat db` and `chat api`, which do them for local processes. With no
`UTINIX_OIDC_ISSUER` every request acts as one fixed development user, so the web ports must stay
on 127.0.0.1 (compose.yaml does that) until Keycloak is configured.
"""

from __future__ import annotations

import os
import secrets
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path

DEV = uuid.uuid5(uuid.NAMESPACE_URL, "https://utinix.ai/dev")  # as cli/dev_chat.py
ORG_ID = str(uuid.uuid5(DEV, "org"))
COLLECTION_ID = str(uuid.uuid5(DEV, "collection"))
AUDIT_DB = "utinix_audit"
# Who may read what goes into the first collection. Vault refuses a chunk that nobody may read, so
# a collection without a group cannot take a document (I-5).
EVERYONE = "all-staff"
# login, the role it is granted, the folder of the secrets volume its password is in. Each folder is
# a volume of its own: every process has the same user, so file modes keep nothing apart, and the
# Lens worker opens files that strangers wrote.
LOGINS = (
    ("utinix_stack_api", "utinix_api", "api"),
    ("utinix_stack_worker", "utinix_worker", "worker"),
    ("utinix_stack_audit", "utinix_audit_writer", "api"),
)
FOLDER_OF = {login: folder for login, _, folder in LOGINS}
DB_WAIT_SECONDS = 120


def _folder(env: Mapping[str, str], name: str, default: str) -> Path:
    return Path(env.get(name, default))


def _secrets(env: Mapping[str, str]) -> Path:
    return _folder(env, "STACK_SECRETS", "/secrets")


def _admin_file(env: Mapping[str, str]) -> Path:
    return _folder(env, "STACK_DB_SECRET", "/db-secret") / "admin-password"


def _login_file(env: Mapping[str, str], login: str) -> Path:
    return _secrets(env) / FOLDER_OF[login] / login


def _hmac_file(env: Mapping[str, str]) -> Path:
    return _secrets(env) / "api" / "hmac-key"


def organisation(env: Mapping[str, str]) -> str:
    """One organisation for the API, both workers and the first collection."""
    return env.get("UTINIX_ORG_ID") or ORG_ID


def collection(org: str) -> str:
    """The first collection's id: another organisation gets its own, not the development one."""
    return COLLECTION_ID if org == ORG_ID else str(uuid.uuid5(uuid.UUID(org), "collection"))


def _write_once(path: Path, make: Callable[[], bytes], mode: int) -> None:
    """Write a secret unless it exists: the database volume outlives a restart, so a new
    password would lock the stack out of its own data."""
    if path.exists():
        return
    part = path.with_suffix(".part")
    part.unlink(missing_ok=True)
    descriptor = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(descriptor, "wb") as file:
        file.write(make())
    part.chmod(mode)  # whatever the umask was
    part.replace(path)


def make_secrets(env: Mapping[str, str]) -> None:
    def password() -> bytes:
        return secrets.token_urlsafe(24).encode()  # these characters are safe in a URL and SQL

    # Postgres reads this one as its own user; the volume is mounted in the database only.
    _write_once(_admin_file(env), password, 0o444)
    for login, _, _ in LOGINS:
        _write_once(_login_file(env, login), password, 0o600)
    _write_once(_hmac_file(env), lambda: secrets.token_bytes(32), 0o600)


def database_url(env: Mapping[str, str], login: str, database: str) -> str:
    path = _admin_file(env) if login == "postgres" else _login_file(env, login)
    password = path.read_text(encoding="utf-8").strip()
    host = env.get("STACK_DB_HOST", "db:5432")
    return f"postgresql+psycopg://{login}:{password}@{host}/{database}"


def process_env(role: str, env: Mapping[str, str]) -> dict[str, str]:
    """The environment of one process. What compose sets wins over the defaults here."""
    settings = {
        "UTINIX_DEV_ORG_ID": organisation(env),
        "UTINIX_DEV_SOURCES": "/state/sources.json",
    }
    if role == "api":
        settings |= {
            "UTINIX_DATABASE_URL": database_url(env, "utinix_stack_api", "utinix"),
            "UTINIX_AUDIT_DATABASE_URL": database_url(env, "utinix_stack_audit", AUDIT_DB),
            "UTINIX_HMAC_KEY_FILE": str(_hmac_file(env)),
        }
        if not env.get("UTINIX_OIDC_ISSUER"):
            settings |= {
                "UTINIX_DEV_IDENTITY": "1",
                "UTINIX_DEV_USER": "dev-user",
                "UTINIX_DEV_GROUPS": f"{EVERYONE},billing,field-staff",
                "UTINIX_DEV_ROLES": "knowledge_owner",
            }
    else:
        settings["UTINIX_WORKER_DATABASE_URL"] = database_url(env, "utinix_stack_worker", "utinix")
    # A variable compose passes through unset arrives as "": that is not a value.
    return settings | {name: value for name, value in env.items() if value}


def _wait_for_database(url: str) -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.exc import OperationalError

    engine = create_engine(url)
    deadline = time.monotonic() + DB_WAIT_SECONDS
    while True:
        try:
            engine.connect().close()
        except OperationalError:
            if time.monotonic() > deadline:
                raise SystemExit("stack: the database did not answer") from None
            time.sleep(1)
        else:
            engine.dispose()
            return


def _migrate(config: str, variable: str, url: str) -> None:
    backend = os.environ.get("STACK_BACKEND", "/app/backend")
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", config, "upgrade", "head"],
        cwd=backend,
        env={**os.environ, variable: url},
        check=True,
    )


def setup(env: Mapping[str, str]) -> None:
    """Safe to run again: every step looks first."""
    from sqlalchemy import create_engine, text

    server = database_url(env, "postgres", "postgres")
    _wait_for_database(server)
    with create_engine(server, isolation_level="AUTOCOMMIT").connect() as conn:
        found = conn.execute(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": AUDIT_DB}
        )
        if found.first() is None:
            conn.execute(text(f'CREATE DATABASE "{AUDIT_DB}"'))
    app = database_url(env, "postgres", "utinix")
    _migrate("alembic.ini", "UTINIX_MIGRATOR_URL", app)
    audit = database_url(env, "postgres", AUDIT_DB)
    org = organisation(env)
    _migrate("migrations/audit/alembic.ini", "UTINIX_AUDIT_MIGRATOR_URL", audit)
    with create_engine(app).begin() as conn:
        for login, role, _ in LOGINS:
            password = _login_file(env, login).read_text(encoding="utf-8").strip()
            found = conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": login})
            verb = "CREATE" if found.first() is None else "ALTER"
            conn.execute(text(f"{verb} ROLE {login} LOGIN PASSWORD '{password}'"))
            conn.execute(text(f"GRANT {role} TO {login}"))
        conn.execute(
            text(
                "INSERT INTO knowledge.collection "
                "(id, org_id, name, privacy_class, default_audience) "
                "VALUES (:id, :org, 'Knowledge', 'ORG', ARRAY[:everyone]) "
                "ON CONFLICT (id) DO UPDATE SET default_audience = excluded.default_audience "
                "WHERE knowledge.collection.default_audience = '{}'"
            ),
            {"id": collection(org), "org": org, "everyone": EVERYONE},
        )
    sys.stdout.write(f"stack: ready (collection {collection(org)})\n")


PROCESSES = {
    "api": "utinix-api",
    "lens-worker": "utinix-lens-worker",
    "scan-worker": "utinix-scan-worker",
}


def main(argv: list[str]) -> None:
    command = argv[1] if len(argv) == 2 else ""
    if command == "secrets":
        make_secrets(os.environ)
    elif command == "setup":
        setup(os.environ)
    elif command in PROCESSES:
        program = PROCESSES[command]
        os.execvpe(program, [program], process_env(command, os.environ))
    else:
        raise SystemExit(f"usage: stack.py {'|'.join(['secrets', 'setup', *PROCESSES])}")


if __name__ == "__main__":
    main(sys.argv)
