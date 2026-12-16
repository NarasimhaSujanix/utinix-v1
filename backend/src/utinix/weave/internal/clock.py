"""Production Clock implementation.

Keeping the implementation outside the Protocol file keeps ``ports.py``
free of runtime code; fakes live in ``fakes.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime


class SystemClock:
    """Returns the current UTC wall-clock time."""

    __slots__ = ()

    def now(self) -> datetime:
        return datetime.now(tz=UTC)
