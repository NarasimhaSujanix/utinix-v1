"""Composition root for the api deployable: wires adapters to ports, holds no logic."""

from __future__ import annotations

from fastapi import APIRouter, FastAPI

from utinix import __version__
from utinix.api.ingestion import build_router as build_ingestion_router
from utinix.api.wiring import build_ingestion_deps
from utinix.lens.api import IngestionDeps

health = APIRouter()


@health.get("/api/v1/healthz", operation_id="getHealth")
async def get_health() -> dict[str, str]:
    """Liveness probe. Readiness (model warm-up, DB) arrives with the Bedrock charts."""
    return {"status": "ok", "version": __version__}


@health.get("/admin/v1/healthz", operation_id="getAdminHealth")
async def get_admin_health() -> dict[str, str]:
    """Liveness probe for the admin API surface."""
    return {"status": "ok", "version": __version__}


def create_app(ingestion_deps: IngestionDeps | None = None) -> FastAPI:
    """Build the API.

    `ingestion_deps` is injectable so tests and future deployments choose their own adapters;
    omitted, the defaults in `wiring` are used.
    """
    app = FastAPI(
        title="Utinix AI",
        version=__version__,
        # contracts/openapi/*.yaml is the source of truth; FastAPI does not publish its own.
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
    )
    app.include_router(health)
    app.include_router(build_ingestion_router(ingestion_deps or build_ingestion_deps()))
    return app


def main() -> None:
    import uvicorn  # noqa: PLC0415 - only needed when run as a script

    uvicorn.run(create_app(), host="127.0.0.1", port=8000)
