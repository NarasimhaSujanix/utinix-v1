"""Specs for the console: invariants, ADRs, documents, contracts, plans and module walls.

Also the one door to document text, `doc_path`: a strict allow-list (markdown and YAML under
docs/ and contracts/, plus any AGENTS.md or README.md), checked on the resolved real path so a
symlink or `..` cannot reach anything else on the machine.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from typing import Any, cast

import console_layers
import yaml
from console_base import ROOT, Cached

AGENTS = ROOT / "AGENTS.md"
PYPROJECT = ROOT / "backend" / "pyproject.toml"
DOC_SUFFIXES = {".md": "markdown", ".yaml": "yaml", ".yml": "yaml"}
DOC_ROOTS = ("docs", "contracts")
DOC_NAMES = ("AGENTS.md", "README.md")
MAX_DOC_BYTES = 2_000_000
_HIDDEN = frozenset({"node_modules", "dist", "__pycache__", "build"})
_HTTP_METHODS = frozenset({"get", "put", "post", "delete", "patch", "head", "options", "trace"})
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# What each plan is for, from AGENTS.md ("The plan is the spec").
_PLAN_NOTES = {
    "01": "architecture rationale",
    "02": "tool trade-offs per layer",
    "03": "product scope, phases and feature IDs (the spec)",
}


# ------------------------------------------------------------------ the allow-list
def doc_path(raw: str, root: Path = ROOT) -> Path | None:
    """The real file for a requested document path, or None when it is not allowed."""
    if not raw or "\0" in raw or "\\" in raw or raw.startswith(("/", "~")) or len(raw) > 400:
        return None
    base = root.resolve()
    try:
        real = (base / raw).resolve(strict=True)
        rel = real.relative_to(base)
    except (OSError, ValueError):
        return None
    parts = rel.parts
    if not real.is_file() or real.suffix not in DOC_SUFFIXES:
        return None
    if any(part.startswith(".") or part in _HIDDEN for part in parts):
        return None
    if parts[0] in DOC_ROOTS and len(parts) > 1:
        return real
    return real if real.name in DOC_NAMES else None


def title_of(text: str, fallback: str) -> str:
    """The first markdown heading, or the fallback."""
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return fallback


def read_doc(raw: str) -> dict[str, Any] | None:
    real = doc_path(raw)
    if real is None:
        return None
    try:
        if real.stat().st_size > MAX_DOC_BYTES:
            return None
        text = real.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    rel = str(real.relative_to(ROOT.resolve()))
    fmt = DOC_SUFFIXES[real.suffix]
    title = title_of(text, real.name) if fmt == "markdown" else real.name
    return {"path": rel, "title": title, "text": text, "format": fmt}


# ------------------------------------------------------------------ invariants, ADRs, documents
def parse_invariants(text: str) -> list[dict[str, str]]:
    """Rows `| I-5 | text |` of the invariants table in AGENTS.md."""
    rows: list[dict[str, str]] = []
    for line in text.splitlines():
        match = re.match(r"^\|\s*(I-\d+)\s*\|\s*(.+?)\s*\|\s*$", line)
        if match:
            rows.append({"id": match.group(1), "text": match.group(2)})
    return rows


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


_INVARIANTS = Cached(60, lambda: parse_invariants(_text(AGENTS)))


def invariants() -> list[dict[str, str]]:
    return _INVARIANTS.get()


def adr_status(text: str) -> str:
    match = re.search(r"^[-*]\s*Status:\s*(.+)$", text, re.MULTILINE)
    return match.group(1).strip() if match else ""


def _ref(rel: str, kind: str, text: str | None = None) -> dict[str, str]:
    body = _text(ROOT / rel) if text is None else text
    return {"path": rel, "title": title_of(body, Path(rel).name), "kind": kind}


def _markdown(folder: str) -> list[str]:
    base = ROOT / folder
    return sorted(str(p.relative_to(ROOT)) for p in base.glob("*.md")) if base.is_dir() else []


def _compute_index() -> dict[str, list[tuple[dict[str, str], str]]]:
    """Each document kind as (DocRef, text): the text is only used to match layers."""
    adrs: list[tuple[dict[str, str], str]] = []
    for rel in _markdown("docs/adr"):
        name = Path(rel).name
        if name == "README.md" or name.startswith("0000"):
            continue
        text = _text(ROOT / rel)
        adrs.append(({**_ref(rel, "adr", text), "status": adr_status(text)}, text))
    index = {"adr": adrs}
    for kind, folders in (
        ("runbook", ("docs/runbooks",)),
        ("playbook", ("docs/playbook",)),
        ("plan", ("docs/superpowers/plans", "docs/superpowers/specs")),
    ):
        index[kind] = [
            (_ref(rel, kind, text), text)
            for folder in folders
            for rel in _markdown(folder)
            for text in [_text(ROOT / rel)]
        ]
    return index


_INDEX = Cached(60, _compute_index)


def _mentions(text: str, keywords: tuple[str, ...]) -> bool:
    return any(re.search(rf"(?<![\w/]){re.escape(word)}(?![\w])", text) for word in keywords)


def layer_docs(layer: console_layers.Layer, files: list[str]) -> list[dict[str, str]]:
    """Documents about one layer: its READMEs first, then guides, ADRs, runbooks, playbooks."""
    paths = console_layers.layer_paths(layer)

    def rank(rel: str) -> tuple[int, str]:
        """The README at the top of the layer's first folder comes first: it is the layer's."""
        folder = str(Path(rel).parent)
        return (paths.index(folder) if folder in paths else len(paths) + rel.count("/")), rel

    readmes = sorted((rel for rel in files if Path(rel).name == "README.md"), key=rank)
    docs = [_ref(rel, "readme") for rel in readmes[:8]]
    guide = "web/AGENTS.md" if layer.id.startswith("converse") else "backend/AGENTS.md"
    if (ROOT / guide).is_file():
        docs.append(_ref(guide, "guide"))
    index = _INDEX.get()
    slugs = [owner.lower().replace(" ", "-") for owner in console_layers.layer_owners(layer)]
    words = [word.lower() for word in layer.keywords]
    for kind in ("adr", "runbook", "playbook", "plan"):
        for ref, text in index[kind]:
            name = Path(ref["path"]).name.lower()
            named = any(word in name for word in words)
            if kind == "playbook":
                wanted = named or any(slug in name for slug in slugs)
            elif kind == "plan":
                wanted = named
            else:
                wanted = named or _mentions(text, layer.keywords)
            if wanted or (kind == "runbook" and layer.id == "bedrock"):
                docs.append(ref)
    for rel in console_layers.layer_contracts(layer):
        if doc_path(rel) is not None and Path(rel).name != "README.md":
            docs.append({"path": rel, "title": Path(rel).name, "kind": "contract"})
    return docs


# ------------------------------------------------------------------ contracts, plans, walls
def count_operations(rel: str) -> int:
    """HTTP operations in an OpenAPI file, or the variants in a JSON schema's oneOf (else 1)."""
    path = ROOT / rel
    try:
        if path.suffix == ".json":
            schema = json.loads(_text(path))
            variants = cast(dict[str, Any], schema).get("oneOf") if isinstance(schema, dict) else 0
            return len(cast(list[Any], variants)) if isinstance(variants, list) else 1
        spec = yaml.safe_load(_text(path))
    except (ValueError, yaml.YAMLError):
        return 0
    if not isinstance(spec, dict):
        return 0
    paths = cast(dict[str, Any], spec).get("paths")
    if not isinstance(paths, dict):
        return 0
    return sum(
        1
        for item in cast(dict[str, Any], paths).values()
        if isinstance(item, dict)
        for method in cast(dict[str, Any], item)
        if method.lower() in _HTTP_METHODS
    )


def _contracts() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for kind, pattern in (
        ("openapi", "*.y*ml"),
        ("sse", "*.json"),
        ("blocks", "*.json"),
        ("policy", "*.json"),
    ):
        folder = ROOT / "contracts" / kind
        for path in sorted(folder.glob(pattern)) if folder.is_dir() else []:
            rel = str(path.relative_to(ROOT))
            found.append({"path": rel, "kind": kind, "operations": count_operations(rel)})
    return found


def _plans() -> list[dict[str, str]]:
    folder = ROOT / "docs" / "plans"
    plans: list[dict[str, str]] = []
    for path in sorted(folder.glob("*.pdf")) if folder.is_dir() else []:
        number, _, rest = path.stem.partition("-")
        title = f"{number} {rest.replace('-', ' ').capitalize()}"
        note = _PLAN_NOTES.get(number)
        plans.append(
            {"path": str(path.relative_to(ROOT)), "title": f"{title}: {note}" if note else title}
        )
    return plans


def wall_names() -> list[str]:
    """The import-linter contracts in backend/pyproject.toml, by their printed name."""
    try:
        config = tomllib.loads(_text(PYPROJECT))
    except tomllib.TOMLDecodeError:
        return []
    contracts = config.get("tool", {}).get("importlinter", {}).get("contracts", [])
    if not isinstance(contracts, list):
        return []
    return [
        str(contract["name"])
        for contract in cast(list[dict[str, Any]], contracts)
        if "name" in contract
    ]


# name -> kept, from the last `utinix check` (or any command that printed lint-imports output).
_WALLS: dict[str, bool] = {}


def parse_walls(output: str, names: list[str]) -> dict[str, bool]:
    """`<contract name> KEPT|BROKEN` lines of lint-imports output."""
    result: dict[str, bool] = {}
    for raw in _ANSI.sub("", output).splitlines():
        line = raw.strip()
        for name in names:
            if line.startswith(name) and line.endswith(("KEPT", "BROKEN")):
                result[name] = line.endswith("KEPT")
    return result


def record_walls(output: str) -> None:
    _WALLS.update(parse_walls(output, wall_names()))


def _compute_specs() -> dict[str, Any]:
    index = _INDEX.get()
    docs: list[dict[str, str]] = []
    for rel in ("docs/GUIDE.md", "AGENTS.md", "backend/AGENTS.md", "web/AGENTS.md"):
        if (ROOT / rel).is_file():
            docs.append(_ref(rel, "guide"))
    docs.extend(ref for kind in ("runbook", "playbook", "plan") for ref, _ in index[kind])
    readmes = [
        rel
        for rel in console_layers.repo_files()
        if Path(rel).name == "README.md" and doc_path(rel) is not None
    ]
    docs.extend(_ref(rel, "readme") for rel in readmes if not rel.startswith("docs/adr/"))
    return {
        "invariants": invariants(),
        "adrs": [ref for ref, _ in index["adr"]],
        "docs": docs,
        "contracts": _contracts(),
        "plans": _plans(),
    }


_SPECS = Cached(60, _compute_specs)


def specs() -> dict[str, Any]:
    walls = [{"name": name, "kept": _WALLS.get(name)} for name in wall_names()]
    return {**_SPECS.get(), "walls": walls}
