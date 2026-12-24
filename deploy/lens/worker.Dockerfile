# syntax=docker/dockerfile:1
# The Lens worker (utinix-lens-worker) with every parser. Build from the repository root:
#
#   docker build -f deploy/lens/worker.Dockerfile -t utinix-lens-worker .
#
# Works on x86-64 and arm64. Nothing secret and no weights are inside; worker.Dockerfile.dockerignore
# lets in only the files named below.
FROM ghcr.io/astral-sh/uv:0.13.8@sha256:5cc1805e2426484abca4ad46ea783bab281fdb225fd82d8ce6d66a81254bac85 AS uv

FROM python:3.13-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/venv
WORKDIR /src/backend
# The dependencies first, on their own layer: they change far less often than the code.
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --extra parsers --no-install-project
COPY backend/AGENTS.md ./
COPY backend/src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --extra parsers --no-editable

FROM python:3.13-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin utinix \
 && install -d -o utinix -g utinix /objects
COPY --from=build /venv /venv
COPY deploy/cortex/catalogue.yaml /etc/utinix/catalogue.yaml
# HOME is on the temporary file system: the root one is mounted read-only.
ENV PATH=/venv/bin:/usr/local/bin:/usr/bin:/bin HOME=/tmp PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
    UTINIX_OBJECT_ROOT=/objects UTINIX_CORTEX_CATALOGUE=/etc/utinix/catalogue.yaml
USER 10001:10001
WORKDIR /tmp
ENTRYPOINT ["utinix-lens-worker"]
