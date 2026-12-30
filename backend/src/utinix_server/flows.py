"""The two file settings in ``.env``: where files are kept and what happens to them.

``UTINIX_OBJECT_STORE``  ``seaweedfs`` or ``local`` (see ``vault.object_store_kind``).
``UTINIX_FILE_FLOW``     ``normal`` (default) or ``lens``:

- ``normal``: a chat file is stored and virus-scanned, and kept for its owner to download.
  Nobody reads it; answers come from the knowledge collections only. Attaching a file to a
  chat answers 409 ``file_reading_off``.
- ``lens``: as ``normal``, and then Lens reads it (the Chat lane: masked, chunked, embedded)
  into Vault, so the next answer in that chat may quote it, labelled as the user's own file.
  The Lens worker does the reading; it needs the same setting.

The API and every worker must run with the same two values; each logs them at start-up and
Pulse shows them as ``utinix_file_flow_info``. Owner: Vault (Indra).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Final

from utinix.api.wiring import FileFlow
from utinix.pulse import METRICS
from utinix.vault import api as vault

FILE_FLOW_ENV: Final = "UTINIX_FILE_FLOW"

_log = logging.getLogger("utinix.config")


def file_flow(env: Mapping[str, str]) -> FileFlow:
    """``UTINIX_FILE_FLOW``: ``normal`` when unset; anything but the two values is an error."""
    value = env.get(FILE_FLOW_ENV, "").strip().lower() or "normal"
    if value == "lens":
        return "lens"
    if value == "normal":
        return "normal"
    raise ValueError(f"{FILE_FLOW_ENV} must be lens or normal")


def announce(env: Mapping[str, str]) -> tuple[FileFlow, vault.ObjectStoreKind]:
    """Check both settings, log them (values from closed sets only, I-1) and show them in
    Pulse. A wrong value stops start-up here."""
    flow, store = file_flow(env), vault.object_store_kind(env)
    _log.info("config.file_flow", extra={"utinix.flow": flow, "utinix.store": store})
    METRICS.file_flow_info(flow, store)
    return flow, store
