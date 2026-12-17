"""``python -m utinix_synth``: build, feed, check and score the synthetic sources.

    up      start the sources server, build HRMS, billing and TrueRead up to the world's "now",
            sync staff into Utinix identity and publish the documents (about 2 minutes)
    reset   the same, after dropping the three source databases
    live    keep the sources moving: every --every seconds, write the events up to the clock
    check   consistency checks in every database; non-zero exit if any fails
    keys    compute the answer keys by SQL and write them to $XDG_RUNTIME_DIR/utinix-dev

Output is counts and file paths only: never names, phones or document text (I-1).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import psycopg
import yaml

from utinix.cortex.catalogue import load_catalogue
from utinix.cortex.client import VLLMCortex
from utinix_synth import db
from utinix_synth.billing import writer as billing
from utinix_synth.corpus import publish as corpus
from utinix_synth.hrms import sync as hrms_sync
from utinix_synth.hrms import writer as hrms
from utinix_synth.trueread import writer as trueread
from utinix_synth.world import World, build_world
from utinix_synth.world.config import IST

ROOT = Path(__file__).resolve().parents[3]
FORGE_PORT_OFFSET = 10000  # as cli/dev_chat.py: Forge servers listen on catalogue port + 10000
KEYS_FILE = db.RUNTIME / "answer-keys.json"
MAX_STEP = timedelta(days=1)  # the live feed writes at most a day per call

Build = Callable[..., dict[str, int]]
_BUILDERS: dict[str, Build] = {
    "hrms": hrms.build,
    "billing": billing.build,
    "trueread": trueread.build,
}
_ADVANCERS: dict[str, Build] = {
    "hrms": hrms.advance,
    "billing": billing.advance,
    "trueread": trueread.advance,
}


def _out(obj: object) -> None:
    sys.stdout.write(json.dumps(obj, indent=2, default=str) + "\n")
    sys.stdout.flush()


def _build_one(name: str) -> tuple[str, dict[str, int], float]:
    """Runs in a worker process: each source builds from its own copy of the world."""
    started = time.monotonic()
    world = build_world()
    counts = _BUILDERS[name](world, until=world.now)
    return name, counts, round(time.monotonic() - started, 1)


def _local_cortex() -> VLLMCortex:
    raw = yaml.safe_load((ROOT / "deploy/cortex/catalogue.yaml").read_text(encoding="utf-8"))
    for name, spec in raw["servers"].items():
        os.environ.setdefault(
            f"UTINIX_CORTEX_URL_{name.upper().replace('-', '_')}",
            f"http://127.0.0.1:{int(spec['port']) + FORGE_PORT_OFFSET}",
        )
    return VLLMCortex(load_catalogue(ROOT / "deploy/cortex/catalogue.yaml"))


async def _publish(world: World) -> dict[str, int]:
    cortex = _local_cortex()
    try:
        return await corpus.publish(world, cortex)
    finally:
        await cortex.aclose()


def up(*, reset: bool, documents: bool) -> None:
    db.ensure_sources_server()
    if reset:
        for name in db.SOURCE_DATABASES:
            db.recreate_database(name)
    else:
        for name in db.SOURCE_DATABASES:
            if _loaded_until(name) is not None:
                _out({"skip": name, "reason": "already built; use reset to rebuild"})
            else:
                db.recreate_database(name)
    todo = [n for n in db.SOURCE_DATABASES if reset or _loaded_until(n) is None]
    with ProcessPoolExecutor(max_workers=len(todo) or 1) as pool:
        for name, counts, secs in pool.map(_build_one, todo):
            _out({"built": name, "seconds": secs, "rows": counts})
    world = build_world()
    _out({"identity_sync": hrms_sync.sync_identity(world)})
    if documents:
        _out({"documents": asyncio.run(_publish(world))})


def _loaded_until(name: str) -> datetime | None:
    try:
        with psycopg.connect(db.sources_admin_dsn(name)) as conn:
            value = db.get_meta(conn, "loaded_until")
    except (psycopg.OperationalError, psycopg.errors.UndefinedTable):
        return None  # database or meta table missing: not built
    return None if value is None else datetime.fromisoformat(value)


def advance_to(world: World, target: datetime) -> dict[str, dict[str, int]]:
    """Write every source's events up to ``target``, a day at a time."""
    written: dict[str, dict[str, int]] = {}
    for name, step in _ADVANCERS.items():
        since = _loaded_until(name)
        if since is None:
            raise RuntimeError(f"{name} is not built: run `up` first")
        totals: dict[str, int] = {}
        while since < target:
            until = min(target, since + MAX_STEP)
            for table, n in step(world, since=since, until=until).items():
                totals[table] = totals.get(table, 0) + n
            since = until
        written[name] = totals
    if any(written["hrms"].values()):
        written["identity_sync"] = hrms_sync.sync_identity(world)
    return written


def live(*, every: float, speed: float, once: bool) -> None:
    """Follow the clock. At speed 1 the world's clock is the wall clock in IST (today is the
    world's "now"); at speed N, simulated time runs N times faster from where the data stops."""
    world = build_world()
    start_wall = time.monotonic()
    start_world = min(t for n in db.SOURCE_DATABASES if (t := _loaded_until(n)) is not None)
    while True:
        if speed == 1:
            target = datetime.now(IST)
        else:
            target = start_world + timedelta(seconds=(time.monotonic() - start_wall) * speed)
        _out({"clock": target.isoformat(timespec="seconds"), "written": advance_to(world, target)})
        if once:
            return
        time.sleep(every)


def check() -> int:
    problems = {"hrms": hrms.check(), "billing": billing.check(), "trueread": trueread.check()}
    _out({"problems": problems})
    return 1 if any(problems.values()) else 0


def keys() -> None:
    world = build_world()
    answer = {
        "hrms": hrms.answer_keys(world),
        "billing": billing.answer_keys(world),
        "trueread": trueread.answer_keys(world),
        "documents": corpus.answer_keys(world),
    }
    db.RUNTIME.mkdir(parents=True, exist_ok=True)
    KEYS_FILE.write_text(json.dumps(answer, indent=2, default=str, ensure_ascii=False), "utf-8")
    KEYS_FILE.chmod(0o600)
    _out({"answer_keys": str(KEYS_FILE), "cases": sorted({k for v in answer.values() for k in v})})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="utinix_synth", description="Build, feed, check and score the synthetic sources."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("up", "reset"):
        p = sub.add_parser(name)
        p.add_argument("--no-documents", action="store_true", help="skip publishing documents")
    p = sub.add_parser("live")
    p.add_argument("--every", type=float, default=300.0, help="seconds between writes")
    p.add_argument("--speed", type=float, default=1.0, help="simulated seconds per real second")
    p.add_argument("--once", action="store_true", help="catch up to the clock once and stop")
    sub.add_parser("check")
    sub.add_parser("keys")
    args = parser.parse_args(argv)
    match args.command:
        case "up" | "reset":
            up(reset=args.command == "reset", documents=not args.no_documents)
        case "live":
            live(every=args.every, speed=args.speed, once=args.once)
        case "check":
            return check()
        case _:
            keys()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
