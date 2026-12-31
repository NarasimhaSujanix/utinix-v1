"""Directory sync: a removal in the directory reaches a signed-in user within one interval
(#83, I-5, ADR 0011 decision 9).

Nothing else reads the directory between sign-ins. This job looks up everyone with a live session:
their groups become the directory's, and the sessions of anyone disabled or gone end. It never
writes `app_user.status`: that would keep them out after the directory enables them again.

An outage is not a removal: a person who cannot be read keeps what they have, and a few failures in
a row stop the run and sign nobody out. Nor is anyone signed out when too many look gone at once,
as with a wrong setting. One bad record never holds back other people's removals.

Owner: Keystone (Rajesh).
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import timedelta
from typing import Final
from uuid import UUID

from utinix.keystone.ports import Directory, DirectorySyncStore

_log = logging.getLogger("utinix.keystone.directory")

# identity.user_group.external_id holds at most 255 characters.
_PATH: Final = re.compile(r"^(?=.{2,255}$)(/[^/\x00-\x1f]+)+$")
_OUTAGE: Final = 5  # failures in a row that end a run
_FEW: Final = 3  # a run signs out this many people, or a fifth of those it read if that is more


def group_paths(raw: Iterable[object]) -> frozenset[str]:
    """The full directory paths in `raw` (`/north/billing`); anything else maps to nothing."""
    return frozenset(g for g in raw if isinstance(g, str) and _PATH.fullmatch(g))


@dataclass(frozen=True, slots=True)
class SyncReport:
    synced: int
    signed_out: int  # people, not sessions
    unclear: int  # passed over and left as they were: someone has to fix their directory record
    complete: bool  # False: someone could not be read or written, or too many looked gone


async def _each(people: Iterable[str], act: Callable[[str], Awaitable[None]]) -> tuple[bool, bool]:
    """`act` on each person. Whether it worked for all, and whether failures in a row ended it."""
    complete, in_a_row = True, 0
    for person in people:
        try:
            await act(person)
            in_a_row = 0
        except Exception as error:  # noqa: BLE001 - logged; one person must not block the others
            extra = {"error.type": type(error).__name__}
            _log.warning("keystone.directory_sync.person_failed", extra=extra)
            complete, in_a_row = False, in_a_row + 1
            if in_a_row == _OUTAGE:
                return False, True
    return complete, False


async def sync_directory(
    org_id: UUID, directory: Directory, store: DirectorySyncStore
) -> SyncReport:
    """One run over everyone who is signed in. Logs counts only, never who (I-1)."""
    count, gone = Counter[str](), list[str]()

    async def read(subject: str) -> None:
        try:
            groups = await directory.groups_of(subject)
        except LookupError:
            count["unclear"] += 1
            return
        if groups is None:
            gone.append(subject)
        else:
            await store.sync_groups(org_id, subject, group_paths(groups))
            count["synced"] += 1

    async def sign_out(subject: str) -> None:
        await store.end_user_sessions(org_id, subject)
        count["signed_out"] += 1

    complete, outage = await _each(sorted(await store.live_subjects(org_id)), read)
    if gone and (outage or len(gone) > max(_FEW, (count["synced"] + len(gone)) // 5)):
        complete, count["held"] = False, len(gone)
    else:
        complete = (await _each(gone, sign_out))[0] and complete
    # One event per count: Pulse keeps only the fields on its allowlist.
    for outcome, people in count.items():
        extra = {"utinix.outcome": outcome, "utinix.items": people}
        level = logging.WARNING if outcome in ("unclear", "held") else logging.INFO
        _log.log(level, "keystone.directory_sync.people", extra=extra)
    if complete:
        _log.info("keystone.directory_sync.completed")
    else:
        _log.warning("keystone.directory_sync.incomplete")
    return SyncReport(count["synced"], count["signed_out"], count["unclear"], complete)


async def run_directory_sync(
    org_id: UUID,
    directory: Directory,
    store: DirectorySyncStore,
    *,
    interval: timedelta,
    stop: asyncio.Event,
) -> None:
    """Sync now and then every `interval`, until `stop` is set. A failed run is tried again."""
    if interval <= timedelta(0):
        raise ValueError("the sync interval must be positive")
    while not stop.is_set():
        try:
            await sync_directory(org_id, directory, store)
        except Exception as error:  # noqa: BLE001 - logged and tried again: it must not end the job
            extra = {"error.type": type(error).__name__}
            _log.error("keystone.directory_sync.failed", extra=extra)
        try:
            await asyncio.wait_for(stop.wait(), interval.total_seconds())
        except TimeoutError:
            continue
