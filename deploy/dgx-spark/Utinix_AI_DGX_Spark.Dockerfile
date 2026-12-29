# syntax=docker/dockerfile:1
# Utinix AI for one NVIDIA DGX Spark (arm64), and for a Windows or Linux PC (x86-64) to test on.
# One file, three images; compose.yaml builds and runs them:
#
#   app   the API, the Lens worker (every parser), the upload scanner and the database set-up
#   ocr   the OCR service: handwriting, scans and tables. ONNX Runtime, no Paddle
#   web   the Employee and Admin apps, and the only way in to the API
#
#   docker build -f deploy/dgx-spark/Utinix_AI_DGX_Spark.Dockerfile --target app -t utinix_ai_dgx_spark:app .
#
# Build from the repository root; the .dockerignore beside this file lets in only what is copied
# below. No secret, no document and no model weight is ever inside an image.

# ------------------------------------------------------------------------------ the web apps
# The output is plain files, so it is built on the machine's own platform, not under emulation.
FROM --platform=$BUILDPLATFORM node:22-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e AS web-build
RUN npm install --global pnpm@12.29.0
WORKDIR /src/web
COPY web/package.json web/pnpm-lock.yaml web/pnpm-workspace.yaml web/tsconfig.base.json ./
COPY web/chat/package.json chat/
COPY web/admin/package.json admin/
COPY web/shared/package.json shared/
COPY web/design/package.json design/
RUN --mount=type=cache,target=/pnpm-store \
    pnpm install --frozen-lockfile --store-dir=/pnpm-store
COPY web ./
COPY contracts /src/contracts
# DEMO=1 (compose.demo.yaml) shows every section, with sample data where no backend exists yet.
ARG DEMO=0
RUN if [ "$DEMO" = 1 ]; then \
      export VITE_API_MOCKS=true VITE_FEATURE_MOCK=1 VITE_REAL_CHAT=1 VITE_HIDE_OWN_MODEL=1; \
    fi \
 && pnpm --filter @utinix/chat build && pnpm --filter @utinix/admin build \
 && find chat/dist admin/dist -name '*.map' -delete

FROM caddy:2-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0 AS web
# The capability on the binary (ports under 1024) stops it starting with no-new-privileges.
RUN cp /usr/bin/caddy /tmp/caddy && mv /tmp/caddy /usr/bin/caddy
COPY deploy/dgx-spark/Caddyfile /etc/caddy/Caddyfile
COPY --from=web-build /src/web/chat/dist /srv/chat
COPY --from=web-build /src/web/admin/dist /srv/admin
ENV XDG_DATA_HOME=/tmp XDG_CONFIG_HOME=/tmp
USER 10001:10001
CMD ["caddy", "run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"]

# --------------------------------------------------------------------------- the OCR service
FROM ghcr.io/astral-sh/uv:0.13.8@sha256:5cc1805e2426484abca4ad46ea783bab281fdb225fd82d8ce6d66a81254bac85 AS uv

FROM python:3.12-slim-trixie@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76 AS ocr
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgl1 libglib2.0-0t64 libgomp1 \
 && rm -rf /var/lib/apt/lists/*
COPY deploy/dgx-spark/ocr-requirements.txt /tmp/requirements.txt
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv --mount=type=cache,target=/root/.cache/uv \
    UV_LINK_MODE=copy uv pip install --system --require-hashes -r /tmp/requirements.txt \
 && rm /tmp/requirements.txt
COPY --chmod=555 deploy/lens/ocr/service.py /app/service.py
ENV HOME=/tmp PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True OCR_ENGINE=onnxruntime OCR_DEVICE=cpu
USER 10001:10001
WORKDIR /tmp
EXPOSE 8119
HEALTHCHECK --interval=15s --timeout=5s --start-period=120s --retries=3 \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8119/healthz', timeout=4)"]
ENTRYPOINT ["python", "/app/service.py"]

# ------------------------------------------------------------------------ the API and workers
FROM python:3.13-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS app-build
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

FROM python:3.13-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS app
# A new named volume takes the owner of the folder it is mounted on.
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin utinix \
 && install -d -o utinix -g utinix -m 700 /objects /state /secrets \
 && install -d -o utinix -g utinix -m 755 /db-secret
COPY --from=app-build /venv /venv
COPY backend/alembic.ini /app/backend/alembic.ini
COPY backend/migrations /app/backend/migrations
COPY deploy/cortex/catalogue.yaml /etc/utinix/catalogue.yaml
COPY --chmod=555 deploy/dgx-spark/stack.py /app/stack.py
# HOME is on the temporary file system: the root one is mounted read-only.
ENV PATH=/venv/bin:/usr/local/bin:/usr/bin:/bin HOME=/tmp PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
    UTINIX_OBJECT_ROOT=/objects UTINIX_CORTEX_CATALOGUE=/etc/utinix/catalogue.yaml
USER 10001:10001
WORKDIR /tmp
ENTRYPOINT ["python", "/app/stack.py"]
