"""The twelve layers of docs/GUIDE.md as data, for the console's /api/v2 routes.

Owners, folders and the reviewer column are read from docs/GUIDE.md and .github/CODEOWNERS, so
this file never disagrees with them; the constants below are the fallback when a row is missing.
Everything computed here is about the repository itself: file and line counts, test counts, the
Protocols in each ports.py (read with `ast`, nothing is imported), git history and the names of
environment variables. Never values, and never anything a user typed (I-1).
"""

from __future__ import annotations

import ast
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from console_base import ROOT, Cached, run

GUIDE = ROOT / "docs" / "GUIDE.md"
CODEOWNERS = ROOT / ".github" / "CODEOWNERS"
ORG = "@SujanixPvtLtd"
MAX_FILES = 40
MAX_COMMITS = 12
STUB_LINES = 20  # a layer with less code than this is only a placeholder
BUILT_LINES = 300
MAX_TEXT_BYTES = 1_000_000


@dataclass(frozen=True)
class Layer:
    id: str
    name: str
    purpose: str
    owners: tuple[str, ...]  # fallback when docs/GUIDE.md has no row
    paths: tuple[str, ...]  # fallback, as above
    invariants: tuple[str, ...]
    modules: tuple[str, ...]  # names that mark a test file or an import as this layer's
    keywords: tuple[str, ...]  # words that mark a document as about this layer (case matters)
    extra_paths: tuple[str, ...] = ()  # owned, but not in the guide's table


_B = "backend/src/utinix"

# In the order a question travels through them (LayerId in cli/console-ui/src/api/types.ts).
LAYERS: tuple[Layer, ...] = (
    Layer(
        "converse-chat",
        "Converse chat",
        "The staff chat app: sends a question with the session cookie, renders the streamed "
        "answer and shows every citation beside the quote it supports.",
        ("Ajith",),
        ("web/chat",),
        ("I-3",),
        (),
        ("Converse", "web/chat"),
    ),
    Layer(
        "converse-admin",
        "Converse admin",
        "The admin console: collections, release gates, the scorecard and the audit trail, with "
        "every policy change raised as a four-eyes request.",
        ("Joel",),
        ("web/admin",),
        ("I-3", "I-8", "I-9"),
        (),
        ("Converse", "web/admin", "admin console"),
    ),
    Layer(
        "keystone",
        "Keystone",
        "Answers who the user is and which groups they are in, from the verified session only, "
        "so no later layer trusts anything the browser sends.",
        ("Rajesh",),
        (f"{_B}/keystone",),
        ("I-2", "I-3", "I-10"),
        ("keystone",),
        ("Keystone", "Keycloak"),
    ),
    Layer(
        "shield-proof",
        "Shield + Proof",
        "Shield masks Aadhaar, phone and consumer numbers at ingress and runs narrow safety "
        "rails; Proof measures the whole answer path and decides what ships.",
        ("Kartick",),
        (f"{_B}/shield", f"{_B}/proof_runtime", f"{_B}/policy", "evals"),
        ("I-6", "I-9"),
        ("shield", "proof", "policy"),
        ("Shield", "Proof"),
    ),
    Layer(
        "weave",
        "Weave",
        "Orchestrates one answer: decides the lane, gathers evidence, asks the model, verifies "
        "every quote, and streams the answer or a typed refusal.",
        ("Madhan",),
        (f"{_B}/weave", f"{_B}/api", f"{_B}/agents", f"{_B}/notify"),
        ("I-2", "I-4", "I-7", "I-8"),
        ("weave", "api", "agents", "notify", "contracts"),
        ("Weave",),
    ),
    Layer(
        "lens",
        "Lens",
        "Turns documents into citable clauses, and cuts 150 retrieval candidates down to the 20 "
        "passages (at most 4k tokens) the model sees.",
        ("Narashimha",),
        (f"{_B}/lens",),
        ("I-4",),
        ("lens",),
        ("Lens",),
    ),
    Layer(
        "vault",
        "Vault",
        "The only module that writes SQL: it owns the schema and the one retrieval function, "
        "where permissions and validity dates are enforced in the WHERE clause.",
        ("Indra",),
        (f"{_B}/vault", "backend/migrations"),
        ("I-5", "I-10"),
        ("vault", "migrations", "migration"),
        ("Vault",),
    ),
    Layer(
        "conduit",
        "Conduit",
        "The in-process gateway every model call passes through: checks the caller, applies "
        "quotas and budgets, routes to an alias and logs the request without its content.",
        ("Dasharatha",),
        (f"{_B}/conduit",),
        ("I-1",),
        ("conduit",),
        ("Conduit",),
    ),
    Layer(
        "cortex-forge",
        "Cortex + Forge",
        "Cortex is the model catalogue and the only client of the model servers; Forge runs "
        "them as local vLLM processes behind stable aliases (reason, draft, swift, embed, "
        "rerank).",
        ("Lourdu Raju",),
        (f"{_B}/cortex", "deploy/cortex"),
        ("I-1",),
        ("cortex", "forge"),
        ("Cortex", "Forge", "vLLM"),
    ),
    Layer(
        "relay",
        "Relay",
        "Gets documents in: connects to uploads and the SMB share, records who may see each "
        "document and hands the files to ingestion, read-only toward every source system.",
        ("Joel", "Ajith"),
        (f"{_B}/relay",),
        ("I-6", "I-7"),
        ("relay",),
        ("Relay",),
    ),
    Layer(
        "pulse",
        "Pulse",
        "Watches the system and keeps the evidence: metrics, logs and traces that never hold "
        "content, plus the hash-chained audit trail.",
        ("Lourdu Raju", "Indra"),
        (f"{_B}/pulse", f"{_B}/audit", "deploy/pulse"),
        ("I-1", "I-11"),
        ("pulse", "audit"),
        ("Pulse", "Grafana", "Prometheus"),
    ),
    Layer(
        "bedrock",
        "Bedrock",
        "Runs everything on the Spark: the make targets, CI, deploy configuration, settings and "
        "the synthetic source systems used for development.",
        ("Lourdu Raju",),
        ("deploy", ".github", "Makefile", f"{_B}/config"),
        ("I-11",),
        ("config", "synth"),
        ("Bedrock", "k3s"),
        ("backend/src/utinix_synth",),
    ),
)
BY_ID = {layer.id: layer for layer in LAYERS}


# ------------------------------------------------------------------ docs/GUIDE.md and CODEOWNERS
@dataclass(frozen=True)
class GuideRow:
    owners: tuple[str, ...]
    paths: tuple[str, ...]  # brace-expanded, no trailing slash
    reviewers_for: tuple[str, ...]  # as written, with "those" replaced by the code folders


def _expand(span: str) -> list[str]:
    """`a/{x,y}/` -> ["a/x", "a/y"]; one brace group is all the guide uses."""
    match = re.search(r"\{([^{}]*)\}", span)
    if match is None:
        return [span.rstrip("/")]
    head, tail = span[: match.start()], span[match.end() :]
    return [(head + part.strip() + tail).rstrip("/") for part in match.group(1).split(",")]


def parse_guide(text: str) -> dict[str, GuideRow]:
    """The "Where you work" table, keyed by the lower-cased layer name."""
    rows: dict[str, GuideRow] = {}
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 4 or cells[0] == "Layer" or not cells[0].strip("-: "):
            continue
        spans = re.findall(r"`([^`]+)`", cells[2])
        review = re.findall(r"`([^`]+)`", cells[3])
        if "those" in cells[3].lower():
            review = [*spans, *review]
        rows[cells[0].lower()] = GuideRow(
            owners=tuple(name.strip() for name in cells[1].split(",") if name.strip()),
            paths=tuple(path for span in spans for path in _expand(span)),
            reviewers_for=tuple(review),
        )
    return rows


def parse_codeowners(text: str) -> list[tuple[str, tuple[str, ...]]]:
    """(pattern, teams) in file order."""
    rules: list[tuple[str, tuple[str, ...]]] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].split()
        if len(line) >= 2:
            rules.append((line[0], tuple(line[1:])))
    return rules


def _read(path: Path) -> str:
    try:
        if path.stat().st_size > MAX_TEXT_BYTES:
            return ""
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


_GUIDE = Cached(60, lambda: parse_guide(_read(GUIDE)))
_OWNERS = Cached(60, lambda: parse_codeowners(_read(CODEOWNERS)))


def layer_paths(layer: Layer) -> list[str]:
    row = _GUIDE.get().get(layer.name.lower())
    paths = list(row.paths) if row and row.paths else list(layer.paths)
    return [*paths, *(p for p in layer.extra_paths if p not in paths)]


def layer_owners(layer: Layer) -> list[str]:
    row = _GUIDE.get().get(layer.name.lower())
    return list(row.owners) if row and row.owners else list(layer.owners)


def layer_team(layer: Layer) -> str:
    """The CODEOWNERS team; the ids here are the team slugs."""
    return f"{ORG}/{layer.id}"


def layer_contracts(layer: Layer) -> list[str]:
    """Contract files whose CODEOWNERS rule names this layer's team."""
    team = layer_team(layer)
    found: set[str] = set()
    for pattern, teams in _OWNERS.get():
        if not pattern.startswith("/contracts/") or team not in teams:
            continue
        target = ROOT / pattern.strip("/")
        if target.is_dir():
            found.update(str(p.relative_to(ROOT)) for p in sorted(target.rglob("*")) if p.is_file())
        elif target.is_file():
            found.add(pattern.strip("/"))
    return sorted(found)


# ------------------------------------------------------------------ files, lines, tests
_SKIP_DIRS = frozenset(
    {"node_modules", "dist", "__pycache__", ".venv", ".git", ".vite", ".ruff_cache", "build"}
)
_SKIP_NAMES = frozenset({"pnpm-lock.yaml", "uv.lock", "package-lock.json", ".gitkeep"})
_BINARY = frozenset(
    {".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".woff", ".woff2", ".ttf", ".gz", ".zip"}
)
_CODE = frozenset({".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".sh", ".sql", ".css"})
_WEB_TEST = re.compile(r"\.(test|spec)\.(ts|tsx|js|jsx)$")
_WEB_CASE = re.compile(r"^\s*(?:it|test)(?:\.\w+)*\(", re.MULTILINE)

# (mtime_ns, size) -> value, so a refresh only re-reads files that changed.
_LINE_CACHE: dict[str, tuple[int, int, int]] = {}
_TEST_CACHE: dict[str, tuple[int, int, int, tuple[str, ...]]] = {}


def repo_files() -> list[str]:
    """Tracked and new files, repo-relative. Falls back to a walk when git is not there."""
    listed = run(["git", "ls-files", "-co", "--exclude-standard", "-z"], timeout=10)
    names: list[str] = []
    if listed is not None:
        names = [name for name in listed.split("\0") if name]
    else:
        for folder, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
            names.extend(str((Path(folder) / f).relative_to(ROOT)) for f in files)
    return sorted(n for n in names if not _SKIP_DIRS.intersection(Path(n).parts))


def _stat_key(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


def count_lines(rel: str) -> int | None:
    """Lines in a text file; None for binaries, lock files, huge or missing files."""
    path = Path(rel)
    if path.suffix.lower() in _BINARY or path.name in _SKIP_NAMES:
        return None
    key = _stat_key(ROOT / rel)
    if key is None or key[1] > MAX_TEXT_BYTES:
        return None
    hit = _LINE_CACHE.get(rel)
    if hit is not None and hit[:2] == key:
        return hit[2]
    try:
        data = (ROOT / rel).read_bytes()
    except OSError:
        return None
    if b"\0" in data:
        return None
    lines = data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
    _LINE_CACHE[rel] = (*key, lines)
    return lines


def _module_layers() -> dict[str, str]:
    return {module: layer.id for layer in LAYERS for module in layer.modules}


def targets_of_test(rel: str, source: str) -> tuple[int, tuple[str, ...]]:
    """(test functions, layer ids) for one Python test file.

    The file name decides when it names a layer (`test_weave_fsm.py`, `unit/conduit/...`);
    otherwise every layer the file imports from counts.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return 0, ()
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith(
            "test"
        ):
            count += 1
    modules = _module_layers()
    path = Path(rel)
    tokens = [*path.parts[:-1], *path.stem.split("_")]
    for token in tokens:
        if token in modules:
            return count, (modules[token],)
    imported: list[str] = []
    for node in ast.walk(tree):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        for name in names:
            parts = name.split(".")
            module = "synth" if parts[0] == "utinix_synth" else ""
            if parts[0] == "utinix" and len(parts) > 1:
                module = parts[1]
            layer = modules.get(module)
            if layer and layer not in imported:
                imported.append(layer)
    return count, tuple(imported)


def _python_tests(rel: str) -> tuple[int, tuple[str, ...]]:
    key = _stat_key(ROOT / rel)
    if key is None:
        return 0, ()
    hit = _TEST_CACHE.get(rel)
    if hit is not None and hit[:2] == key:
        return hit[2], hit[3]
    count, layers = targets_of_test(rel, _read(ROOT / rel))
    _TEST_CACHE[rel] = (*key, count, layers)
    return count, layers


@dataclass
class Stats:
    files: list[tuple[str, int]] = field(default_factory=list[tuple[str, int]])
    code_lines: int = 0
    tests: int = 0
    has_ports: bool = False
    has_fakes: bool = False

    @property
    def lines(self) -> int:
        return sum(n for _, n in self.files)

    @property
    def build(self) -> str:
        if self.code_lines < STUB_LINES:
            return "stub"
        complete = self.has_ports == self.has_fakes  # a layer with ports has fakes for them
        return "built" if self.tests and self.code_lines >= BUILT_LINES and complete else "partial"


def _owner_of(rel: str, owned: list[tuple[str, str]]) -> str | None:
    """The layer whose folder holds this file; the longest folder wins (deploy/cortex > deploy)."""
    best, best_len = None, -1
    for path, layer_id in owned:
        if (rel == path or rel.startswith(path + "/")) and len(path) > best_len:
            best, best_len = layer_id, len(path)
    return best


def _compute_stats() -> dict[str, Stats]:
    stats = {layer.id: Stats() for layer in LAYERS}
    owned = [(path, layer.id) for layer in LAYERS for path in layer_paths(layer)]
    for rel in repo_files():
        name = Path(rel).name
        if rel.startswith("backend/tests/") and name.startswith("test_") and name.endswith(".py"):
            count, layers = _python_tests(rel)
            for layer_id in layers:
                stats[layer_id].tests += count
            continue
        layer_id = _owner_of(rel, owned)
        if layer_id is None:
            continue
        lines = count_lines(rel)
        if lines is None:
            continue
        mine = stats[layer_id]
        mine.files.append((rel, lines))
        if _WEB_TEST.search(name):
            mine.tests += len(_WEB_CASE.findall(_read(ROOT / rel)))
        elif Path(rel).suffix in _CODE and name != "__init__.py":
            mine.code_lines += lines
        mine.has_ports = mine.has_ports or name == "ports.py"
        mine.has_fakes = mine.has_fakes or name == "fakes.py"
    return stats


_STATS = Cached(60, _compute_stats)


# ------------------------------------------------------------------ git
_GIT_FORMAT = "--format=%h%x1f%aI%x1f%an%x1f%s"
_NO_COMMIT = {"sha": "", "date": "", "author": "", "subject": ""}


def parse_commits(out: str) -> list[dict[str, str]]:
    commits: list[dict[str, str]] = []
    for line in out.splitlines():
        parts = line.split("\x1f")
        if len(parts) == 4:
            sha, date, author, subject = parts
            commits.append({"sha": sha[:7], "date": date, "author": author, "subject": subject})
    return commits


def _compute_commits() -> dict[str, list[dict[str, str]]]:
    history: dict[str, list[dict[str, str]]] = {}
    for layer in LAYERS:
        argv = ["git", "log", "-n", str(MAX_COMMITS), "--abbrev=7", _GIT_FORMAT, "--"]
        history[layer.id] = parse_commits(run([*argv, *layer_paths(layer)]) or "")
    return history


def _compute_git() -> dict[str, Any]:
    head = parse_commits(run(["git", "log", "-n", "1", "--abbrev=7", _GIT_FORMAT]) or "")
    status = run(["git", "status", "--porcelain"], timeout=10) or ""
    ahead = (run(["git", "rev-list", "--count", "origin/main..HEAD"]) or "0").strip()
    return {
        "branch": (run(["git", "rev-parse", "--abbrev-ref", "HEAD"]) or "").strip(),
        "head": head[0] if head else dict(_NO_COMMIT),
        "dirty": len([line for line in status.splitlines() if line.strip()]),
        "ahead": int(ahead) if ahead.isdigit() else 0,
    }


_COMMITS = Cached(60, _compute_commits)
_GIT = Cached(15, _compute_git)


def git_info() -> dict[str, Any]:
    return _GIT.get()


# ------------------------------------------------------------------ ports.py
def _first_paragraph(doc: str | None) -> str:
    if not doc:
        return ""
    return " ".join(line.strip() for line in doc.strip().split("\n\n")[0].splitlines())


def _is_protocol(node: ast.ClassDef) -> bool:
    for base in node.bases:
        target = base.value if isinstance(base, ast.Subscript) else base
        if isinstance(target, ast.Name) and target.id == "Protocol":
            return True
        if isinstance(target, ast.Attribute) and target.attr == "Protocol":
            return True
    return False


def _members(node: ast.ClassDef) -> set[str]:
    """Public methods and annotated fields of a class."""
    names: set[str] = set()
    for item in node.body:
        if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef):
            names.add(item.name)
        elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
            names.add(item.target.id)
        elif isinstance(item, ast.Assign):
            names.update(t.id for t in item.targets if isinstance(t, ast.Name))
    return {name for name in names if not name.startswith("_")}


def _base_names(node: ast.ClassDef) -> set[str]:
    names: set[str] = set()
    for base in node.bases:
        target = base.value if isinstance(base, ast.Subscript) else base
        if isinstance(target, ast.Name):
            names.add(target.id)
        elif isinstance(target, ast.Attribute):
            names.add(target.attr)
    return names


def _param(arg: ast.arg, default: ast.expr | None, prefix: str = "") -> str:
    text = prefix + arg.arg
    if arg.annotation is not None:
        text += f": {ast.unparse(arg.annotation)}"
    if default is not None:
        text += (
            f" = {ast.unparse(default)}"
            if arg.annotation is not None
            else (f"={ast.unparse(default)}")
        )
    return text


def format_args(args: ast.arguments) -> str:
    """Parameters as a person writes them: `self, *, query: str, limit: int = 20`."""
    positional = [*args.posonlyargs, *args.args]
    padding: list[ast.expr | None] = [None] * (len(positional) - len(args.defaults))
    parts = [_param(a, d) for a, d in zip(positional, [*padding, *args.defaults], strict=True)]
    if args.posonlyargs:
        parts.insert(len(args.posonlyargs), "/")
    if args.vararg is not None:
        parts.append(_param(args.vararg, None, "*"))
    elif args.kwonlyargs:
        parts.append("*")
    parts.extend(_param(a, d) for a, d in zip(args.kwonlyargs, args.kw_defaults, strict=True))
    if args.kwarg is not None:
        parts.append(_param(args.kwarg, None, "**"))
    return ", ".join(parts)


def _signature(item: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    prefix = "async def" if isinstance(item, ast.AsyncFunctionDef) else "def"
    for decorator in item.decorator_list:
        if isinstance(decorator, ast.Name) and decorator.id == "property":
            prefix = "@property def"
    returns = f" -> {ast.unparse(item.returns)}" if item.returns is not None else ""
    return f"{prefix} {item.name}({format_args(item.args)}){returns}"


def _implements(port: ast.ClassDef, fake: ast.ClassDef) -> bool:
    stem = port.name.removesuffix("Port")
    if port.name in _base_names(fake) or fake.name in (f"Fake{port.name}", f"Fake{stem}"):
        return True
    if re.search(rf"\b{re.escape(port.name)}\b", ast.get_docstring(fake) or ""):
        return True
    wanted = _members(port)
    return bool(wanted) and wanted <= _members(fake)


def parse_ports(source: str, fakes_source: str = "") -> list[dict[str, Any]]:
    """Every Protocol in a ports.py, with its public methods, without importing anything.

    `has_fake` is true when a class in fakes.py subclasses the Protocol, is named after it
    (`FakeRetrieval` for `RetrievalPort`), names it in its docstring, or has all its members.
    """
    try:
        tree = ast.parse(source)
        fakes_tree = ast.parse(fakes_source)
    except SyntaxError:
        return []
    fakes = [node for node in fakes_tree.body if isinstance(node, ast.ClassDef)]
    ports: list[dict[str, Any]] = []
    for node in tree.body:
        if not isinstance(node, ast.ClassDef) or not _is_protocol(node):
            continue
        methods = [
            {
                "name": item.name,
                "signature": _signature(item),
                "doc": _first_paragraph(ast.get_docstring(item)),
            }
            for item in node.body
            if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef)
            and not item.name.startswith("_")
        ]
        ports.append(
            {
                "name": node.name,
                "doc": _first_paragraph(ast.get_docstring(node)),
                "methods": methods,
                "has_fake": any(_implements(node, fake) for fake in fakes),
            }
        )
    return ports


def layer_ports(layer: Layer) -> list[dict[str, Any]]:
    ports: list[dict[str, Any]] = []
    for path in layer_paths(layer):
        source = _read(ROOT / path / "ports.py")
        if source:
            ports.extend(parse_ports(source, _read(ROOT / path / "fakes.py")))
    return ports


# ------------------------------------------------------------------ environment variable names
_ENV_READS = (
    re.compile(r"environ(?:\.get|\.setdefault|\.pop)?\s*[\[(]\s*f?[\"']([A-Z][A-Z0-9_]*)"),
    re.compile(r"getenv\(\s*[\"']([A-Z][A-Z0-9_]*)"),
    re.compile(r"\benv\.get\(\s*[\"']([A-Z][A-Z0-9_]*)"),
)
# Our own variables are named wherever they are set or passed on. In Python only inside a
# string: a bare UTINIX_PORT there is a constant, not an environment variable.
_ENV_QUOTED = re.compile(r"[\"']((?:UTINIX|VITE)_[A-Z0-9_]+)")
_ENV_WORD = re.compile(r"\b((?:UTINIX|VITE)_[A-Z0-9_]+)")


def env_names(text: str, *, python: bool = True) -> set[str]:
    """Names of environment variables a piece of code reads. Names only: never a value."""
    names: set[str] = set()
    for pattern in (*_ENV_READS, _ENV_QUOTED if python else _ENV_WORD):
        names.update(pattern.findall(text))
    # `UTINIX_CORTEX_URL_` + a server name: show the family, not half a name.
    return {name + "*" if name.endswith("_") else name for name in names}


def _layer_env(layer_id: str) -> list[str]:
    names: set[str] = set()
    for rel, _ in _STATS.get()[layer_id].files:
        suffix = Path(rel).suffix
        if suffix != ".md":
            names.update(env_names(_read(ROOT / rel), python=suffix == ".py"))
    return sorted(names)


_ENV: dict[str, Cached[list[str]]] = {
    layer.id: Cached(60, lambda layer_id=layer.id: _layer_env(layer_id)) for layer in LAYERS
}


# ------------------------------------------------------------------ run state
def run_state(build: str, services: list[dict[str, Any]]) -> tuple[str, int, int]:
    """(RunState, required services answering, required services) for one layer."""
    required = [svc for svc in services if svc["required"]]
    counted = required or services
    if not counted:
        return ("not_built" if build == "stub" else "library"), 0, 0
    answering = sum(1 for svc in counted if svc["state"] == "up")
    state = "up" if answering == len(counted) else "down" if answering == 0 else "degraded"
    return state, (answering if required else 0), len(required)


# ------------------------------------------------------------------ summaries and detail
def summary(layer: Layer, services: list[dict[str, Any]]) -> dict[str, Any]:
    stats = _STATS.get()[layer.id]
    mine = [svc for svc in services if svc["layer"] == layer.id]
    state, answering, required = run_state(stats.build, mine)
    commits = _COMMITS.get().get(layer.id, [])
    return {
        "id": layer.id,
        "name": layer.name,
        "owners": layer_owners(layer),
        "team": layer_team(layer),
        "purpose": layer.purpose,
        "build": stats.build,
        "run": state,
        "services": [svc["id"] for svc in mine],
        "up": answering,
        "required": required,
        "code": {
            "paths": layer_paths(layer),
            "files": len(stats.files),
            "lines": stats.lines,
            "tests": stats.tests,
            "has_ports": stats.has_ports,
            "has_fakes": stats.has_fakes,
        },
        "invariants": list(layer.invariants),
        "last_commit": commits[0] if commits else None,
    }


def summaries(services: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [summary(layer, services) for layer in LAYERS]


def detail(layer_id: str, services: list[dict[str, Any]]) -> dict[str, Any] | None:
    import console_docs  # noqa: PLC0415 - console_docs imports this module for the layer table

    layer = BY_ID.get(layer_id)
    if layer is None:
        return None
    stats = _STATS.get()[layer.id]
    row = _GUIDE.get().get(layer.name.lower())
    docs = console_docs.layer_docs(layer, [rel for rel, _ in stats.files])
    readme = next((doc["path"] for doc in docs if doc["kind"] == "readme"), None)
    wanted = set(layer.invariants)
    largest = sorted(stats.files, key=lambda item: (-item[1], item[0]))[:MAX_FILES]
    return {
        **summary(layer, services),
        "readme": _read(ROOT / readme) if readme else "",
        "ports": layer_ports(layer),
        "docs": docs,
        "invariant_texts": [inv for inv in console_docs.invariants() if inv["id"] in wanted],
        "files": [{"path": rel, "lines": lines} for rel, lines in largest],
        "commits": _COMMITS.get().get(layer.id, [])[:MAX_COMMITS],
        "contracts": layer_contracts(layer),
        "reviewers_for": list(row.reviewers_for) if row else layer_paths(layer),
        "env": _ENV[layer.id].get(),
    }


def warm() -> None:
    """Fill the slow caches once, at start, so the first overview does not wait for them."""
    _STATS.get()
    _COMMITS.get()
    _GIT.get()
