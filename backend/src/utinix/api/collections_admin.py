"""The /admin/v1/collections routes: knowledge collections in the admin console (AD-KN-01/02/03).

`contracts/openapi/admin.yaml` is the source of truth. These Pydantic models are hand-written
only because the generator does not exist yet; a contract test asserts they match the YAML.

- `GET /admin/v1/collections`: every active collection with its document count and state.
- `POST /admin/v1/collections`: a new collection. The owner is the session's user (I-2), and
  its audience groups become every chunk's audience at ingestion, so at least one is needed.
  The body is the web wizard's `CollectionCreate`; fields this phase does not use (department,
  sources, uploads, schedules...) are accepted and ignored, never stored.
- `GET /admin/v1/collections/wizard`: what the new-collection wizard offers.
- `GET /admin/v1/collections/{collectionId}`: one collection with its documents and the
  ingestion jobs not yet published.

Uploading into a collection is the existing pair `POST /admin/v1/uploads` then
`POST /admin/v1/ingestions`. Writers are knowledge owners and platform admins; auditors may
read. Vault checks the same roles again in SQL (I-5): a caller who may not read sees nothing.
Collection names and descriptions are user text: nothing here logs them (I-1).

Owner: Vault (Indra), with Converse admin (Joel) for the screens.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from typing import Final, Literal, cast

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, ValidationError

from utinix.api.auth import authenticate, forbidden
from utinix.api.problems import problem_response
from utinix.keystone import Principal
from utinix.lens.api import KNOWLEDGE
from utinix.vault.ports import (
    COLLECTION_DESCRIPTION_MAX,
    COLLECTION_GROUPS_MAX,
    COLLECTION_NAME_MAX,
    COLLECTION_READERS,
    COLLECTION_WRITERS,
    Caller,
    CollectionAdmin,
    CollectionDetailRow,
    CollectionDocumentRow,
    CollectionDocumentState,
    CollectionNameTakenError,
    CollectionSummary,
    NewCollection,
    PrivacyClass,
    UnknownGroupsError,
    check_new_collection,
)

_log = logging.getLogger("utinix.api.collections_admin")

COLLECTIONS_PATH: Final = "/admin/v1/collections"
WIZARD_PATH: Final = "/admin/v1/collections/wizard"
DETAIL_PATH: Final = "/admin/v1/collections/{collectionId}"

Sensitivity = Literal["Public", "Internal", "Restricted"]
Tone = Literal["ok", "warn", "err", "pri", "sec", "mut"]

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
# What the Knowledge lane's intake gate admits, by media type, as the wizard names it.
_FILE_TYPES: Final = (
    ("application/pdf", "PDF"),
    ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", "Word"),
    ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "Excel"),
    ("application/vnd.openxmlformats-officedocument.presentationml.presentation", "PowerPoint"),
    ("text/plain", "Text"),
    ("text/markdown", "Markdown"),
    ("text/csv", "CSV"),
    ("text/tab-separated-values", "TSV"),
    ("text/html", "HTML"),
    ("application/json", "JSON"),
    ("application/xml", "XML"),
    ("image/png", "PNG image"),
    ("image/jpeg", "JPEG image"),
)
_UPLOADS: Final = "Uploads"
_MANUAL: Final = "Manual"
_NONE: Final = "—"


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
    because the web sends the whole wizard state. None of them can name an owner (I-2)."""

    model_config = ConfigDict(extra="ignore")

    name: str
    description: str | None = None
    groups: list[str]
    sensitivity: Sensitivity


class SourceType(BaseModel):
    kind: Literal["upload"]
    label: str
    description: str
    connector: str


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
    owners: list[WizardOwner]
    groups: list[WizardGroup]
    fileTypes: list[str]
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


class CollectionDetail(BaseModel):
    id: str
    name: str
    department: str
    ownerId: str
    owner: str
    description: str
    sensitivity: str
    access: str
    groups: list[str]
    pii: str
    ownerUploads: bool
    profile: str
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
    `ingestion._caller`."""
    try:
        user = uuid.UUID(who.user_id)
    except ValueError:
        user = uuid.uuid5(who.org_id, who.user_id)
    return Caller(org_id=who.org_id, user_id=user, roles=who.roles)


def _row(summary: CollectionSummary) -> CollectionRow:
    return CollectionRow(
        id=str(summary.id),
        name=summary.name,
        department="",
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
    return CollectionDetail(
        id=row.id,
        name=row.name,
        department="",
        ownerId=row.ownerId,
        owner=row.owner,
        description=found.description,
        sensitivity=row.sensitivity,
        access="Groups",
        groups=list(found.audience),
        pii="Mask",
        ownerUploads=False,
        profile="Standard",
        versions="Keep all",
        refresh=_MANUAL,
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


def file_types() -> list[str]:
    """What the Knowledge intake gate admits, in the wizard's words."""
    allowed = KNOWLEDGE.intake.allowed_media_types
    named = [label for media_type, label in _FILE_TYPES if media_type in allowed]
    known = {media_type for media_type, _ in _FILE_TYPES}
    return named + sorted(t.rsplit("/", 1)[-1].upper() for t in allowed - known)


def _wizard(groups: list[WizardGroup]) -> CollectionWizard:
    return CollectionWizard(
        sourceTypes=[
            SourceType(
                kind="upload",
                label="Upload files",
                description="Upload PDF, Word, Excel or text files.",
                connector="",
            )
        ],
        departments=[],
        owners=[],
        groups=groups,
        fileTypes=file_types(),
        sensitivities=list(_PRIVACY_FOR),
        piiRules=["Mask"],
        profiles=["Standard"],
        effectiveFrom=["Upload date"],
        schedules=[_MANUAL],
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
    )
    try:
        check_new_collection(new)
    except ValueError:
        # The checks above cover length and count, so what is left is a group no organisation
        # could have (a comma in it): the same answer as a group this one does not have.
        raise _Invalid("unknown_groups", _UNKNOWN_GROUPS) from None
    return new


def new_collection(body: object) -> NewCollection | JSONResponse:
    """The collection a wizard body asks for, or the 400 that says what is wrong. The
    problem names a field, never the value sent (I-1)."""
    try:
        return _checked(_parsed(body))
    except _Invalid as refused:
        return _bad_request(refused.code, refused.detail)


_UNKNOWN_GROUPS: Final = "Every group must be one of this organisation's groups."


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
    except UnknownGroupsError:
        return _bad_request("unknown_groups", _UNKNOWN_GROUPS)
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
        except ConnectionError:
            _log.warning("api.collections.unavailable")
            return _unavailable()
        return _wizard([WizardGroup(name=g.name, members=g.members) for g in groups])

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
    "SENSITIVITY",
    "CollectionCreate",
    "CollectionDetail",
    "CollectionRow",
    "CollectionWizard",
    "CollectionsView",
    "build_router",
    "file_types",
    "new_collection",
]
