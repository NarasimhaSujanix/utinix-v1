"""Every service on the Spark as one table: what it is, whether it is up, and what may be done.

State comes from four cheap looks at the machine, taken once per snapshot: /proc (process state,
memory, start time), `ss` (which pid listens on which port), `docker inspect` (our containers)
and a health probe per port, all probes in parallel with a short timeout. A stopped process
(SIGSTOP) or a paused container is reported as `paused` and is not probed: it would only hang.

Nothing here changes anything. Actions are `cli/utinix` commands, run by `console_jobs`.
Also here: the host facts for the overview and the log files under the CLI's state folders.
"""

from __future__ import annotations

import os
import re
import shutil
import socket
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, cast

import yaml
from console_base import IST, ROOT, Cached, iso, now_iso, run, run_lenient

CATALOGUE = ROOT / "deploy" / "cortex" / "catalogue.yaml"
OFFSET = 10000  # run-local.sh serves catalogue port + 10000 on 127.0.0.1
_RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR") or Path.home() / ".local/state")
CLI_STATE = _RUNTIME / "utinix-cli"
FORGE_STATE = _RUNTIME / "utinix-forge"
CONSOLE_PORT = int(os.environ.get("UTINIX_CONSOLE_PORT", "13080"))
LAN_IP = os.environ.get("UTINIX_LAN_IP", "192.168.0.127")
FLOOR_GIB = 30
API_PORT = 8000
PROBE_TIMEOUT_S = 0.7  # the overview must answer in under a second
GIB = 1024**3
MAX_LOG_LINES = 2000
MAX_LINE_CHARS = 4000
TAIL_BYTES = 2 * 1024 * 1024
ACTIONS = ("start", "stop", "restart", "pause", "resume")

# The Pulse stack (deploy/pulse/compose.yaml): id, name, compose service, port, probe, link.
# `cli/console.py status` prints the same rows, so the two never disagree.
PULSE: tuple[tuple[str, str, str, int, str, str | None], ...] = (
    ("grafana", "Grafana (office LAN)", "grafana", 13000, "/api/health", f"http://{LAN_IP}:13000"),
    ("prometheus", "Prometheus", "prometheus", 19090, "/-/ready", "http://127.0.0.1:19090/alerts"),
    ("alertmanager", "Alertmanager", "alertmanager", 19093, "/-/ready", "http://127.0.0.1:19093"),
    ("loki", "Loki (logs, 180 d)", "loki", 13100, "/ready", None),
    ("tempo", "Tempo (traces)", "tempo", 13200, "/ready", None),
    ("otelcol", "OTel collector health", "otelcol", 13133, "/", None),
    ("otlp-grpc", "OTLP gRPC in", "otelcol", 14317, "tcp", None),
    ("otlp-http", "OTLP HTTP in", "otelcol", 14318, "tcp", None),
    ("node-exporter", "node-exporter", "node-exporter", 19100, "/metrics", None),
)
_PULSE_WHAT = {
    "grafana": "Dashboards, read-only for the office",
    "prometheus": "Metrics and alert rules",
    "alertmanager": "Routes alerts to email",
    "loki": "Log store, kept 180 days (I-11)",
    "tempo": "Trace store",
    "otelcol": "Collector: applies the no-content allowlist before anything is stored (I-1)",
    "otlp-grpc": "Where services send telemetry (gRPC)",
    "otlp-http": "Where services send telemetry (HTTP)",
    "node-exporter": "Host metrics: memory, disk, load",
}


# ------------------------------------------------------------------ probes
def check(
    port: int, probe: str, timeout: float, host: str = "127.0.0.1"
) -> tuple[bool, str, float]:
    """(up, detail, milliseconds) for one port. probe: an HTTP path, or "tcp"."""
    start = time.perf_counter()
    try:
        if probe == "tcp":
            with socket.create_connection((host, port), timeout=timeout):
                code = 0
        else:
            req = urllib.request.Request(f"http://{host}:{port}{probe}")
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed local URL
                code = resp.status
        up, detail = True, ("open" if code == 0 else f"HTTP {code}")
    except urllib.error.HTTPError as exc:
        # Loki and Tempo answer 503 for ~15 s after a start while their ingester settles.
        up, detail = False, "starting" if exc.code == 503 else f"HTTP {exc.code}"
    except OSError as exc:
        up, detail = False, "refused" if isinstance(exc, ConnectionRefusedError) else "no answer"
        if isinstance(exc, urllib.error.URLError) and isinstance(
            exc.reason, ConnectionRefusedError
        ):
            detail = "refused"
    return up, detail, round((time.perf_counter() - start) * 1000, 1)


def catalogue() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(CATALOGUE.read_text(encoding="utf-8"))
    return data


# ------------------------------------------------------------------ /proc, ss, docker, nvidia-smi
@dataclass(frozen=True)
class Proc:
    pid: int
    ppid: int
    pgrp: int
    state: str  # R, S, T (stopped), Z, ...
    rss: int  # bytes
    start_ticks: int
    comm: str


_PAGE = os.sysconf("SC_PAGE_SIZE")
_TICK = os.sysconf("SC_CLK_TCK")


def parse_stat(text: str) -> Proc | None:
    """One /proc/<pid>/stat line. The command name may hold spaces and brackets."""
    head, _, tail = text.rpartition(")")
    pid, _, comm = head.partition(" (")
    fields = tail.split()
    if not pid.isdigit() or len(fields) < 22:
        return None
    return Proc(
        pid=int(pid),
        ppid=int(fields[1]),
        pgrp=int(fields[2]),
        state=fields[0],
        rss=int(fields[21]) * _PAGE,
        start_ticks=int(fields[19]),
        comm=comm,
    )


def scan_procs() -> dict[int, Proc]:
    procs: dict[int, Proc] = {}
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue
        try:
            proc = parse_stat(
                Path(entry.path, "stat").read_text(encoding="utf-8", errors="replace")
            )
        except OSError:
            continue  # it exited between the listing and the read
        if proc is not None:
            procs[proc.pid] = proc
    return procs


def cmdline(pid: int) -> str:
    try:
        return (
            Path(f"/proc/{pid}/cmdline")
            .read_bytes()
            .replace(b"\0", b" ")
            .decode("utf-8", "replace")
        )
    except OSError:
        return ""


def _boot_time() -> float:
    for line in Path("/proc/stat").read_text(encoding="utf-8").splitlines():
        if line.startswith("btime "):
            return float(line.split()[1])
    return time.time() - time.monotonic()


_BOOT = _boot_time()


def group_of(procs: dict[int, Proc], pid: int) -> list[Proc]:
    """Every process in the same process group (a model server and its engine, uv and its child)."""
    leader = procs.get(pid)
    return [] if leader is None else [p for p in procs.values() if p.pgrp == leader.pgrp]


def tree_of(procs: dict[int, Proc], pid: int) -> list[Proc]:
    """A process and everything below it (a container's init and its children)."""
    children: dict[int, list[Proc]] = {}
    for proc in procs.values():
        children.setdefault(proc.ppid, []).append(proc)
    found: list[Proc] = []
    todo = [procs[pid]] if pid in procs else []
    while todo:
        proc = todo.pop()
        found.append(proc)
        todo.extend(children.get(proc.pid, []))
    return found


def listening_pids() -> dict[int, int]:
    """port -> pid for TCP listeners this user owns (`ss` hides other users' pids)."""
    pids: dict[int, int] = {}
    for line in (run(["ss", "-ltnpH"], timeout=2) or "").splitlines():
        fields = line.split()
        match = re.search(r"pid=(\d+)", line)
        if len(fields) < 4 or match is None:
            continue
        port = fields[3].rsplit(":", 1)[-1]
        if port.isdigit():
            pids.setdefault(int(port), int(match.group(1)))
    return pids


def docker_states(names: list[str]) -> dict[str, tuple[str, int, str]]:
    """name -> (status, pid, started) for the containers that exist. One `docker inspect`."""
    if not names:
        return {}
    fmt = "{{.Name}}|{{.State.Status}}|{{.State.Pid}}|{{.State.StartedAt}}"
    states: dict[str, tuple[str, int, str]] = {}
    for line in run_lenient(["docker", "inspect", "-f", fmt, *names], timeout=3).splitlines():
        parts = line.strip().split("|")
        if len(parts) == 4 and parts[2].isdigit():
            states[parts[0].lstrip("/")] = (parts[1], int(parts[2]), parts[3])
    return states


def _gpu_apps() -> dict[int, int]:
    """pid -> bytes of GPU memory. On the Spark this is unified memory that /proc does not show."""
    query = ["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"]
    apps: dict[int, int] = {}
    for line in (run(query, timeout=3) or "").splitlines():
        pid, _, used = (part.strip() for part in line.partition(","))
        if pid.isdigit() and used.isdigit():
            apps[int(pid)] = int(used) * 1024 * 1024
    return apps


def _gpu() -> dict[str, Any] | None:
    """The GPU line of the overview; None when nvidia-smi has no usable numbers (unified memory)."""
    query = [
        "nvidia-smi",
        "--query-gpu=name,memory.used,memory.total,utilization.gpu",
        "--format=csv,noheader,nounits",
    ]
    lines = (run(query, timeout=3) or "").splitlines()
    if not lines:
        return None
    parts = [part.strip() for part in lines[0].split(",")]
    try:
        used, total, load = (float(part) for part in parts[1:4])
    except ValueError:
        return None  # "[N/A]" on the DGX Spark: the GPU shares the host's memory
    if len(parts) != 4 or total <= 0:
        return None
    return {
        "name": parts[0],
        "used_gib": round(used / 1024, 1),
        "total_gib": round(total / 1024, 1),
        "utilisation_pct": load,
    }


_GPU_APPS = Cached(10, _gpu_apps)
_GPU = Cached(30, _gpu)


# ------------------------------------------------------------------ host
def memory() -> dict[str, float]:
    info = dict(
        line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines() if ":" in line
    )

    def gib(key: str) -> float:
        return round(int(info[key].split()[0]) / 1048576, 1)

    return {
        "available_gib": gib("MemAvailable"),
        "total_gib": gib("MemTotal"),
        "floor_gib": FLOOR_GIB,
    }


def host() -> dict[str, Any]:
    disk = shutil.disk_usage(ROOT)
    mem = memory()
    return {
        "name": socket.gethostname(),
        "lan_ip": LAN_IP,
        "now": now_iso(),
        "memory": {key: mem[key] for key in ("total_gib", "available_gib", "floor_gib")},
        "gpu": _GPU.get(),
        "load": [round(value, 2) for value in os.getloadavg()],
        "disk": {"free_gib": round(disk.free / GIB, 1), "total_gib": round(disk.total / GIB, 1)},
    }


# ------------------------------------------------------------------ the table
@dataclass(frozen=True)
class ServiceDef:
    id: str
    layer: str
    name: str
    what: str
    kind: str  # model | process | container | compose
    owner: str
    port: int | None
    probe: str | None  # an HTTP path, "tcp", or None for a process with no port
    url: str | None
    required: bool  # a working chat path needs it
    start_command: str  # shown after `utinix `
    control: str | None = None  # NAME in `utinix start|stop|restart|pause|resume NAME`
    log: str | None = None
    model: str | None = None  # Forge server name: its pid file names the process
    container: str | None = None
    pattern: str | None = None  # command line of a process that has no port
    host: str = "127.0.0.1"  # a container on an internal Docker network has no host port


def model_pid(name: str) -> int | None:
    """The pid in run-local.sh's pid file, if it is still a vLLM process (pids are reused)."""
    try:
        pid = int((FORGE_STATE / f"{name}.pid").read_text().strip())
        alive = b"vllm" in Path(f"/proc/{pid}/cmdline").read_bytes()
    except (OSError, ValueError):
        return None
    return pid if alive else None


def _model_defs() -> list[ServiceDef]:
    cat = catalogue()
    aliases: dict[str, list[str]] = {}
    for alias, spec in cat.get("aliases", {}).items():
        aliases.setdefault(str(spec["server"]), []).append(str(alias))
    defs: list[ServiceDef] = []
    for name, spec in cat["servers"].items():
        candidate = bool(spec.get("candidate"))
        if candidate and model_pid(name) is None:
            continue  # candidates are listed only while they run
        served = ", ".join(aliases.get(name, []))
        what = {
            "chat": f"Writes the answers: aliases {served}",
            "embed": "Turns text into vectors for retrieval",
            "rerank": "Scores each passage against the question",
        }.get(str(spec.get("kind")), "Model server")
        if candidate:
            what = "Candidate model, for evaluation only: nothing in the answer path uses it"
        short = str(spec["model"]).split("/")[-1]
        defs.append(
            ServiceDef(
                id=f"forge.{name}",
                layer="cortex-forge",
                name=f"{name} ({short}, {spec['memory_limit_gib']:g} GiB)",
                what=what,
                kind="model",
                owner="Lourdu Raju",
                port=int(spec["port"]) + OFFSET,
                probe="/health",
                url=None,
                required=not candidate,
                start_command=f"models start {name}",
                control=name,
                log=name,
                model=name,
            )
        )
    return sorted(defs, key=lambda d: not d.required)


def _engine() -> str:
    """The API's gateway engine as `utinix litellm on|off` saved it: litellm or vllm."""
    state = Path(os.environ.get("UTINIX_DEV_STATE") or Path.home() / ".local/state/utinix-dev")
    try:
        saved = (state / "gateway-engine").read_text(encoding="utf-8").strip()
    except OSError:
        saved = ""
    return os.environ.get("UTINIX_GATEWAY_ENGINE") or saved or "vllm"


def _claude() -> str:
    """Claude in the model menu (ADR 0030), as `utinix litellm claude on|off` saved it."""
    state = Path(os.environ.get("UTINIX_DEV_STATE") or Path.home() / ".local/state/utinix-dev")
    try:
        saved = (state / "claude").read_text(encoding="utf-8").strip()
    except OSError:
        saved = ""
    return os.environ.get("UTINIX_CLAUDE") or saved or "off"


def definitions() -> list[ServiceDef]:
    """Every service, in the order a question meets them, then what watches and feeds them."""
    local = "http://127.0.0.1"
    fixed = [
        ServiceDef(
            "weave.api", "weave", "Chat API",
            "The HTTP and SSE surface; Weave, Conduit and Vault's retrieval run inside it",
            "process", "Madhan", API_PORT, "/api/v1/healthz", f"{local}:{API_PORT}/api/v1/healthz",
            True, "chat start", control="api", log="api",
        ),
        ServiceDef(
            "vault.dev-db", "vault", "Dev database (Postgres 17, pgvector)",
            "Utinix's own database: identity, knowledge, conversations and the gateway log",
            "container", "Indra", 15432, "tcp", None,
            True, "chat db", control="dev-db", container="utinix-dev-db",
        ),
        ServiceDef(
            "keystone.keycloak", "keystone", "Keycloak (dev sign-in)",
            "Signs users in for Keystone: realm utinix, test users per group (keystone login U)",
            "container", "Rajesh", 18080, "/realms/utinix/.well-known/openid-configuration",
            f"{local}:18080/admin",
            False, "keystone up", control="keycloak", container="utinix-keycloak",
        ),
        ServiceDef(
            "bedrock.sources-db", "bedrock", "Sources database (synthetic)",
            "The invented utility's HRMS, billing and TrueRead systems, apart from Utinix's own",
            "container", "Lourdu Raju", 15433, "tcp", None,
            False, "start sources-db", control="sources-db", container="utinix-sources-db",
        ),
        ServiceDef(
            "lens.worker", "lens", "Lens ingestion worker",
            "Turns queued files into masked, embedded chunks in Vault (lens add FILE --collection)",
            "process", "Narasimha", None, None, None,
            False, "lens start", control="lens-worker", log="lens-worker",
            pattern="utinix-lens-worker",
        ),
        ServiceDef(
            "bedrock.synth-live", "bedrock", "Synthetic live feed",
            "Keeps the source systems moving: writes new events up to the clock every 5 minutes",
            "process", "Lourdu Raju", None, None, None,
            False, "synth live", control="synth-live", log="synth-live",
            pattern="-m utinix_synth live",
        ),
    ]  # fmt: skip
    fixed.append(
        ServiceDef(
            "conduit.litellm", "conduit",
            f"LiteLLM proxy (ADR 0027): API engine {_engine()} · Claude {_claude()}",
            "Carries answer generation to the reason model when UTINIX_GATEWAY_ENGINE=litellm; "
            "internal network only, no internet, no host port",
            "compose", "Dasharatha", 4000, "/health/readiness", None,
            False, "litellm up", control="litellm", container="utinix-litellm",
            host="172.30.27.10",
        )
    )  # fmt: skip
    pulse = [
        ServiceDef(
            f"pulse.{key}", "pulse", name, _PULSE_WHAT[key], "compose", "Lourdu Raju, Indra",
            port, probe, url, False, "pulse up",
            control="pulse", container=f"utinix-pulse-{service}-1",
        )
        for key, name, service, port, probe, url in PULSE
    ]  # fmt: skip
    rest = [
        ServiceDef(
            "weave.api-metrics", "weave", "API metrics",
            "The API's own metrics endpoint, which Prometheus scrapes; part of the API process",
            "process", "Lourdu Raju, Indra", 19464, "/metrics", None, False, "chat start",
        ),
        ServiceDef(
            "bedrock.console", "bedrock", "This console",
            "The page you are looking at, and the only thing it cannot stop",
            "process", "Lourdu Raju", CONSOLE_PORT, "/api/ping", f"{local}:{CONSOLE_PORT}",
            False, "console start", log="console",
        ),
        ServiceDef(
            "converse.admin-dev", "converse-admin", "Admin console dev server",
            "Vite dev server for web/admin, on a mocked admin API",
            "process", "Joel", 5174, "tcp", f"{local}:5174", False, "", log="admin",
        ),
        ServiceDef(
            "converse.chat-dev", "converse-chat", "Chat app dev server",
            "Vite dev server for web/chat",
            "process", "Ajith", 5173, "tcp", f"{local}:5173", False, "", log="chat",
        ),
    ]  # fmt: skip
    return [*_model_defs(), *fixed, *pulse, *rest]


@dataclass
class _Found:
    """Where one service's processes are, before its port is probed."""

    present: bool = False  # the process or container exists
    paused: bool = False
    pid: int | None = None
    members: list[Proc] = field(default_factory=list[Proc])
    since: str | None = None


def _since(proc: Proc) -> str:
    return iso(_BOOT + proc.start_ticks / _TICK)


def _container_since(started: str) -> str | None:
    """Docker's `2026-12-16T05:37:45.529461652Z` as ISO 8601 in IST."""
    try:
        when = datetime.fromisoformat(started[:19] + "+00:00")
    except ValueError:
        return None
    return when.astimezone(IST).isoformat(timespec="seconds")


def _locate(
    svc: ServiceDef,
    procs: dict[int, Proc],
    listeners: dict[int, int],
    containers: dict[str, tuple[str, int, str]],
) -> _Found:
    if svc.container is not None:
        state = containers.get(svc.container)
        if state is None or state[0] not in ("running", "paused", "restarting"):
            return _Found()
        return _Found(
            present=True,
            paused=state[0] == "paused",
            pid=state[1] or None,
            members=tree_of(procs, state[1]),
            since=_container_since(state[2]),
        )
    pids: list[int] = []
    if svc.model is not None:
        pid = model_pid(svc.model)
        pids = [] if pid is None else [pid]
    elif svc.pattern is not None:
        pattern = svc.pattern
        pids = sorted(
            p.pid
            for p in procs.values()
            if p.comm.startswith(("python", "uv")) and pattern in cmdline(p.pid)
        )
    elif svc.port is not None and svc.port in listeners:
        pids = [listeners[svc.port]]
    leaders = [procs[pid] for pid in pids if pid in procs]
    if not leaders:
        return _Found()
    groups = {leader.pgrp for leader in leaders}
    return _Found(
        present=True,
        paused=any(leader.state == "T" for leader in leaders),
        pid=leaders[0].pid,
        members=[p for p in procs.values() if p.pgrp in groups],
        since=_since(leaders[0]),
    )


def actions_for(state: str, controllable: bool) -> list[str]:
    """What makes sense right now. A paused service must be resumed before anything else:
    a stopped process does not see SIGTERM until it runs again."""
    if not controllable:
        return []
    return {
        "up": ["stop", "restart", "pause"],
        "down": ["start"],
        "paused": ["resume"],
        "starting": ["stop"],
    }.get(state, [])


def _state(svc: ServiceDef, found: _Found, up: bool | None, pending: str | None) -> str:
    if found.paused:
        return "paused"
    if up is None:  # no port to probe: running is all there is to know
        state = "up" if found.present else "down"
    else:
        state = "up" if up else "starting" if found.present else "down"
    if svc.control is not None and pending is not None:
        if state == "down" and pending in ("start", "restart", "resume"):
            return "starting"
        if state == "up" and pending in ("stop", "restart"):
            return "stopping"
    return state


_POOL = ThreadPoolExecutor(max_workers=24, thread_name_prefix="probe")

# Which `utinix start|stop|... NAME` commands are running: {NAME: action}. Set by console.py.
pending_actions: Callable[[], dict[str, str]] = dict


def _snapshot() -> list[dict[str, Any]]:
    defs = definitions()
    procs = scan_procs()
    listeners = listening_pids()
    containers = docker_states(sorted({d.container for d in defs if d.container}))
    gpu = _GPU_APPS.get()
    pending = pending_actions()
    logs = log_files()
    found = [_locate(svc, procs, listeners, containers) for svc in defs]

    def probe(pair: tuple[ServiceDef, _Found]) -> tuple[bool, float] | None:
        svc, where = pair
        if svc.port is None or svc.probe is None or where.paused:
            return None
        if svc.id == "bedrock.console":
            return True, 0.0  # this process is answering the request
        up, _, ms = check(svc.port, svc.probe, PROBE_TIMEOUT_S, svc.host)
        return up, ms

    probes = list(_POOL.map(probe, zip(defs, found, strict=True)))
    rows: list[dict[str, Any]] = []
    for svc, where, probed in zip(defs, found, probes, strict=True):
        action = pending.get(svc.control) if svc.control else None
        state = _state(svc, where, None if probed is None else probed[0], action)
        used = sum(p.rss for p in where.members) + sum(gpu.get(p.pid, 0) for p in where.members)
        rows.append(
            {
                "id": svc.id,
                "layer": svc.layer,
                "name": svc.name,
                "what": svc.what,
                "kind": svc.kind,
                "owner": svc.owner,
                "port": svc.port,
                "url": svc.url,
                "state": state,
                "required": svc.required,
                "latency_ms": probed[1] if probed is not None and probed[0] else None,
                "pid": where.pid,
                "memory_gib": round(used / GIB, 2) if where.members else None,
                "since": where.since,
                "actions": actions_for(state, svc.control is not None),
                "start_command": svc.start_command,
                "log": svc.log if svc.log in logs else None,
            }
        )
    return rows


_SNAPSHOT = Cached(1.0, _snapshot, stale_ok=False)


def services() -> list[dict[str, Any]]:
    """The Service rows of the contract, at most a second old."""
    return _SNAPSHOT.get()


def refresh() -> None:
    """Forget the last snapshot: something was just started or stopped."""
    _SNAPSHOT.invalidate()


def state_of(service_id: str) -> str | None:
    """One service's state from the same snapshot the overview shows; None if it is not listed.
    Anything that reports on a service (the Data page's live feed) asks here, so two routes
    can never disagree about it."""
    return next((row["state"] for row in services() if row["id"] == service_id), None)


def control_name(service_id: str) -> str | None:
    """The CLI's NAME for a service id, if the console may control it."""
    for svc in definitions():
        if svc.id == service_id:
            return svc.control
    return None


# ------------------------------------------------------------------ logs
_LOG_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def log_files() -> dict[str, Path]:
    """name -> file for every log in the CLI's and Forge's state folders.

    Names come only from this listing. A request names a log; it never supplies a path.
    """
    found: dict[str, Path] = {}
    for folder in (CLI_STATE, FORGE_STATE):
        try:
            entries = sorted(folder.glob("*.log"))
        except OSError:
            continue
        for entry in entries:
            name = entry.stem if entry.stem not in found else f"forge.{entry.stem}"
            if _LOG_NAME.fullmatch(name) and entry.is_file() and not entry.is_symlink():
                found[name] = entry
    return found


def log_infos() -> list[dict[str, Any]]:
    owners = {svc.log: svc.id for svc in definitions() if svc.log}
    for name in catalogue()["servers"]:
        owners.setdefault(str(name), f"forge.{name}")  # a stopped candidate keeps its log
    infos: list[dict[str, Any]] = []
    for name, path in log_files().items():
        try:
            stat = path.stat()
        except OSError:
            continue
        infos.append(
            {
                "name": name,
                "service": owners.get(name),
                "bytes": stat.st_size,
                "modified": iso(stat.st_mtime),
            }
        )
    return infos


def tail(path: Path, lines: int) -> list[str]:
    """The last `lines` lines (at most MAX_LOG_LINES), reading at most the last 2 MB."""
    wanted = max(1, min(lines, MAX_LOG_LINES))
    try:
        with path.open("rb") as handle:
            size = handle.seek(0, os.SEEK_END)
            handle.seek(max(0, size - TAIL_BYTES))
            data = handle.read()
    except OSError:
        return []
    text = data.decode("utf-8", errors="replace").splitlines()
    if size > TAIL_BYTES and text:
        text = text[1:]  # the first line was cut in half
    return [line[:MAX_LINE_CHARS] for line in text[-wanted:]]


def follow(path: Path, *, poll_s: float = 0.5) -> Iterator[str | None]:
    """New lines as they are written; None after each quiet poll, so the caller can time out
    or notice that nobody is listening. Starts at the end; restarts if the file is replaced."""
    try:
        position = path.stat().st_size
    except OSError:
        return
    pending = b""
    while True:
        try:
            size = path.stat().st_size
        except OSError:
            return
        if size < position:
            position, pending = 0, b""
        if size == position:
            yield None
            time.sleep(poll_s)
            continue
        try:
            with path.open("rb") as handle:
                handle.seek(position)
                chunk = handle.read(min(size - position, 1024 * 1024))
        except OSError:
            return
        position += len(chunk)
        *done, pending = (pending + chunk).split(b"\n")
        if len(pending) > 64 * 1024:  # a line with no end: show it rather than hold it
            done, pending = [*done, pending], b""
        for line in done:
            yield line.decode("utf-8", errors="replace")[:MAX_LINE_CHARS]


def tail_text(path: Path, limit: int = 8 * 1024 * 1024) -> str:
    """The end of a file as text, at most `limit` bytes of it."""
    try:
        with path.open("rb") as handle:
            size = handle.seek(0, os.SEEK_END)
            handle.seek(max(0, size - limit))
            return handle.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def synth_feed(text: str) -> tuple[str | None, int]:
    """(last tick, number of ticks) from the live feed's log: each tick prints its clock."""
    clocks = cast(list[str], re.findall(r'"clock":\s*"([^"]+)"', text))
    return (clocks[-1] if clocks else None), len(clocks)
