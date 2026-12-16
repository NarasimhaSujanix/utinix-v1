"""Where adapters are chosen. The one file that changes when a real dependency lands.

Today every port is satisfied by Lens's in-memory fake, because Vault, Shield and Cortex are
not built yet. **This wiring is for local development and tests only. It is not deployable.**
`FakeJobStore` and `FakeChunkStore` are plain per-process dicts, so behind `uvicorn
--workers N` a job created by one worker is invisible to the other N-1: polling a job id 404s
(N-1)/N of the time and Idempotency-Key stops deduplicating at all. Nothing here is durable
across a restart either. `build_ingestion_deps` therefore refuses to build on a deployed
profile; see the guard below.

What *is* deliberate is the seam, not the fakes: the pipeline is written against ports, so
swapping a fake for a real adapter is an edit here and nowhere else. Each fake below names the
owner who replaces it, so that seam is obvious in review.
"""

from __future__ import annotations

import os
from typing import Final

from utinix.lens.api import IngestionDeps, default_registry
from utinix.lens.fakes import (
    FakeAudit,
    FakeChunkStore,
    FakeEmbedder,
    FakeJobStore,
    FakeMask,
    FakeObjectStore,
)

ENV_VAR: Final = "UTINIX_ENV"
# Profiles that mean "a real deployment on a Spark", where per-process state is wrong. Staging
# is included: it runs the same signed bundle as production (AGENTS.md, "Where things run").
DEPLOYED_PROFILES: Final = frozenset({"production", "prod", "staging"})


def build_ingestion_deps() -> IngestionDeps:
    """Assemble the ingestion pipeline's dependencies from in-memory fakes.

    Raises `RuntimeError` when `UTINIX_ENV` names a deployed profile (one of
    `DEPLOYED_PROFILES`), because the fakes are per-process and would lose jobs silently under
    more than one worker. Unset or any other value - the local and CI default - builds as
    before. Remove the guard only together with the fakes it protects.

    Replace, in order of arrival:
      objects  -> SeaweedFS reader        (Relay: Joel, Ajith)
      mask     -> Shield masking port     (Shield: Kartick)
      embedder -> bge-m3 via vLLM         (Cortex/Forge: Lourdu Raju)
      chunks   -> Postgres + pgvector     (Vault: Indra)
      jobs     -> Postgres job queue      (Vault: Indra)
      audit    -> append-only audit log   (Audit)
    """
    profile = os.environ.get(ENV_VAR, "").strip().lower()
    if profile in DEPLOYED_PROFILES:
        raise RuntimeError(
            f"{ENV_VAR}={profile!r} asks for a deployed profile, but every ingestion port here "
            "is an in-memory fake: job state would not survive a restart and would not be "
            "shared between uvicorn workers. Wire the real adapters in "
            "utinix.api.wiring before deploying."
        )
    return IngestionDeps(
        objects=FakeObjectStore(),
        mask=FakeMask(),
        embedder=FakeEmbedder(),
        chunks=FakeChunkStore(),
        jobs=FakeJobStore(),
        audit=FakeAudit(),
        registry=default_registry(),
    )


__all__ = ["DEPLOYED_PROFILES", "ENV_VAR", "build_ingestion_deps"]
