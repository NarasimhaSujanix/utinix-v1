"""Department LiteLLM keys from the key file the #577 sync job writes (#578, ADR 0033).

The file is JSON, mode 600, owned by the API's user::

    {"departments": {"billing": {"internal": "sk-...", "external": "sk-..."}}}

``internal`` is the key of the department's team for our own models; ``external`` (optional)
is the key of its outside-model team (Claude). Department names match case-insensitively. The
file is read again when it changes, so a sync run needs no API restart. Keys are never logged.
"""

from __future__ import annotations

import json
import logging
import stat
from pathlib import Path
from typing import cast

from utinix.conduit.ports import KeyCoverage

type _Keys = dict[tuple[str, bool], str]

logger = logging.getLogger(__name__)
KEY_FILE_STALE_EVENT = "conduit.department_keys.stale"


class KeyFileError(ValueError):
    """The key file is unsafe or malformed; the API refuses to start rather than guess."""


def _parse(text: str) -> _Keys:
    try:
        payload: object = json.loads(text)
    except json.JSONDecodeError as exc:
        raise KeyFileError("the department key file is not valid JSON") from exc
    departments = (
        cast(dict[str, object], payload).get("departments") if isinstance(payload, dict) else None
    )
    if not isinstance(departments, dict):
        raise KeyFileError('the department key file needs a "departments" object')
    keys: _Keys = {}
    for name, entry in cast(dict[str, object], departments).items():
        if not isinstance(entry, dict):
            raise KeyFileError("each department needs an object of keys")
        fields = cast(dict[str, object], entry)
        for field, external in (("internal", False), ("external", True)):
            value = fields.get(field)
            if value is None:
                continue
            if not isinstance(value, str) or not value:
                raise KeyFileError(f"a department's {field} key must be a non-empty string")
            keys[name.casefold(), external] = value
    return keys


class FileDepartmentKeys:
    """Implements ``DepartmentKeys`` over the key file; re-reads it when its mtime changes."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._mtime_ns = -1
        self._keys: _Keys = {}
        self._load()  # fail at start-up, not on the first chat

    def _load(self) -> None:
        info = self._path.stat()
        if info.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
            msg = f"{self._path} must be readable by its owner only (chmod 600)"
            raise KeyFileError(msg)
        if info.st_mtime_ns != self._mtime_ns:
            self._keys = _parse(self._path.read_text(encoding="utf-8"))
            self._mtime_ns = info.st_mtime_ns

    def key_for(self, department: str | None, *, external: bool) -> str | None:
        if department is None:
            return None
        try:
            self._load()
        except (OSError, KeyFileError) as exc:
            # A sync run mid-write or a removed file: keep the keys read last, and say so. The
            # proxy still enforces budgets with those keys. Only the error type is logged.
            logger.warning(KEY_FILE_STALE_EVENT, extra={"error.type": type(exc).__name__})
        return self._keys.get((department.casefold(), external))

    def coverage(self) -> dict[str, KeyCoverage]:
        try:
            self._load()
        except (OSError, KeyFileError) as exc:
            logger.warning(KEY_FILE_STALE_EVENT, extra={"error.type": type(exc).__name__})
        names = sorted({name for name, _ in self._keys})
        return {n: KeyCoverage((n, False) in self._keys, (n, True) in self._keys) for n in names}
