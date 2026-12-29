"""The /admin/v1/collections routes: knowledge collections in the admin console (AD-KN-01/02/03).

`contracts/openapi/admin.yaml` is the source of truth. These Pydantic models are hand-written
only because the generator does not exist yet; a contract test asserts they match the YAML.

- `GET /admin/v1/collections`: every active collection with its document count and state.
- `POST /admin/v1/collections`: a new collection. The creator is the session's user (I-2); the
  knowledge owner is the creator or a user the body names, whom Vault checks in the directory.
  Its audience groups become every chunk's audience at ingestion, so at least one is needed.
  The body is the web wizard's `CollectionCreate`: the department, what to include, the
  personal-data rule, the reading profile and the effective-date rule are stored (AD-KN-02);
  the fields this phase has no use for (sources, uploads, access, schedules...) are ignored.
- `GET /admin/v1/collections/wizard`: what the new-collection wizard offers, from the directory
  and from what Lens really does. Connectors are listed but not available (`available`).
- `GET /admin/v1/collections/{collectionId}`: one collection with its documents and the
  ingestion jobs not yet published.

Uploading into a collection is the existing pair `POST /admin/v1/uploads` then
`POST /admin/v1/ingestions`; `admit_file` is what the second enforces of the collection's
settings. Writers are knowledge owners and platform admins; auditors may read. Vault checks the
same roles again in SQL (I-5): a caller who may not read sees nothing. Collection names,
descriptions, file names and patterns are user text: nothing here logs them (I-1).

Owner: Vault (Indra), with Converse admin (Joel) for the screens.
"""

from __future__ import annotations

import fnmatch
import logging
import re
import uuid
from collections.abc import Sequence
from datetime import date, datetime
from typing import Final, Literal, cast
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from utinix.api.auth import authenticate, forbidden
from utinix.api.problems import problem_response
from utinix.keystone import Principal
from utinix.lens.api import KNOWLEDGE
from utinix.vault.ports import (
    COLLECTION_DESCRIPTION_MAX,
    COLLECTION_GROUPS_MAX,
    COLLECTION_MAX_FILE_BYTES,
    COLLECTION_NAME_MAX,
    COLLECTION_PATTERN_CHARS,
    COLLECTION_PATTERNS_MAX,
    COLLECTION_READERS,
    COLLECTION_WRITERS,
    Caller,
    CollectionAdmin,
    CollectionDetailRow,
    CollectionDocumentRow,
    CollectionDocumentState,
    CollectionIntake,
    CollectionNameTakenError,
    CollectionSettings,
    CollectionSummary,
    EffectiveFromRule,
    InvalidOwnerError,
    NewCollection,
    PersonalDataRule,
    PrivacyClass,
    ReadingProfile,
    UnknownDepartmentError,
    UnknownGroupsError,
    check_new_collection,
)

_log = logging.getLogger("utinix.api.collections_admin")

COLLECTIONS_PATH: Final = "/admin/v1/collections"
WIZARD_PATH: Final = "/admin/v1/collections/wizard"
DETAIL_PATH: Final = "/admin/v1/collections/{collectionId}"

Sensitivity = Literal["Public", "Internal", "Restricted"]
Tone = Literal["ok", "warn", "err", "pri", "sec", "mut"]
SourceKind = Literal["upload", "sharepoint", "gdrive", "share", "eoffice", "web"]
Duplicates = Literal["Keep one copy", "Keep all"]
PiiLabel = Literal["Mask and publish", "Hold for the owner's review"]
ProfileLabel = Literal["Knowledge"]
EffectiveFromLabel = Literal[
    "The document's own date, else when it is read", "Upload date", "I set it per file"
]

# The one mapping between Vault's privacy classes and what the console calls them. Only the
# first three can be chosen for a collection; the others are shown if a collection has one.
SENSITIVITY: Final[dict[PrivacyClass, str]] = {
    "PUB": "Public",
    "ORG": "Internal",
    "RST": "Restricted",
    "PER": "Personal",
    "CPI": "Consumer data",
}
_PRIVACY_FOR: Final[dict[Sensitivity, PrivacyClass]] = {
    "Public": "PUB",
    "Internal": "ORG",
    "Restricted": "RST",
}
_STATUS: Final[dict[CollectionDocumentState, str]] = {
    "live": "Live",
    "scheduled": "Scheduled",
    "retired": "Retired",
    "processing": "Processing",
    "held": "Held",
    "quarantined": "Quarantined",
    "failed": "Failed",
}
_NEEDS_ATTENTION: Final = frozenset({"held", "quarantined", "failed"})
# What the Knowledge lane's intake gate admits, by media type, as the wizard names it, with the
# file extensions of each (the browser's file picker uses the same list).
_FILE_TYPES: Final[tuple[tuple[str, str, tuple[str, ...]], ...]] = (
    ("application/pdf", "PDF", ("pdf",)),
    (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "Word",
        ("docx",),
    ),
    ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "Excel", ("xlsx",)),
    (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "PowerPoint",
        ("pptx",),
    ),
    ("text/plain", "Text", ("txt",)),
    ("text/markdown", "Markdown", ("md",)),
    ("text/csv", "CSV", ("csv",)),
    ("text/tab-separated-values", "TSV", ("tsv",)),
    ("text/html", "HTML", ("html", "htm")),
    ("application/json", "JSON", ("json",)),
    ("application/xml", "XML", ("xml",)),
    ("image/png", "PNG image", ("png",)),
    ("image/jpeg", "JPEG image", ("jpg", "jpeg")),
)
_UPLOADS: Final = "Uploads"
_MANUAL: Final = "Manual"
_NONE: Final = "—"
_MIB: Final = 1024 * 1024
_MAX_FILE_MB: Final = COLLECTION_MAX_FILE_BYTES // _MIB
_IST: Final = ZoneInfo("Asia/Kolkata")

# Each stored rule and the words the wizard and the collection page use for it. The words are
# the API's values, as `Sensitivity` is; the codes are what Vault stores.
_PII: Final[dict[PersonalDataRule, PiiLabel]] = {
    "mask": "Mask and publish",
    "hold": "Hold for the owner's review",
}
_PROFILES: Final[dict[ReadingProfile, ProfileLabel]] = {"knowledge": "Knowledge"}
_EFFECTIVE_FROM: Final[dict[EffectiveFromRule, EffectiveFromLabel]] = {
    "document": "The document's own date, else when it is read",
    "upload": "Upload date",
    "per_file": "I set it per file",
}
_VERSIONS: Final = (
    "A file with the same name is a newer version of the same document. The version with the "
    "later effective date is in force; the older one stops being in force and is kept. A "
    "version whose date is not after the current one's is refused."
)
_NO_REFRESH: Final = "Uploads don't need a refresh"

# The capability flag for connectors (AD-KN-02): a kind is offered only once its connector is
# built and listed here. None is, in this phase, so the wizard shows the five disabled. Owner:
# Converse admin (Joel) with Conduit; remove when connectors carry their own server flags.
CONNECTORS_AVAILABLE: Final[frozenset[SourceKind]] = frozenset()
_NOT_CONNECTED: Final = "Not connected"
_SOURCE_TYPES: Final[tuple[tuple[SourceKind, str, str], ...]] = (
    ("upload", "Upload files", "Choose files from this computer. Stored in your Utinix store."),
    ("sharepoint", "SharePoint / OneDrive", "A site, library or folders. Permissions kept."),
    ("gdrive", "Google Drive", "A shared drive or folders. Sharing kept."),
    ("share", "Windows file share", "A path on a file server, read with a service account."),
    ("eoffice", "NIC e-Office", "File categories from e-Office, as each user."),
    ("web", "Web pages", "Approved sites, re-checked on a schedule."),
)
_EXTENSION: Final = re.compile(r"\.([A-Za-z0-9]{1,10})$")


# ---- response models (admin.yaml components) ------------------------------------------------


class Stat(BaseModel):
    label: str
    value: str
    tone: Tone


class CollectionSourceRef(BaseModel):
    kind: Literal["upload"]
    name: str


class CollectionRow(BaseModel):
    id: str
    name: str
    department: str
    ownerId: str
    owner: str
    docs: int
    sensitivity: str
    source: CollectionSourceRef
    moreSources: int
    refresh: str
    lastSync: str
    reading: bool


class CollectionsView(BaseModel):
    items: list[CollectionRow]
    total: int
    stats: list[Stat]


class CollectionCreate(BaseModel):
    """What the wizard sends. Only these fields are read; any other is ignored, not refused,
    because the web sends the whole wizard state. None of them says who is asking (I-2):
    `ownerId` names the knowledge owner, and Vault checks that user's roles."""

    model_config = ConfigDict(extra="ignore")

    name: str
    description: str | None = None
    groups: list[str]
    sensitivity: Sensitivity
    department: str | None = None
    ownerId: str | None = None
    fileTypes: list[str] | None = Field(default=None, max_length=32)
    exclude: str | None = None
    maxFileMb: int | None = Field(default=None, ge=1, le=_MAX_FILE_MB)
    duplicates: Duplicates | None = None
    pii: PiiLabel | None = None
    profile: ProfileLabel | None = None
    effectiveFrom: EffectiveFromLabel | None = None


class SourceType(BaseModel):
    kind: SourceKind
    label: str
    description: str
    connector: str
    available: bool


class WizardDepartment(BaseModel):
    id: str
    name: str


class FileTypeOption(BaseModel):
    label: str
    extensions: list[str]


class WizardGroup(BaseModel):
    name: str
    members: int


class WizardOwner(BaseModel):
    id: str
    name: str
    department: str


class CollectionWizard(BaseModel):
    sourceTypes: list[SourceType]
    departments: list[str]
    departmentOptions: list[WizardDepartment]
    owners: list[WizardOwner]
    groups: list[WizardGroup]
    fileTypes: list[str]
    fileTypeOptions: list[FileTypeOption]
    maxFileMb: int
    sensitivities: list[str]
    piiRules: list[str]
    profiles: list[str]
    effectiveFrom: list[str]
    schedules: list[str]
    sharepointSites: list[str]
    sharepointLibraries: list[str]
    driveFolders: list[str]
    eofficeCategories: list[str]
    sampleFiles: list[str]


class CollectionSource(BaseModel):
    index: int
    kind: Literal["upload"]
    label: str
    path: str
    schedule: str
    last: str
    status: str
    files: int
    permissions: str
    signsInAs: str
    credentials: str
    changeDetection: str


class CollectionDoc(BaseModel):
    index: int
    name: str
    type: str
    path: str
    version: str
    status: str
    effective: str
    pages: int
    quality: int
    tables: int
    note: str
    addedBy: str


class QualityBar(BaseModel):
    label: str
    value: str
    pct: float


class LowPage(BaseModel):
    index: int
    document: str
    pages: str
    problem: str
    fix: str


class KindQuality(BaseModel):
    kind: str
    documents: int
    clean: int
    tables: int


class CollectionQuality(BaseModel):
    stats: list[Stat]
    bars: list[QualityBar]
    low: list[LowPage]
    kinds: list[KindQuality]
    scripts: list[str]


class CollectionSync(BaseModel):
    when: str
    source: str
    added: int
    changed: int
    removed: int
    failed: int
    took: str


class UsedBy(BaseModel):
    id: str
    name: str


class CollectionIncludes(BaseModel):
    fileTypes: list[str]
    exclude: str
    maxFileMb: int
    duplicates: Duplicates


class CollectionDetail(BaseModel):
    id: str
    name: str
    department: str
    departmentId: str
    ownerId: str
    owner: str
    description: str
    sensitivity: str
    access: str
    groups: list[str]
    includes: CollectionIncludes
    pii: str
    ownerUploads: bool
    profile: str
    effectiveFrom: str
    versions: str
    refresh: str
    stats: list[Stat]
    firstRead: None
    sources: list[CollectionSource]
    documents: list[CollectionDoc]
    syncs: list[CollectionSync]
    usedBy: list[UsedBy]
    quality: CollectionQuality


# ---- mapping --------------------------------------------------------------------------------


def _caller(who: Principal) -> Caller:
    """The verified caller as Vault takes it (I-2). The dev principal names its user by a
    string, so it gets a UUID derived from its organisation and name, as in
    `ingestion.caller_of`."""
    try:
        user = uuid.UUID(who.user_id)
    except ValueError:
        user = uuid.uuid5(who.org_id, who.user_id)
    return Caller(org_id=who.org_id, user_id=user, roles=who.roles)


def _row(summary: CollectionSummary) -> CollectionRow:
    return CollectionRow(
        id=str(summary.id),
        name=summary.name,
        department=summary.department_name,
        ownerId="" if summary.owner_user_id is None else str(summary.owner_user_id),
        owner=summary.owner_name,
        docs=summary.documents,
        sensitivity=SENSITIVITY[summary.privacy_class],
        source=CollectionSourceRef(kind="upload", name=_UPLOADS),
        moreSources=0,
        refresh=_MANUAL,
        lastSync=summary.last_activity.isoformat(),
        reading=summary.reading,
    )


def _doc(index: int, row: CollectionDocumentRow) -> CollectionDoc:
    return CollectionDoc(
        index=index,
        name=row.name,
        type=row.source_ext.upper() if row.source_ext else _NONE,
        path="",
        version=_NONE if row.version_no is None else f"v{row.version_no}",
        status=_STATUS[row.state],
        effective="" if row.effective_from is None else row.effective_from.isoformat(),
        pages=row.page_count or 0,
        quality=0,
        tables=0,
        note=row.failure_code or "",
        addedBy="",
    )


def _count_tone(count: int, busy: Tone, idle: Tone) -> Tone:
    return busy if count else idle


def _list_stats(rows: Sequence[CollectionSummary]) -> list[Stat]:
    reading = sum(1 for row in rows if row.reading)
    return [
        Stat(label="Collections", value=str(len(rows)), tone="pri"),
        Stat(label="Documents", value=str(sum(row.documents for row in rows)), tone="sec"),
        Stat(label="Reading now", value=str(reading), tone=_count_tone(reading, "warn", "mut")),
    ]


def _detail(found: CollectionDetailRow) -> CollectionDetail:
    summary = found.summary
    states = [row.state for row in found.documents]
    processing = states.count("processing")
    attention = sum(1 for state in states if state in _NEEDS_ATTENTION)
    row = _row(summary)
    settings = found.settings
    return CollectionDetail(
        id=row.id,
        name=row.name,
        department=summary.department_name,
        departmentId="" if summary.department_id is None else str(summary.department_id),
        ownerId=row.ownerId,
        owner=row.owner,
        description=found.description,
        sensitivity=row.sensitivity,
        access="Groups",
        groups=list(found.audience),
        includes=_includes(settings),
        pii=_PII[settings.personal_data],
        ownerUploads=False,
        profile=_PROFILES[settings.reading_profile],
        effectiveFrom=_EFFECTIVE_FROM[settings.effective_from_rule],
        versions=_VERSIONS,
        refresh=_NO_REFRESH,
        stats=[
            Stat(label="Documents", value=str(summary.documents), tone="pri"),
            Stat(
                label="Processing",
                value=str(processing),
                tone=_count_tone(processing, "warn", "mut"),
            ),
            Stat(
                label="Needs attention",
                value=str(attention),
                tone=_count_tone(attention, "err", "ok"),
            ),
        ],
        firstRead=None,
        sources=[
            CollectionSource(
                index=0,
                kind="upload",
                label=_UPLOADS,
                path="",
                schedule=_MANUAL,
                last=row.lastSync,
                status="Ready",
                files=summary.documents,
                permissions="Collection groups",
                signsInAs="",
                credentials="",
                changeDetection="",
            )
        ],
        documents=[_doc(index, doc) for index, doc in enumerate(found.documents)],
        syncs=[],
        usedBy=[],
        quality=CollectionQuality(stats=[], bars=[], low=[], kinds=[], scripts=[]),
    )


def file_type_options() -> list[FileTypeOption]:
    """What the Knowledge intake gate admits, in the wizard's words, with each type's file
    extensions. A type the table above does not name is shown by its subtype."""
    allowed = KNOWLEDGE.intake.allowed_media_types
    named = [
        FileTypeOption(label=label, extensions=list(extensions))
        for media_type, label, extensions in _FILE_TYPES
        if media_type in allowed
    ]
    known = {media_type for media_type, _, _ in _FILE_TYPES}
    others = sorted(t.rsplit("/", 1)[-1] for t in allowed - known)
    return named + [FileTypeOption(label=t.upper(), extensions=[t.lower()]) for t in others]


def file_types() -> list[str]:
    """What the Knowledge intake gate admits, in the wizard's words."""
    return [option.label for option in file_type_options()]


def _media_extensions() -> dict[str, frozenset[str]]:
    allowed = KNOWLEDGE.intake.allowed_media_types
    table = {media_type: frozenset(ext) for media_type, _, ext in _FILE_TYPES}
    return {t: table.get(t, frozenset({t.rsplit("/", 1)[-1].lower()})) for t in allowed}


def _includes(settings: CollectionSettings) -> CollectionIncludes:
    chosen = set(settings.include_extensions)
    options = file_type_options()
    labels = [o.label for o in options if not chosen or chosen & set(o.extensions)]
    size = settings.max_file_bytes or COLLECTION_MAX_FILE_BYTES
    return CollectionIncludes(
        fileTypes=labels,
        exclude=", ".join(settings.exclude_patterns),
        maxFileMb=max(1, size // _MIB),
        duplicates="Keep one copy" if settings.skip_duplicates else "Keep all",
    )


def _source_types() -> list[SourceType]:
    return [
        SourceType(
            kind=kind,
            label=label,
            description=description,
            connector="" if kind == "upload" else _NOT_CONNECTED,
            available=kind == "upload" or kind in CONNECTORS_AVAILABLE,
        )
        for kind, label, description in _SOURCE_TYPES
    ]


def _wizard(
    groups: list[WizardGroup], departments: list[WizardDepartment], owners: list[WizardOwner]
) -> CollectionWizard:
    return CollectionWizard(
        sourceTypes=_source_types(),
        departments=[d.name for d in departments],
        departmentOptions=departments,
        owners=owners,
        groups=groups,
        fileTypes=file_types(),
        fileTypeOptions=file_type_options(),
        maxFileMb=_MAX_FILE_MB,
        sensitivities=list(_PRIVACY_FOR),
        piiRules=list(_PII.values()),
        profiles=list(_PROFILES.values()),
        effectiveFrom=list(_EFFECTIVE_FROM.values()),
        schedules=[],
        sharepointSites=[],
        sharepointLibraries=[],
        driveFolders=[],
        eofficeCategories=[],
        sampleFiles=[],
    )


# ---- problems -------------------------------------------------------------------------------


def _unavailable() -> JSONResponse:
    return problem_response(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        title="Collections unavailable",
        code="collections_unavailable",
        detail="Collections cannot be read or changed now. Try again later.",
    )


def _not_found() -> JSONResponse:
    return problem_response(
        status_code=status.HTTP_404_NOT_FOUND,
        title="No such collection",
        code="collection_not_found",
        detail="The collection id is unknown.",
    )


def _bad_request(code: str, detail: str) -> JSONResponse:
    return problem_response(
        status_code=status.HTTP_400_BAD_REQUEST,
        title="Collection not valid",
        code=code,
        detail=detail,
    )


_WRITERS_ONLY: Final = "Creating a collection needs the knowledge owner or platform admin role."
_READERS_ONLY: Final = "Collections need the knowledge owner, platform admin or auditor role."


class _Invalid(Exception):
    """A body the route refuses with a 400: a stable code and a detail naming a field only."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


def _parsed(body: object) -> CollectionCreate:
    if not isinstance(body, dict):
        raise _Invalid("invalid_body", "Send the collection as a JSON object.")
    try:
        return CollectionCreate.model_validate(body)
    except ValidationError as error:
        fields = sorted(
            {str(e["loc"][0]) for e in error.errors() if e["loc"]}
            & set(CollectionCreate.model_fields)
        )
        detail = f"Check these fields: {', '.join(fields) or 'body'}."
        raise _Invalid("invalid_collection", detail) from None


def _checked(sent: CollectionCreate) -> NewCollection:
    name = sent.name.strip()
    if not 1 <= len(name) <= COLLECTION_NAME_MAX:
        raise _Invalid("invalid_name", f"The name must be 1 to {COLLECTION_NAME_MAX} characters.")
    description = (sent.description or "").strip() or None
    if description is not None and len(description) > COLLECTION_DESCRIPTION_MAX:
        raise _Invalid(
            "invalid_description",
            f"The description must be at most {COLLECTION_DESCRIPTION_MAX} characters.",
        )
    groups = tuple(dict.fromkeys(group.strip() for group in sent.groups))
    if not groups or not all(groups):
        raise _Invalid("groups_required", "Choose at least one group who may read it.")
    if len(groups) > COLLECTION_GROUPS_MAX:
        raise _Invalid("invalid_collection", f"Choose at most {COLLECTION_GROUPS_MAX} groups.")
    new = NewCollection(
        name=name,
        privacy_class=_PRIVACY_FOR[sent.sensitivity],
        audience=groups,
        description=description,
        department_id=_id(sent.department, "unknown_department", _UNKNOWN_DEPARTMENT),
        owner_user_id=_id(sent.ownerId, "invalid_owner", _INVALID_OWNER),
        settings=_settings(sent),
    )
    try:
        check_new_collection(new)
    except ValueError:
        # The checks above cover length and count, so what is left is a group no organisation
        # could have (a comma in it): the same answer as a group this one does not have.
        raise _Invalid("unknown_groups", _UNKNOWN_GROUPS) from None
    return new


def _id(sent: str | None, code: str, detail: str) -> uuid.UUID | None:
    """An optional id from the body: absent, null or empty is none; anything else must be one."""
    if sent is None or not sent.strip():
        return None
    try:
        return uuid.UUID(sent.strip())
    except ValueError:
        raise _Invalid(code, detail) from None


def _extensions(labels: list[str] | None) -> tuple[str, ...]:
    """The extensions of the chosen file types; empty (every type) when all or none was sent."""
    if labels is None:
        return ()
    options = {o.label: o.extensions for o in file_type_options()}
    chosen = set(labels)
    if not chosen:
        raise _Invalid("file_types_required", "Choose at least one file type.")
    if not chosen <= set(options):
        raise _Invalid("invalid_file_types", "Choose file types from the wizard's list.")
    if chosen == set(options):
        return ()
    return tuple(sorted({ext for label in chosen for ext in options[label]}))


def _patterns(sent: str | None) -> tuple[str, ...]:
    patterns = tuple(dict.fromkeys(p.strip() for p in (sent or "").split(",") if p.strip()))
    if len(patterns) > COLLECTION_PATTERNS_MAX or any(
        len(p) > COLLECTION_PATTERN_CHARS or not p.isprintable() for p in patterns
    ):
        raise _Invalid(
            "invalid_exclude",
            f"Give at most {COLLECTION_PATTERNS_MAX} patterns of at most "
            f"{COLLECTION_PATTERN_CHARS} characters.",
        )
    return patterns


def _settings(sent: CollectionCreate) -> CollectionSettings:
    """The stored settings of a wizard body; an absent field keeps the default of a collection
    made before the wizard stored anything."""
    rule: dict[str, PersonalDataRule] = {label: code for code, label in _PII.items()}
    profile: dict[str, ReadingProfile] = {label: code for code, label in _PROFILES.items()}
    effective: dict[str, EffectiveFromRule] = {
        label: code for code, label in _EFFECTIVE_FROM.items()
    }
    return CollectionSettings(
        include_extensions=_extensions(sent.fileTypes),
        exclude_patterns=_patterns(sent.exclude),
        max_file_bytes=None if sent.maxFileMb is None else sent.maxFileMb * _MIB,
        skip_duplicates=sent.duplicates == "Keep one copy",
        personal_data=rule[sent.pii] if sent.pii else "mask",
        reading_profile=profile[sent.profile] if sent.profile else "knowledge",
        effective_from_rule=effective[sent.effectiveFrom] if sent.effectiveFrom else "document",
    )


def new_collection(body: object) -> NewCollection | JSONResponse:
    """The collection a wizard body asks for, or the 400 that says what is wrong. The
    problem names a field, never the value sent (I-1)."""
    try:
        return _checked(_parsed(body))
    except _Invalid as refused:
        return _bad_request(refused.code, refused.detail)


_UNKNOWN_GROUPS: Final = "Every group must be one of this organisation's groups."
_UNKNOWN_DEPARTMENT: Final = "The department must be one of this organisation's departments."
_INVALID_OWNER: Final = (
    "The knowledge owner must be an active user with the knowledge owner or platform admin role."
)
# What Vault found missing in the directory, as the 400 the contract declares for each.
_DIRECTORY_REFUSALS: Final[dict[type[ValueError], tuple[str, str]]] = {
    UnknownGroupsError: ("unknown_groups", _UNKNOWN_GROUPS),
    UnknownDepartmentError: ("unknown_department", _UNKNOWN_DEPARTMENT),
    InvalidOwnerError: ("invalid_owner", _INVALID_OWNER),
}


async def _create(
    store: CollectionAdmin, caller: Caller, new: NewCollection
) -> CollectionRow | JSONResponse:
    """Create `new` as `caller`, and answer with its row or the Problem for Vault's refusal."""
    try:
        created = await store.create(caller, new)
    except CollectionNameTakenError:
        return problem_response(
            status_code=status.HTTP_409_CONFLICT,
            title="Name already used",
            code="collection_name_taken",
            detail="Another collection already has this name. Choose another.",
        )
    except (UnknownGroupsError, UnknownDepartmentError, InvalidOwnerError) as error:
        return _bad_request(*_DIRECTORY_REFUSALS[type(error)])
    except PermissionError:
        # Vault refused in SQL (I-5): the session's roles no longer allow it.
        return forbidden(_WRITERS_ONLY)
    except ConnectionError:
        _log.warning("api.collections.unavailable")
        return _unavailable()
    # The id is in the audit row; the log keeps only that a collection was made (I-1).
    _log.info("api.collections.created", extra={"utinix.outcome": "created"})
    return _row(created)


async def _body(request: Request) -> object:
    try:
        return cast("object", await request.json())
    except ValueError:  # not JSON at all (json.JSONDecodeError and UnicodeDecodeError)
        return None  # refused as `invalid_body` with any other non-object


# ---- admitting a file into a collection (POST /admin/v1/ingestions) --------------------------


class Refusal(Exception):
    """A file the collection's settings do not admit: the Problem's status, code and detail.
    The detail names the rule, never the file (I-1)."""

    def __init__(self, status_code: int, code: str, detail: str) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.detail = detail

    def response(self) -> JSONResponse:
        return problem_response(
            status_code=self.status_code,
            title="Not admitted to this collection",
            code=self.code,
            detail=self.detail,
        )


def _today_in_india() -> date:
    return datetime.now(_IST).date()


def admit_file(
    intake: CollectionIntake,
    filename: str | None,
    effective_from: date | None,
    today: date | None = None,
) -> date | None:
    """Check one stored file against its collection's settings (AD-KN-02) and return the
    effective date the job gets, or raise `Refusal`. Pure: the caller read `intake` from Vault.

    The type is judged on the object's sniffed media type (what Lens's intake gate found) and,
    when there is one, on the filename's extension, so renaming a file cannot slip it past
    the list. Patterns match the whole file name, case-insensitively.
    """
    settings = intake.settings
    if settings.include_extensions:
        allowed = set(settings.include_extensions)
        sniffed = _media_extensions().get(intake.media_type, frozenset())
        found = _EXTENSION.search(filename or "")
        named = found.group(1).lower() if found else None
        if not allowed & sniffed or (named is not None and named not in allowed):
            raise Refusal(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                "collection_file_type",
                "This collection does not take this type of file.",
            )
    name = (filename or "").lower()
    if name and any(fnmatch.fnmatchcase(name, p.lower()) for p in settings.exclude_patterns):
        raise Refusal(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "collection_file_excluded",
            "The file name matches one of the collection's leave-out patterns.",
        )
    largest = settings.max_file_bytes or COLLECTION_MAX_FILE_BYTES
    if intake.size_bytes > largest:
        raise Refusal(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "collection_file_too_large",
            f"The collection takes files of at most {max(1, largest // _MIB)} MB.",
        )
    if settings.skip_duplicates and intake.duplicate:
        raise Refusal(
            status.HTTP_409_CONFLICT,
            "collection_duplicate",
            "A file with the same content is already in this collection.",
        )
    if effective_from is not None:
        return effective_from
    if settings.effective_from_rule == "per_file":
        raise Refusal(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "effective_date_required",
            "This collection needs the effective date of each file.",
        )
    if settings.effective_from_rule == "upload":
        return today or _today_in_india()
    return None


async def admit(  # noqa: PLR0913 - one ingestion request's fields, keyword-only
    store: CollectionAdmin,
    who: Principal,
    *,
    collection_ref: str,
    object_ref: str,
    filename: str | None,
    effective_from: date | None,
) -> date | None:
    """`admit_file` for an ingestion request, reading the facts from Vault as the caller.
    An unknown collection or object is left to the job store, which answers 422 for both."""
    try:
        object_id = uuid.UUID(object_ref)
    except ValueError:
        return effective_from
    intake = await store.intake(_caller(who), collection_ref, object_id)
    if intake is None:
        return effective_from
    try:
        return admit_file(intake, filename, effective_from)
    except Refusal as refused:
        # The code is one of a fixed set; the file name and the collection stay out (I-1).
        _log.info("api.collections.file_refused", extra={"utinix.outcome": refused.code})
        raise


# ---- routes ---------------------------------------------------------------------------------


def build_router(store: CollectionAdmin | None) -> APIRouter:
    """The collection routes over Vault's store; None (no database configured) answers 503.
    They always authenticate: there is no open mode on fakes."""
    router = APIRouter()

    async def caller(
        request: Request, roles: frozenset[str], denied: str
    ) -> tuple[CollectionAdmin, Caller] | JSONResponse:
        who = await authenticate(request)  # also checks Origin and the CSRF token on a POST
        if isinstance(who, JSONResponse):
            return who
        if not who.has_any_role(*roles):
            return forbidden(denied)
        return _unavailable() if store is None else (store, _caller(who))

    @router.get(COLLECTIONS_PATH, operation_id="listCollections", response_model=CollectionsView)
    async def list_collections(http: Request) -> CollectionsView | JSONResponse:
        found = await caller(http, COLLECTION_READERS, _READERS_ONLY)
        if isinstance(found, JSONResponse):
            return found
        admin, who = found
        try:
            rows = await admin.collections(who)
        except ConnectionError:
            _log.warning("api.collections.unavailable")
            return _unavailable()
        return CollectionsView(
            items=[_row(r) for r in rows], total=len(rows), stats=_list_stats(rows)
        )

    @router.post(
        COLLECTIONS_PATH,
        operation_id="createCollection",
        status_code=status.HTTP_201_CREATED,
        response_model=CollectionRow,
    )
    async def create_collection(http: Request) -> CollectionRow | JSONResponse:
        found = await caller(http, COLLECTION_WRITERS, _WRITERS_ONLY)
        if isinstance(found, JSONResponse):
            return found
        new = new_collection(await _body(http))
        return new if isinstance(new, JSONResponse) else await _create(*found, new)

    # Before /{collectionId}, or "wizard" would be read as an id.
    @router.get(WIZARD_PATH, operation_id="getCollectionWizard", response_model=CollectionWizard)
    async def get_collection_wizard(http: Request) -> CollectionWizard | JSONResponse:
        found = await caller(http, COLLECTION_READERS, _READERS_ONLY)
        if isinstance(found, JSONResponse):
            return found
        admin, who = found
        try:
            groups = await admin.groups(who)
            departments = await admin.departments(who)
            owners = await admin.owners(who)
        except ConnectionError:
            _log.warning("api.collections.unavailable")
            return _unavailable()
        return _wizard(
            [WizardGroup(name=g.name, members=g.members) for g in groups],
            [WizardDepartment(id=str(d.id), name=d.name) for d in departments],
            [WizardOwner(id=str(o.id), name=o.name, department=o.department) for o in owners],
        )

    @router.get(DETAIL_PATH, operation_id="getCollection", response_model=CollectionDetail)
    async def get_collection(http: Request, collectionId: str) -> CollectionDetail | JSONResponse:
        found = await caller(http, COLLECTION_READERS, _READERS_ONLY)
        if isinstance(found, JSONResponse):
            return found
        admin, who = found
        try:
            parsed = uuid.UUID(collectionId)
        except ValueError:
            return _not_found()
        try:
            detail = await admin.collection(who, parsed)
        except ConnectionError:
            _log.warning("api.collections.unavailable")
            return _unavailable()
        # Unknown and not visible are the same answer: the caller learns nothing (fail closed).
        return _not_found() if detail is None else _detail(detail)

    return router


__all__ = [
    "CONNECTORS_AVAILABLE",
    "SENSITIVITY",
    "CollectionCreate",
    "CollectionDetail",
    "CollectionRow",
    "CollectionWizard",
    "CollectionsView",
    "Refusal",
    "admit",
    "admit_file",
    "build_router",
    "file_type_options",
    "file_types",
    "new_collection",
]
