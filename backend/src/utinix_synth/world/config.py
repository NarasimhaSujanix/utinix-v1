"""Fixed parameters of the synthetic world. Change SEED and everything changes, consistently."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")

# The same org id the dev chat path uses (cli/dev_chat.py), so knowledge and identity line up.
_DEV = uuid.uuid5(uuid.NAMESPACE_URL, "https://utinix.ai/dev")
ORG_ID = uuid.uuid5(_DEV, "org")
ORG_NAME = "Kalinga Power Distribution Ltd (synthetic)"
ORG_SHORT = "KPDL"
ORG_SLUG = "kpdl-synthetic"
EMAIL_DOMAIN = "kpdl.example"  # RFC 2606: can never be a real mailbox


@dataclass(frozen=True, slots=True)
class WorldConfig:
    """``consumers`` and ``staff`` scale the world; tests use small values."""

    seed: int = 20261216
    consumers: int = 50_000
    staff: int = 200
    first_month: tuple[int, int] = (2024, 12)  # first consumption month
    months: int = 27  # through Feb 2027: 24 of history before NOW, the rest for the live feed
    now: datetime = datetime(2026, 12, 16, 9, 30, tzinfo=IST)

    def uid(self, kind: str, key: object) -> uuid.UUID:
        """A stable UUID for any entity, so reruns and every database agree on ids."""
        return uuid.uuid5(_DEV, f"{self.seed}:{kind}:{key}")


def utc(dt: datetime) -> datetime:
    return dt.astimezone(UTC)
