"""Where adapters are chosen. The one file that changes when a real dependency lands.

Today every port is satisfied by Lens's in-memory fake, because Vault, Shield and Cortex are
not built yet. That is deliberate rather than temporary scaffolding: the pipeline is written
against ports, so swapping a fake for a real adapter is an edit here and nowhere else.

Each fake below names the owner who replaces it, so the seam is obvious in review.
"""

from __future__ import annotations

from utinix.lens.api import IngestionDeps, default_registry
from utinix.lens.fakes import (
    FakeAudit,
    FakeChunkStore,
    FakeEmbedder,
    FakeJobStore,
    FakeMask,
    FakeObjectStore,
)


def build_ingestion_deps() -> IngestionDeps:
    """Assemble the ingestion pipeline's dependencies.

    Replace, in order of arrival:
      objects  -> SeaweedFS reader        (Relay: Joel, Ajith)
      mask     -> Shield masking port     (Shield: Kartick)
      embedder -> bge-m3 via vLLM         (Cortex/Forge: Lourdu Raju)
      chunks   -> Postgres + pgvector     (Vault: Indra)
      jobs     -> Postgres job queue      (Vault: Indra)
      audit    -> append-only audit log   (Audit)
    """
    return IngestionDeps(
        objects=FakeObjectStore(),
        mask=FakeMask(),
        embedder=FakeEmbedder(),
        chunks=FakeChunkStore(),
        jobs=FakeJobStore(),
        audit=FakeAudit(),
        registry=default_registry(),
    )
