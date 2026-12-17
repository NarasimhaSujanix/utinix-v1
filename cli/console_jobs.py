"""Running `cli/utinix` commands for the console page, and the list of commands it may run.

The console never does anything the CLI cannot: every button is one `cli/utinix` command, run
here as an argument list (never a shell) inside a pty so colours and progress show. Arguments
are checked against `COMMANDS` first: the leading words must be a known command, and extra
arguments are accepted only where the command takes them, in the shape it takes them.

Jobs live in memory only: the last 50, each with at most 2 MB of output. A command that takes
typed text (`ask`, `chat ask`) is shown while it runs but neither its text nor its output is
kept (I-1).
"""

from __future__ import annotations

import codecs
import fcntl
import os
import pty
import queue
import re
import secrets
import select
import signal
import struct
import subprocess
import termios
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, cast

from console_base import ROOT, now_iso

UTINIX = ROOT / "cli" / "utinix"
MAX_JOBS = 50
MAX_OUTPUT = 2 * 1024 * 1024
MAX_RUNNING = 8
MAX_ARGS = 32
MAX_TEXT = 4000
NOT_KEPT = "[output not kept: this command takes typed text (I-1)]\n"
HIDDEN = "…"  # stands in for typed text in a stored or echoed job


@dataclass(frozen=True)
class Command:
    args: tuple[str, ...]
    title: str
    group: str
    mutating: bool = False
    slow: bool = False
    takes: str | None = None
    rule: str | None = None  # how the extra arguments are checked; see _RULES
    private: bool = False  # takes typed text: never stored

    @property
    def id(self) -> str:
        return ".".join(self.args)

    def spec(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "args": list(self.args),
            "title": self.title,
            "group": self.group,
            "mutating": self.mutating,
            "slow": self.slow,
            "takes": self.takes,
        }


# How a command's extra arguments are checked (see _RULES), and the hint the page shows.
_HINTS = {
    "name": "NAME",
    "names": "NAME ...",
    "names?": "[NAME ...]",
    "name_n": "NAME [N]",
    "n": "[N]",
    "live": "[--speed N] [--every S]",
    "bench": "NAME [--users 1,8,32] [--tokens N]",
    "ask": "[-a NAME] TEXT",
    "text": "TEXT",
}
_PRIVATE = ("ask", "text")  # typed text: never stored


def _c(words: str, title: str, group: str, flags: str = "", rule: str | None = None) -> Command:
    """flags: m = mutating (changes what runs or is stored), s = slow (over 10 s)."""
    return Command(
        args=tuple(words.split()),
        title=title,
        group=group,
        mutating="m" in flags,
        slow="s" in flags,
        takes=_HINTS[rule] if rule else None,
        rule=rule,
        private=rule in _PRIVATE,
    )


_ALL, _SVC, _MOD, _PUL, _API = "Everything", "Services", "Models", "Pulse", "API"
_CHAT, _SYN, _CHK, _CON = "Chat", "Synthetic data", "Checks", "Console"

# Everything in `utinix help`, except what would stop the console itself (see FORBIDDEN) and
# `chat api`, which runs in the foreground and never returns.
COMMANDS: tuple[Command, ...] = (
    _c("up", "Start everything: models, Pulse, API, console", _ALL, "ms"),
    _c("status", "Every port: up or down, response time, memory against the floor", _ALL),
    _c("urls", "Every link worth opening", _ALL),
    _c("help", "Every command of the CLI", _ALL),
    _c(
        "start",
        "Start one service: a model, api, synth-live, dev-db, sources-db, pulse",
        _SVC,
        "ms",
        "name",
    ),
    _c("stop", "Stop one service (same names as start)", _SVC, "ms", "name"),
    _c("restart", "Stop one service and start it again", _SVC, "ms", "name"),
    _c("pause", "Freeze one service in place (SIGSTOP or docker pause)", _SVC, "m", "name"),
    _c("resume", "Let a paused service run again", _SVC, "m", "name"),
    _c("models up", "Start the three model servers, one at a time", _MOD, "ms"),
    _c("models down", "Stop every model server and free its memory", _MOD, "ms"),
    _c("models restart", "Stop and start the model servers", _MOD, "ms"),
    _c("models start", "Start one model server, or a candidate", _MOD, "ms", "names"),
    _c("models stop", "Stop one model server", _MOD, "ms", "names"),
    _c("models status", "Model servers: pid, health and free memory", _MOD),
    _c("models smoke", "Smoke and latency check against the running models", _MOD, "s"),
    _c("models check", "Validate the catalogue and the memory budget", _MOD),
    _c("models logs", "Last lines of one model server's log", _MOD, "", "name_n"),
    _c("pulse up", "Start the Pulse stack", _PUL, "ms"),
    _c("pulse down", "Stop the Pulse stack (its data is kept)", _PUL, "m"),
    _c("pulse status", "Pulse containers and Prometheus target health", _PUL),
    _c("pulse check", "Validate Prometheus, the alert rules and the collector", _PUL, "s"),
    _c("pulse alert-test", "Send a test alert through Alertmanager", _PUL, "m"),
    _c("pulse logs", "Last lines of one Pulse container's log", _PUL, "", "name_n"),
    _c("api start", "Start the API without the dev identity", _API, "m"),
    _c("api stop", "Stop the API", _API, "m"),
    _c("api restart", "Stop and start the API without the dev identity", _API, "m"),
    _c("api status", "Ask the API's health endpoint", _API),
    _c("api logs", "Last lines of the API's log", _API, "", "n"),
    _c("chat up", "Models, dev database, sample documents, then the API", _CHAT, "ms"),
    _c("chat db", "Start and migrate the dev database", _CHAT, "ms"),
    _c("chat seed", "Embed and publish the sample documents", _CHAT, "ms"),
    _c("chat start", "Start the API with the dev identity", _CHAT, "m"),
    _c("chat stop", "Stop the API", _CHAT, "m"),
    _c("chat restart", "Stop and start the API with the dev identity", _CHAT, "m"),
    _c("chat ask", "Ask through the real chat endpoint", _CHAT, "s", "text"),
    _c("synth up", "Build HRMS, billing and TrueRead, sync staff, publish documents", _SYN, "ms"),
    _c("synth reset", "Drop the three source databases and build them again", _SYN, "ms"),
    _c("synth live", "Start the live feed", _SYN, "m", "live"),
    _c("synth live-once", "Catch the sources up to the clock once", _SYN, "m"),
    _c("synth live-stop", "Stop the live feed", _SYN, "m"),
    _c("synth check", "Consistency checks in every source database", _SYN, "s"),
    _c("synth keys", "Compute the answer keys for the EX cases", _SYN, "ms"),
    _c("synth logs", "Last lines of the live feed's log", _SYN, "", "n"),
    _c("test", "Status, then a fixed test through embed, rerank and an answer", _CHK, "s"),
    _c("check", "All code gates: lint, types, walls, tests, budget, Pulse configs", _CHK, "s"),
    _c("bench", "Speed: first word and tokens a second, N users at once", _CHK, "s", "bench"),
    _c(
        "compare",
        "The same four utility questions to swift and each candidate",
        _CHK,
        "s",
        "names?",
    ),
    _c("ask", "Ask a model from the terminal", _CHK, "s", "ask"),
    _c("logs", "Last lines of any log", "Logs", "", "name_n"),
    _c("console status", "Is the console up", _CON),
    _c("console start", "Start the console (it is running if you can read this)", _CON, "m"),
    _c("console open", "Open the console in the Spark's browser", _CON),
    _c("console logs", "Last lines of the console's log", _CON, "", "n"),
    _c("console build", "Build the console page from cli/console-ui", _CON, "ms"),
    _c("console dev", "Start the page's Vite dev server on :5175", _CON, "m"),
    _c("console dev-stop", "Stop the page's Vite dev server", _CON, "m"),
)

# Commands that would stop the process answering the request.
FORBIDDEN: tuple[tuple[str, ...], ...] = (
    ("down",),
    ("console", "stop"),
    ("console", "restart"),
    ("stop", "console"),
    ("restart", "console"),
    ("pause", "console"),
)

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_COUNT = re.compile(r"[1-9][0-9]{0,4}")
_NUMBER = re.compile(r"[0-9]{1,6}(\.[0-9]{1,3})?")
_USERS = re.compile(r"[0-9]{1,3}(,[0-9]{1,3}){0,7}")


class CommandError(ValueError):
    """The request is not a command the console may run."""


class BusyError(RuntimeError):
    """Another command that changes things is still running."""


def _names(extra: list[str], least: int, most: int) -> str | None:
    if not least <= len(extra) <= most:
        return "wrong number of names"
    bad = [word for word in extra if not _NAME.fullmatch(word)]
    return f"not a name: {bad[0]!r}" if bad else None


def _name_n(extra: list[str]) -> str | None:
    if not 1 <= len(extra) <= 2:
        return "give a name and, if you like, a number of lines"
    if not _NAME.fullmatch(extra[0]):
        return f"not a name: {extra[0]!r}"
    return None if len(extra) == 1 or _COUNT.fullmatch(extra[1]) else "N must be a number"


def _options(extra: list[str], allowed: dict[str, re.Pattern[str]]) -> str | None:
    if len(extra) % 2:
        return "every option needs a value"
    for option, value in zip(extra[::2], extra[1::2], strict=True):
        if option not in allowed:
            return f"unknown option {option!r}"
        if not allowed[option].fullmatch(value):
            return f"bad value for {option}"
    return None


def _text(extra: list[str]) -> str | None:
    text = " ".join(extra)
    if not text.strip() or len(text) > MAX_TEXT:
        return f"type 1 to {MAX_TEXT} characters"
    if re.search(r"[\x00-\x08\x0b-\x1f]", text):
        return "text may not hold control characters"
    return None


def _ask(extra: list[str]) -> str | None:
    if extra[:1] not in (["-a"], ["--alias"]):
        return _text(extra)
    if len(extra) < 2 or not _NAME.fullmatch(extra[1]):
        return "-a needs a model name"
    return _text(extra[2:])


def _count(extra: list[str]) -> str | None:
    fine = not extra or (len(extra) == 1 and _COUNT.fullmatch(extra[0]) is not None)
    return None if fine else "N must be a number"


_RULES: dict[str, Callable[[list[str]], str | None]] = {
    "name": lambda extra: _names(extra, 1, 1),
    "names": lambda extra: _names(extra, 1, 8),
    "names?": lambda extra: _names(extra, 0, 8),
    "name_n": _name_n,
    "n": _count,
    "live": lambda extra: _options(extra, {"--speed": _NUMBER, "--every": _NUMBER}),
    "bench": lambda extra: (
        _names(extra[:1], 1, 1) or _options(extra[1:], {"--users": _USERS, "--tokens": _COUNT})
    ),
    "ask": _ask,
    "text": _text,
}


def validate(args: object) -> tuple[Command, list[str]]:
    """The command these arguments name, and the checked arguments. Raises CommandError."""
    given = cast(list[object], args) if isinstance(args, list) else []
    if not given or len(given) > MAX_ARGS:
        raise CommandError("send {args: [...]} with 1 to 32 words")
    words: list[str] = []
    for word in given:
        if not isinstance(word, str) or not word or len(word) > MAX_TEXT:
            raise CommandError("every argument must be a non-empty string")
        words.append(word)
    for banned in FORBIDDEN:
        if tuple(words[: len(banned)]) == banned:
            raise CommandError(
                f"`utinix {' '.join(banned)}` would stop the console that runs it; "
                "use a terminal for that"
            )
    matches = [c for c in COMMANDS if tuple(words[: len(c.args)]) == c.args]
    if not matches:
        raise CommandError(f"`utinix {' '.join(words[:2])}` is not a command the console runs")
    command = max(matches, key=lambda c: len(c.args))
    extra = words[len(command.args) :]
    if command.rule is None:
        if extra:
            raise CommandError(f"`utinix {' '.join(command.args)}` takes no arguments")
        return command, words
    problem = _RULES[command.rule](extra)
    if problem is not None:
        raise CommandError(f"`utinix {' '.join(command.args)} {command.takes}`: {problem}")
    return command, words


def argv_for(command: Command, words: list[str]) -> list[str]:
    """What is passed to cli/utinix. Typed text goes after `--` so it is never read as an option."""
    if not command.private:
        return words
    extra = words[len(command.args) :]
    named = command.rule == "ask" and extra[:1] in (["-a"], ["--alias"])
    alias = extra[:2] if named else []
    return [*command.args, *alias, "--", *extra[len(alias) :]]


def shown_args(command: Command, words: list[str]) -> list[str]:
    """The arguments as stored and echoed: typed text is replaced by a mark (I-1)."""
    return [*command.args, HIDDEN] if command.private else list(words)


@dataclass
class Job:
    id: str
    args: list[str]
    started: str
    mutating: bool
    private: bool
    began: float = field(default_factory=time.monotonic)
    ended: str | None = None
    code: int | None = None
    ms: int | None = None
    pid: int | None = None
    size: int = 0
    chunks: deque[str] = field(default_factory=deque[str])
    events: queue.SimpleQueue[dict[str, Any]] = field(
        default_factory=queue.SimpleQueue[dict[str, Any]]
    )
    listening: bool = True  # the request that started it is still reading

    def view(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "args": self.args,
            "started": self.started,
            "ended": self.ended,
            "code": self.code,
            "ms": self.ms,
        }

    def output(self) -> str:
        return NOT_KEPT if self.private else "".join(self.chunks)


class Runner:
    """Starts jobs, keeps the last 50, and lets one command that changes things run at a time.

    One at a time because the commands share state: two model loads race on free memory, and
    a stop in the middle of a start leaves neither done. Read-only commands may overlap.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: deque[Job] = deque()
        # Something else that changes things and must not overlap (the classic page's model
        # actions): returns what is running, or None.
        self.other_busy: Callable[[], str | None] = lambda: None
        self.on_finish: list[Callable[[Job, str], None]] = []

    # ---- reading
    def jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            return [job.view() for job in reversed(self._jobs)]

    def job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            for job in self._jobs:
                if job.id == job_id:
                    return {**job.view(), "output": job.output()}
        return None

    def busy(self) -> str | None:
        """The command that changes things and is running now, if any."""
        with self._lock:
            return self._busy()

    def _busy(self) -> str | None:
        for job in self._jobs:
            if job.mutating and job.code is None:
                return "utinix " + " ".join(job.args)
        return None

    def pending(self) -> dict[str, str]:
        """{NAME: action} for running `utinix start|stop|restart|pause|resume NAME` jobs."""
        with self._lock:
            return {
                job.args[1]: job.args[0]
                for job in self._jobs
                if job.code is None and len(job.args) == 2 and job.args[0] in _SERVICE_ACTIONS
            }

    # ---- starting and stopping
    def start(self, args: object) -> Job:
        """Check the arguments and start the command. Raises CommandError or BusyError."""
        command, words = validate(args)
        with self._lock:
            running = [job for job in self._jobs if job.code is None]
            if command.mutating:
                busy = self._busy() or self.other_busy()
                if busy:
                    raise BusyError(f"`{busy}` is still running; wait for it or cancel it")
            if len(running) >= MAX_RUNNING:
                raise BusyError(f"{MAX_RUNNING} commands are already running")
            job = Job(
                id=secrets.token_hex(6),
                args=shown_args(command, words),
                started=now_iso(),
                mutating=command.mutating,
                private=command.private,
            )
            self._jobs.append(job)
            while len(self._jobs) > MAX_JOBS:
                oldest = next((j for j in self._jobs if j.code is not None), None)
                if oldest is None:
                    break
                self._jobs.remove(oldest)
        job.events.put({"t": "start", "job": job.id, "args": job.args, "at": job.started})
        threading.Thread(
            target=self._run, args=(job, argv_for(command, words)), daemon=True
        ).start()
        return job

    def cancel(self, job_id: str) -> bool:
        """SIGTERM the job's process group. Services it already started keep running: they
        left the group when they were detached."""
        with self._lock:
            job = next((j for j in self._jobs if j.id == job_id), None)
            pid = job.pid if job is not None and job.code is None else None
        if pid is None:
            return False
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            return False
        return True

    def _say(self, job: Job, text: str) -> None:
        if not text:
            return
        with self._lock:
            if not job.private:
                job.chunks.append(text)
                job.size += len(text)
                while job.size > MAX_OUTPUT and len(job.chunks) > 1:
                    job.size -= len(job.chunks.popleft())
            listening = job.listening
        if listening:
            job.events.put({"t": "out", "data": text})

    def _run(self, job: Job, argv: list[str]) -> None:
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
        env = {**os.environ, "TERM": "xterm-256color", "COLUMNS": "120", "LINES": "40"}
        try:
            # Fixed program, checked arguments, no shell. A new session, so cancel can signal
            # the whole group, and so nothing here shares the console's own process group.
            proc = subprocess.Popen(  # noqa: S603 - argv was checked by validate()
                [str(UTINIX), *argv],
                cwd=ROOT,
                stdin=subprocess.DEVNULL,
                stdout=slave,
                stderr=slave,
                start_new_session=True,
                env=env,
            )
        except OSError as exc:
            os.close(master)
            os.close(slave)
            self._say(job, f"could not run cli/utinix: {type(exc).__name__}\r\n")
            self._finish(job, 127)
            return
        os.close(slave)
        with self._lock:
            job.pid = proc.pid
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        while True:
            ready, _, _ = select.select([master], [], [], 0.2)
            if ready:
                try:
                    data = os.read(master, 65536)
                except OSError:
                    break  # EIO: every writer has closed the pty
                if not data:
                    break
                self._say(job, decoder.decode(data))
            elif proc.poll() is not None:
                break  # it exited and the pty is drained (a detached child may still hold it)
        os.close(master)
        code = proc.wait()
        self._finish(job, code if code >= 0 else 128 - code)

    def _finish(self, job: Job, code: int) -> None:
        with self._lock:
            job.ms = round((time.monotonic() - job.began) * 1000)
            job.ended = now_iso()
            job.code = code
            output = "" if job.private else "".join(job.chunks)
        for hook in self.on_finish:
            hook(job, output)
        job.events.put({"t": "exit", "code": code, "ms": job.ms})

    def stop_listening(self, job: Job) -> None:
        """The page went away; the command goes on, but nothing queues up for it."""
        with self._lock:
            job.listening = False


_SERVICE_ACTIONS = frozenset({"start", "stop", "restart", "pause", "resume"})


def service_args(action: str, name: str) -> list[str]:
    """`utinix <action> NAME`: the CLI maps the name to the right per-part command."""
    if action not in _SERVICE_ACTIONS:
        raise CommandError(
            f"unknown action {action!r}; use one of {', '.join(sorted(_SERVICE_ACTIONS))}"
        )
    return [action, name]
