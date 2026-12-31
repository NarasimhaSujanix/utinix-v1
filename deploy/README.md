# deploy/ (Bedrock)

**This phase (P0, local):** everything runs as local processes on Spark A (192.168.0.127); there
is no k3s, Flux or signed bundle yet. See [ADR 0003](../docs/adr/0003-local-processes-before-k3s.md).
What exists today:

| Path | What | Owner |
|---|---|---|
| `cortex/` | Model catalogue, memory budget, `run-local.sh` for the vLLM servers ([README](cortex/README.md)) | Cortex + Forge |
| `keystone/` | Keycloak theme for the sign-in pages (`themes/utinix`); `utinix keystone up` mounts it | Keystone |
| `dgx-spark/` | `Utinix_AI_DGX_Spark`: the apps, API, database, workers and OCR in containers, for a DGX Spark or a PC ([README](dgx-spark/README.md)). Tested on Spark A, not running there; OCR is on the budget sheet as `lens_ocr` | Lens + Bedrock |
| `lens/` | Docker Compose stack for OCR (vLLM + the OCR service), the Lens worker image, pinned weights ([README](lens/README.md)). Off by default; OCR is on the budget sheet as `lens_ocr` (17 GiB, GPU fraction 0.08), and this stack's own default fraction is 0.70, for a 16 GB card | Lens |
| `pulse/` | Docker Compose stack: OTel Collector (NO_CONTENT), Prometheus, Alertmanager, Loki, Tempo, Grafana, node-exporter ([README](pulse/README.md)) | Pulse |

Later (P0 pilot / when Spark B is in use), one signed OCI bundle reaches every target and only the
overlay changes. These folders are planned and do not exist yet:

| Path | What | Owner |
|---|---|---|
| `charts/` | Helm charts per deployable: `api`, `worker`, stateful services (models are rendered by `make forge-render`) | Bedrock |
| `flux/` | Flux `OCIRepository` + Kustomizations per environment (cosign verification on) | Bedrock |
| `overlays/` | `single-box` (P0–P2), `k8s-ha` (P3), `airgap` (P4), `sovereign` (P5) | Bedrock |
| `zarf/` | Air-gap package definition (Hauler as fallback) | Bedrock |
| `policies/` | Kyverno `verifyImages`, NetworkPolicy default-deny + OT-range deny, Pod Security | Bedrock + Shield |

Rules now: model weights pinned by revision; every model server checked against the memory
budget (`make forge-check`); services bind to 127.0.0.1 except Grafana (read-only on the office
network); no secrets in git. Rules later, with k3s: images pinned by digest, never by tag; every
pod has a memory limit; secrets are SOPS + age encrypted in git; nothing is applied by hand -
merges to `main` publish, Flux applies.

## Bedrock onboarding

Owner: **Lourdu Raju** · Team: `@SujanixPvtLtd/bedrock` · Also owns `.github/`, `Makefile`, `backend/src/utinix/config/`

Bedrock is the platform everyone else stands on: CI and the `make` targets now; later k3s on the
Sparks, Flux, the signed bundle, secrets and backups. Its end goal is that a merge to `main` reaches
staging with no human `kubectl`.

### This phase (P0, local)

- One machine: Spark A runs models (`make forge-up`), API (`make dev-api`), Pulse (`make pulse-up`),
  dev and benchmarks. Spark B is not in use yet.
- CI on GitHub-hosted arm64 runners (`ubuntu-24.04-arm`); see `docs/runbooks/repo-settings.md`
- NTP to NIC/NPL and 180-day log retention in India with Pulse (I-11; `deploy/pulse/`)

### P0 scope, later (P0 pilot / when Spark B is in use)

- k3s single-node per Spark; Spark A production, Spark B staging + CI runner + eval judge + Langfuse
- Signed OCI bundle (cosign) published on merge; Flux `OCIRepository` with verification; Kyverno `verifyImages`
- `single-box` overlay; every pod with a memory limit; deploy check against the Cortex budget sheet (≥30 GiB free)
- NetworkPolicy default-deny plus an OT-range deny (I-7); Pod Security restricted
- SOPS + age secrets; CNPG backups with a restore drill that re-runs the leak suite
- Self-hosted runner on Spark B (`spark-b` label; see `docs/runbooks/repo-settings.md`)

### P0 build order (WS5, for the k3s move)

| Day | Build |
|---|---|
| 1 | Runner on Spark B; k3s on Spark B; plan the old Verity Compose stack's retirement on Spark A |
| 2–3 | `charts/api`, `charts/worker`; CNPG + pgvector; Keycloak Operator (with Rajesh) |
| 4 | Bundle build + cosign signing in CI; Flux on Spark B; Kyverno verify |
| 5 | NetworkPolicies; move the Pulse stack onto k3s |
| 6–7 | SOPS secrets; backups; restore drill |
| 8–10 | Spark A cutover behind the gate; runbooks for deploy, rollback, restore |

### Done for P0

This phase: `make forge-up` and `make pulse-up` bring the stack up on Spark A from a clean boot,
and Spark A keeps ≥30 GiB free with every model running. Before the pilot (ADR 0003 switch
trigger): a merge to `main` reaches staging through the signed bundle with no manual step; a
tampered image is refused; the restore drill passes the leak suite.

### First tasks

1. Switch the `backend` and `web` CI jobs to `ubuntu-24.04-arm` so `ci-ok` can go green without a
   self-hosted runner.
2. ADR for k3s + Flux + signed OCI bundle, single-box overlay for P0–P2, before the pilot
   (ADR 0003 records the local-process phase).
3. Create the planned `deploy/` subfolders above as each first file lands (git does not keep empty folders).
