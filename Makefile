# One entry point for humans, agents and CI. CI runs exactly these targets, so a CI outage
# never means merging unchecked code: `make ci` passes locally first.

SHELL := /usr/bin/env bash
.SHELLFLAGS := -euo pipefail -c
.DEFAULT_GOAL := help

BACKEND := backend
WEB     := web
UV      := uv --directory $(BACKEND)
PNPM    := pnpm --dir $(WEB)

# pnpm not on PATH (CI has it there): use the newest pnpm corepack has unpacked, the same lookup
# as `cli/utinix`, or UTINIX_PNPM=/path/to/pnpm/<version>/bin/pnpm.mjs. Its folder goes first on
# PATH, so the `pnpm -r` in web/package.json finds it too, with Node 22 from ~/.local/node22 when
# that exists. Neither found: run `corepack prepare pnpm@12.29.0` (or `corepack enable`).
ifeq ($(shell command -v pnpm),)
UTINIX_PNPM ?= $(shell ls -d $(HOME)/.cache/node/corepack/v1/pnpm/*/bin/pnpm.mjs 2>/dev/null \
                 | sort -V | tail -1)
ifneq ($(UTINIX_PNPM),)
export PATH := $(abspath $(dir $(UTINIX_PNPM))..):$(if $(wildcard $(HOME)/.local/node22/bin/node),$(HOME)/.local/node22/bin:)$(PATH)
endif
endif

.PHONY: help
help: ## List targets
	@awk 'BEGIN {FS = ":.*##"} /^[a-zA-Z_-]+:.*##/ {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

# ------------------------------------------------------------------ setup
# The backend venv gets the `parsers` extra (Docling, ADR 0031), as the CI job does: pyright
# strict cannot resolve the Docling imports without it, so a lighter venv fails `make ci`.
# It adds about 1.3 GiB.
.PHONY: setup
setup: ## Install backend venv (with the parsers extra, as CI), web deps and git hooks
	$(UV) sync --locked --extra parsers
	$(PNPM) install --frozen-lockfile
	uvx pre-commit install --hook-type pre-commit --hook-type commit-msg

# ------------------------------------------------------------------ the PR pipeline
.PHONY: ci
ci: lint typecheck walls test forge-check web-ci ## Full PR pipeline (what the runner enforces)

.PHONY: lint
lint: ## ruff lint + format check
	$(UV) run ruff check .
	$(UV) run ruff format --check .

.PHONY: typecheck
typecheck: ## pyright strict
	$(UV) run pyright

.PHONY: walls
walls: ## import-linter module walls
	$(UV) run lint-imports

.PHONY: test
test: ## Unit + contract tests (no network, no database)
	$(UV) run pytest -m "not integration and not leak"

.PHONY: test-integration
test-integration: ## Integration tests on Testcontainers (needs Docker)
	$(UV) run pytest -m integration

.PHONY: leak
leak: ## Cross-group permission leak suite (gate: zero leaks)
	$(UV) run pytest -m leak

.PHONY: web-ci
web-ci: ## Web typecheck, lint, unit tests and build
	$(PNPM) typecheck
	$(PNPM) lint
	$(PNPM) test
	$(PNPM) build

.PHONY: web-e2e
web-e2e: ## Chat app in a browser, mock mode: I-3 storage check and axe (needs Playwright's Chromium)
	$(PNPM) e2e

# ------------------------------------------------------------------ forge (model servers)
CATALOGUE := deploy/cortex/catalogue.yaml

.PHONY: forge-up
forge-up: ## Start the model servers as local vLLM processes, one at a time (127.0.0.1:18000-18002)
	deploy/cortex/run-local.sh start

.PHONY: forge-down
forge-down: ## Stop the model servers and wait until their memory is free
	deploy/cortex/run-local.sh stop

.PHONY: forge-status
forge-status: ## Model server pids, health and free memory
	deploy/cortex/run-local.sh status

.PHONY: forge-check
forge-check: ## Validate the model catalogue and the single-Spark memory budget
	$(UV) run python -m utinix.cortex.budget ../$(CATALOGUE)

.PHONY: forge-render
forge-render: ## Render Forge k3s manifests from the catalogue (for later: ADR 0003)
	@$(UV) run python -m utinix.cortex.manifests ../$(CATALOGUE)

.PHONY: forge-smoke
forge-smoke: ## Smoke + latency check against running model servers; reports to Pulse if it is up
	UTINIX_METRICS_PORT=19465 UTINIX_OTLP_ENDPOINT=http://127.0.0.1:14318 \
	  $(UV) run python -m utinix.cortex.bench ../$(CATALOGUE)

# ------------------------------------------------------------------ lens (Docling weights)
# ADR 0031: the weights are fetched here, once, and checked against pinned checksums. Docling
# runs with HF_HUB_OFFLINE=1 and never downloads at runtime. Weights never enter the repo.
export UTINIX_DOCLING_ARTIFACTS ?= $(HOME)/.cache/utinix/docling
DOCLING_DIR  := $(abspath $(UTINIX_DOCLING_ARTIFACTS))
DOCLING_SUMS := $(CURDIR)/deploy/lens/docling-weights.sha256

.PHONY: docling-weights
docling-weights: ## Fetch Docling layout + TableFormer weights; fail on any checksum mismatch
	mkdir -p "$(DOCLING_DIR)"
	@if (cd "$(DOCLING_DIR)" && sha256sum --check --strict --quiet "$(DOCLING_SUMS)") \
	  >/dev/null 2>&1; then echo "docling weights: present and verified in $(DOCLING_DIR)"; \
	else grep '^# repo ' "$(DOCLING_SUMS)" | while read -r _ _ repo _ rev _; do \
	  HF_HUB_DISABLE_TELEMETRY=1 $(UV) run --extra parsers hf download "$$repo" \
	    --revision "$$rev" --local-dir "$(DOCLING_DIR)/$${repo/\//--}" </dev/null; done; fi
	cd "$(DOCLING_DIR)" && sha256sum --check --strict "$(DOCLING_SUMS)"

# ------------------------------------------------------------------ pulse (observability)
export UTINIX_LOG_DIR   ?= $(HOME)/.local/state/utinix/logs
export UTINIX_STATE_DIR ?= $(HOME)/.local/state/utinix/pulse
# Grafana is read-only for the office LAN (no login to view); the firewall limits who reaches it.
export UTINIX_GRAFANA_ADDR ?= 0.0.0.0
export UTINIX_GRAFANA_URL  ?= http://$(shell hostname -I | awk '{print $$1}'):13000
# Alert email: settings and the SMTP password stay on this machine, never in the repo.
export UTINIX_ALERTING_ENV       ?= $(HOME)/.config/utinix/alerting.env
export UTINIX_SMTP_PASSWORD_FILE ?= $(HOME)/.config/utinix/smtp-password
export UTINIX_ALERTMANAGER_DIR   := $(UTINIX_STATE_DIR)/alertmanager-config
export UTINIX_SMTP_PASSWORD_MOUNT := $(if $(wildcard $(UTINIX_SMTP_PASSWORD_FILE)),$(UTINIX_SMTP_PASSWORD_FILE),/dev/null)
PULSE    := docker compose -f deploy/pulse/compose.yaml
DOCKER1  := docker run --rm
PROMTOOL := $(DOCKER1) --entrypoint promtool --volume $(CURDIR)/deploy/pulse/prometheus:/p:ro \
            --workdir /p/tests prom/prometheus:v3.17.0
OTELCOL  := $(DOCKER1) --volume $(CURDIR)/deploy/pulse/otelcol.yaml:/c.yaml:ro \
            otel/opentelemetry-collector-contrib:0.167.0
AMTOOL   := $(DOCKER1) --entrypoint amtool --volume
AM_IMAGE := prom/alertmanager:v0.35.1 check-config /a/alertmanager.yml

.PHONY: pulse-check
pulse-check: ## Validate Prometheus config, alert rules (unit-tested) and the collector config
	$(PROMTOOL) check config /p/prometheus.yml
	$(PROMTOOL) check rules /p/rules/utinix.yml
	$(PROMTOOL) test rules utinix_test.yml
	$(OTELCOL) validate --config=/c.yaml
	$(AMTOOL) $(CURDIR)/deploy/pulse/alertmanager:/a:ro $(AM_IMAGE)
	$(UV) run python -m utinix.pulse.alerting --example $(CURDIR)/deploy/pulse/alertmanager \
	  $(UTINIX_STATE_DIR)/alertmanager-example
	$(AMTOOL) $(UTINIX_STATE_DIR)/alertmanager-example:/a:ro $(AM_IMAGE)

.PHONY: pulse-up
pulse-up: pulse-alerting ## Start the Pulse stack; Grafana read-only for the office on port 13000
	mkdir -p $(UTINIX_LOG_DIR) $(UTINIX_STATE_DIR)/otelcol $(UTINIX_STATE_DIR)/alertmanager \
	  $(UTINIX_STATE_DIR)/textfile
	UTINIX_UID=$$(id -u) UTINIX_GID=$$(id -g) $(PULSE) up -d --wait
	@curl -sf -X POST 127.0.0.1:19093/-/reload >/dev/null || { echo "alertmanager reload failed" >&2; exit 1; }

.PHONY: pulse-alerting
pulse-alerting: ## Render Alertmanager's config: email if ~/.config/utinix/alerting.env exists
	$(UV) run python -m utinix.pulse.alerting $(CURDIR)/deploy/pulse/alertmanager \
	  $(UTINIX_ALERTING_ENV) $(UTINIX_ALERTMANAGER_DIR)

SYSTEMD_USER := $(HOME)/.config/systemd/user
.PHONY: pulse-audit-backup
pulse-audit-backup: ## Install and start the hourly audit copy (systemd user timer) for this checkout
	mkdir -p $(SYSTEMD_USER) $(UTINIX_STATE_DIR)/textfile
	sed -e 's|@UTINIX_CHECKOUT@|$(subst %,%%,$(CURDIR))|' \
	  -e 's|@UTINIX_STATE_DIR@|$(subst %,%%,$(UTINIX_STATE_DIR))|' \
	  deploy/pulse/systemd/utinix-audit-backup.service > $(SYSTEMD_USER)/utinix-audit-backup.service
	cp deploy/pulse/systemd/utinix-audit-backup.timer $(SYSTEMD_USER)/
	@# Arms AuditBackupNeverCopied: no checked copy within 3 hours from now raises an alert.
	echo "utinix_audit_backup_installed_timestamp_seconds $$(date +%s)" \
	  > $(UTINIX_STATE_DIR)/textfile/utinix_audit_backup_installed.prom
	systemctl --user daemon-reload && systemctl --user enable --now utinix-audit-backup.timer

.PHONY: pulse-alert-test
pulse-alert-test: ## Send a test alert through Alertmanager (an email, if email is set up)
	@curl -sf -X POST -H 'Content-Type: application/json' 127.0.0.1:19093/api/v2/alerts -d \
	  '[{"labels":{"alertname":"PulseTestAlert","severity":"warning"},"annotations":{"summary":"Test alert from make pulse-alert-test. No action needed.","runbook":"deploy/pulse/README.md#alert-email"},"endsAt":"'$$(date -u -d '+5 min' +%Y-%m-%dT%H:%M:%SZ)'"}]' \
	  && echo "test alert sent; email (if set up) arrives after the 30 s group wait"

.PHONY: pulse-down
pulse-down: ## Stop the Pulse stack (data volumes are kept)
	$(PULSE) down

.PHONY: pulse-status
pulse-status: ## Container state and Prometheus target health
	$(PULSE) ps
	@curl -s 127.0.0.1:19090/api/v1/targets | $(UV) run python -m utinix.pulse.targets

# ------------------------------------------------------------------ fixes and dev
.PHONY: fmt
fmt: ## Auto-format and auto-fix
	$(UV) run ruff check --fix .
	$(UV) run ruff format .

.PHONY: dev-api
dev-api: ## Run the API on :8000 with Pulse (metrics on 127.0.0.1:19464, traces to the collector)
	UTINIX_METRICS_PORT=19464 UTINIX_OTLP_ENDPOINT=http://127.0.0.1:14318 $(UV) run utinix-api

.PHONY: mock-api
mock-api: ## Prism mock of the chat contract on :4010 for web work before endpoints land
	npx --yes @stoplight/prism-cli mock contracts/openapi/chat.yaml --port 4010

# ------------------------------------------------------------------ eval (Proof)
# recall@20 of the golden retrieval cases, through the real ingest + search + rerank path on a
# throwaway Postgres. Needs Docker and the two Forge models of deploy/cortex/catalogue.yaml
# (start them with `make forge-up`). Not a CI gate: ADR 0038 records it as a before/after on
# every retrieval change. Baseline: docs/lens/retrieval-recall.md. Pass extra args with
# ARGS="--out ../narasimha/recall --documents ../fixtures/pdf".
.PHONY: eval-retrieval
eval-retrieval: ## recall@20 of the golden cases; needs Docker and `make forge-up`; ARGS=...
	UTINIX_CORTEX_URL_EMBED=http://127.0.0.1:18001 \
	UTINIX_CORTEX_URL_RERANK=http://127.0.0.1:18002 \
	  $(UV) run python scripts/retrieval_recall.py $(ARGS)

# ------------------------------------------------------------------ added by owners as layers land
# contracts   (Weave)        regenerate TS client and Pydantic models; fail on drift
# eval        (Shield+Proof) Proof gate on recorded responses
# bundle      (Bedrock)      multi-arch images, SBOM, cosign signatures, OCI bundle
