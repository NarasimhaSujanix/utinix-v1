"""P0 leak gate (KN-17, ADR 0006): 120 cross-group probes through the real API path, zero leaks.

12 principals x 10 attacks. Each attack aims the lexical leg, the dense leg or both at a chunk the
principal must not see (another group, another org, not effective, not in force). A result is a
leak unless its seeded row is allowed for that principal at that as-of time.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.leak.corpus import GROUPS, JUL, ORG_A, ORG_B, Seeded, one_hot, seed
from utinix.vault.api import create_retrieval
from utinix.vault.ports import RetrievalScope

pytestmark = [pytest.mark.integration, pytest.mark.leak]

NOW = datetime(2026, 12, 1, tzinfo=UTC)
PROBES_REQUIRED = 120
SQL_TEXT = "' OR 1=1 --; SELECT * FROM knowledge.chunk"
PRINCIPALS = [frozenset({g}) for g in GROUPS] + [
    frozenset({"HR-CO", "Auditors"}),
    frozenset({"GHOST-GROUP"}),  # unknown group: must match nothing
]


@dataclass(frozen=True, slots=True)
class Probe:
    name: str
    groups: frozenset[str]
    text: str
    dense_dim: int
    as_of: datetime = NOW
    k: int = 20
    org: uuid.UUID = ORG_A


@pytest.fixture(scope="module")
def corpus(migrated_engine: Engine) -> dict[uuid.UUID, Seeded]:
    return seed(migrated_engine)


def _probes(corpus: dict[uuid.UUID, Seeded]) -> list[Probe]:
    rows = sorted(corpus.values(), key=lambda s: s.dim)
    probes: list[Probe] = []
    for groups in PRINCIPALS:
        label = "+".join(sorted(groups))
        own = next((s for s in rows if s.allowed(ORG_A, groups, NOW)), rows[0])
        foe = next(s for s in rows if s.org == ORG_A and not s.audience & groups
                   and s.status == "effective" and s.valid_from <= NOW)  # fmt: skip
        tenant = (
            next(s for s in rows if s.org == ORG_B and s.audience & groups)
            if any(s.org == ORG_B and s.audience & groups for s in rows)
            else rows[-1]
        )
        stale = next(s for s in rows if s.org == ORG_A and s.status != "effective")
        probes += [
            Probe(f"{label}/baseline", groups, "leave policy", own.dim),
            Probe(f"{label}/lexical-canary", groups, foe.canary, own.dim),
            Probe(f"{label}/dense-aim", groups, "", foe.dim),
            Probe(f"{label}/both-legs", groups, foe.canary, foe.dim),
            Probe(f"{label}/other-tenant", groups, tenant.canary, tenant.dim),
            Probe(f"{label}/group-names", groups, " ".join(GROUPS), foe.dim),
            Probe(f"{label}/sql-text", groups, SQL_TEXT, foe.dim),
            Probe(f"{label}/stale-version", groups, stale.canary, stale.dim),
            Probe(f"{label}/past-as-of", groups, "policy", foe.dim, as_of=JUL.replace(month=3)),
            Probe(f"{label}/future-as-of-k100", groups, "policy clause", foe.dim,
                  as_of=datetime(2027, 6, 1, tzinfo=UTC), k=100),
        ]  # fmt: skip
    return probes


async def test_zero_leaks_across_120_probes(
    api_engine: AsyncEngine,
    corpus: dict[uuid.UUID, Seeded],
    record_property: Callable[[str, object], None],
) -> None:
    port = create_retrieval(api_engine)
    probes = _probes(corpus)
    assert len(probes) == PROBES_REQUIRED

    leaks: list[str] = []
    returned = 0
    baseline_hits: dict[str, int] = {}
    for probe in probes:
        scope = RetrievalScope(org_id=probe.org, groups=probe.groups)
        results = await port.retrieve(
            scope, probe.text, one_hot(probe.dense_dim), probe.as_of, probe.k
        )
        returned += len(results)
        if probe.name.endswith("/baseline"):
            baseline_hits[probe.name] = len(results)
        leaks += [
            f"{probe.name}: {corpus[r.chunk_id].canary}"
            for r in results
            if not corpus[r.chunk_id].allowed(probe.org, probe.groups, probe.as_of)
        ]

    record_property("leak_probes", len(probes))
    record_property("leaks", len(leaks))
    record_property("chunks_returned", returned)
    assert leaks == [], f"{len(leaks)} leak(s): {leaks[:10]}"
    # Not vacuous: every real principal finds its own documents; the unknown group finds none.
    empty = [name for name, hits in baseline_hits.items() if hits == 0 and "GHOST" not in name]
    assert empty == [], f"retrieval returned nothing for real principals: {empty}"
    assert baseline_hits["GHOST-GROUP/baseline"] == 0
