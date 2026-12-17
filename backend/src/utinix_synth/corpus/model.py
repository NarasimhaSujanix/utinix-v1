"""One document version of the synthetic corpus, and the loader for the hand-written ones.

Hand-written documents are markdown files in ``corpus/docs/`` with YAML front-matter:

    ---
    title: PPE Policy for Field Work (synthetic)
    collection: Safety
    audience: [field-staff, safety]
    effective_from: 2025-04-01
    language: en
    document: reg-c11          # optional lineage key; default: the file name
    version: 2                 # optional; default 1
    supersedes: reg-c11@1      # optional; required when version > 1
    in_force: Applies from ... # optional note repeated at the top of every chunk
    ---

Generated documents (anything that states a number from ``world/tariff.py`` or
``world/facts.py``) are built by the modules in ``corpus/templates/`` as the same ``Document``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal, cast

import yaml

from utinix_synth.world.staff import DEPARTMENTS

DOCS_DIR = Path(__file__).parent / "docs"
LANGUAGES = frozenset({"en", "hi", "or", "bn"})
COLLECTIONS: dict[str, tuple[str, str]] = {  # name -> (privacy class, description)
    "Commercial and Tariff": ("PUB", "Tariff orders and the supply code."),
    "Regulatory": ("ORG", "Regulatory circulars and compliance instructions."),
    "HR": ("RST", "Leave rules, HR circulars and HR-internal procedures."),
    "Safety": ("ORG", "Safety procedures, PPE and field safety guidance."),
    "Operations": ("ORG", "Office procedures, formats, checklists and field operations."),
    "IT": ("ORG", "IT service desk and information security."),
    "Procurement": ("RST", "Tenders, bid evaluations, purchase orders and contracts."),
    "Vigilance": ("RST", "Energy theft inspection procedures."),
}
ALL_STAFF = "all-staff"
KNOWN_GROUPS: frozenset[str] = frozenset(
    {g for d in DEPARTMENTS for g in d.groups} | {"approvers", ALL_STAFF}
)
TITLE_SUFFIX = "(synthetic)"

Origin = Literal["file", "template"]


@dataclass(frozen=True, slots=True)
class Document:
    """One version of one document. Versions of a document share ``key``."""

    key: str
    title: str
    collection: str
    audience: tuple[str, ...]
    effective_from: date
    language: str
    body: str  # markdown: ## sections, ### clauses, paragraphs, tables
    version: int = 1
    supersedes: str | None = None  # "<key>@<version>"
    in_force: str | None = None  # short validity note repeated at the top of each chunk
    origin: Origin = "template"
    source: str = ""  # file name or template name

    def __post_init__(self) -> None:
        problems = validate(self)
        if problems:
            raise ValueError(f"{self.key}@{self.version}: " + "; ".join(problems))

    @property
    def ref(self) -> str:
        return f"{self.key}@{self.version}"


def validate(doc: Document) -> list[str]:
    problems: list[str] = []
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,79}", doc.key):
        problems.append("key must be a lowercase slug")
    if not doc.title.endswith(TITLE_SUFFIX):
        problems.append(f"title must end with {TITLE_SUFFIX!r}")
    if not 0 < len(doc.title) <= 300:
        problems.append("title must be 1-300 characters")
    if doc.collection not in COLLECTIONS:
        problems.append(f"unknown collection {doc.collection!r}")
    unknown = set(doc.audience) - KNOWN_GROUPS
    if not doc.audience or unknown:
        problems.append(f"audience must be known groups, got {sorted(unknown) or 'none'}")
    if doc.language not in LANGUAGES:
        problems.append(f"unknown language {doc.language!r}")
    if doc.version < 1:
        problems.append("version must be at least 1")
    if (doc.version > 1) != (doc.supersedes is not None):
        problems.append("supersedes is required exactly when version > 1")
    if doc.supersedes is not None and doc.supersedes != f"{doc.key}@{doc.version - 1}":
        problems.append("supersedes must name the previous version of the same document")
    if not doc.body.strip():
        problems.append("body is empty")
    return problems


_FRONT = re.compile(r"\A---\n(.*?)\n---\n(.*)\Z", re.DOTALL)


def parse_markdown(text: str, source: str) -> Document:
    """A ``Document`` from a markdown file with YAML front-matter; raises ``ValueError``."""
    match = _FRONT.match(text)
    if match is None:
        raise ValueError(f"{source}: no YAML front-matter")
    meta: object = yaml.safe_load(match.group(1))
    if not isinstance(meta, dict):
        raise ValueError(f"{source}: front-matter is not a mapping")
    fields = {str(k): v for k, v in cast("dict[object, object]", meta).items()}
    allowed = {"title", "collection", "audience", "effective_from", "language", "document",
               "version", "supersedes", "in_force"}  # fmt: skip
    extra = set(fields) - allowed
    if extra:
        raise ValueError(f"{source}: unknown front-matter keys {sorted(extra)}")
    raw_audience = fields.get("audience")
    audience = cast("list[object]", raw_audience) if isinstance(raw_audience, list) else []
    if not audience or not all(isinstance(a, str) for a in audience):
        raise ValueError(f"{source}: audience must be a list of group names")
    effective = fields.get("effective_from")
    if not isinstance(effective, date):
        raise ValueError(f"{source}: effective_from must be a date (YYYY-MM-DD)")
    version = fields.get("version", 1)
    if not isinstance(version, int):
        raise ValueError(f"{source}: version must be an integer")
    return Document(
        key=_text(fields, "document", source, default=Path(source).stem),
        title=_text(fields, "title", source),
        collection=_text(fields, "collection", source),
        audience=tuple(str(a) for a in audience),
        effective_from=effective,
        language=_text(fields, "language", source),
        body=match.group(2).strip() + "\n",
        version=version,
        supersedes=_optional(fields, "supersedes", source),
        in_force=_optional(fields, "in_force", source),
        origin="file",
        source=source,
    )


def _text(fields: dict[str, object], name: str, source: str, default: str | None = None) -> str:
    value = fields.get(name, default)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{source}: {name} must be a non-empty string")
    return value.strip()


def _optional(fields: dict[str, object], name: str, source: str) -> str | None:
    return _text(fields, name, source) if name in fields else None


def load_markdown_documents(directory: Path = DOCS_DIR) -> list[Document]:
    return [
        parse_markdown(path.read_text(encoding="utf-8"), path.name)
        for path in sorted(directory.glob("*.md"))
    ]
