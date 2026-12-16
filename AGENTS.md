# AGENTS.md - rules for everyone writing code here, human or AI

Keep this file under 200 lines. Rules that matter are enforced by CI and hooks; this file
explains them. Directory-specific rules live in `backend/AGENTS.md` and `web/AGENTS.md`.

## The plan is the spec

- Product scope, phases and feature IDs: `docs/plans/03-utility-implementation-plan.pdf`.
- Architecture rationale: `docs/plans/01-production-plan.pdf`. Tool trade-offs: `02-layer-tool-options.pdf`.
- Decisions that change the plan are ADRs in `docs/adr/`. Do not silently diverge.
- Build only features in the current phase. Anything else is hidden behind a capability flag,
  never shown as a demo toast.

## Workflow

1. One issue = one feature ID = one spec (acceptance criteria + the files you will touch).
2. Branch `<type>/<feature-id>-<slug>`, e.g. `feat/CH-32-grounded-citations`. Lives at most 2 days.
3. One small PR: at most 400 changed lines excluding generated files and fixtures.
   Bigger needs the `size/large-ok` label from a lead.
4. PR title is a Conventional Commit: `feat(weave): quote verifier for CH-32`.
   Scopes are layer names: `converse-chat`, `converse-admin`, `weave`, `lens`, `vault`, `cortex`,
   `forge`, `conduit`, `keystone`, `shield`, `proof`, `pulse`, `bedrock`, `relay`, `contracts`,
   `repo`, `docs`.
5. `make ci` must pass locally before you push. CI re-runs it; merges need green.
6. Review: a code owner who is not the author. AI agents never approve their own PR, and the
   person who asked an agent for a change cannot be its approver.

> **This phase (P0, local):** CI runs on GitHub-hosted arm64 runners (`ubuntu-24.04-arm`); the
> self-hosted runner returns when Spark B is in use. Once the lead approves the phase plan, layer
> owners may land work as squash-merged PRs with admin bypass. Rules 3-6 stay the default.

## Module walls (backend)

The backend is one package, `utinix`, with one subpackage per layer. `import-linter` fails CI when
a wall is crossed. Layers may import downward only:

```
interfaces   api
application  weave | agents | conduit | proof_runtime | notify
domain       shield : lens : relay : cortex : keystone : policy : audit
foundation   vault : pulse : config : contracts
```

- `shield`, `lens`, `relay`, `cortex`, `keystone` never import each other; they talk via `ports.py` Protocols.
- Only `cortex` and `relay` import `httpx` (contract `httpx-only-cortex-relay`).
- Only `pulse` imports `opentelemetry`/`prometheus_client` (contract `telemetry-only-pulse`);
  other layers log, trace and count through `utinix.pulse`.
- Only `vault` imports `sqlalchemy`/`psycopg` (wall added when Vault adds the driver).
- Nothing outside `vault` imports `utinix.vault.internal`.
- Every port has a fake next to it (`fakes.py`). Unit tests use fakes, never a network or database.

## Contracts first

- `contracts/` is the source of truth. Edit the contract, regenerate, then implement.
- Never hand-write the TypeScript API client or the generated Pydantic models.
- A breaking change to OpenAPI or the SSE schema needs the `breaking` label and an ADR.

## Invariants

Each has an automated test; a failing invariant test blocks merge in every phase.

| ID | Invariant |
|---|---|
| I-1 | Never log user text, names, emails or token contents. Telemetry uses OTel NO_CONTENT. |
| I-2 | Identity comes only from the verified session (`keystone`), never from a request body or query. |
| I-3 | No tokens, HR data or consumer data in `localStorage`/`sessionStorage`. BFF cookie only. |
| I-4 | Every policy or regulation answer cites a verified quote; otherwise it is a typed refusal. |
| I-5 | Permissions are enforced in the retrieval SQL, never by the model. Fail closed. |
| I-6 | Aadhaar, phone and consumer numbers are masked at ingress; there is no unmask path. |
| I-7 | Nothing touches OT/SCADA or smart-meter disconnect. No such tool may exist. |
| I-8 | Write actions run only after an approved ActionRequest; approver is never the requester. |
| I-9 | Policy values change only through an approved four-eyes ChangeRequest. |
| I-10 | Share-link tokens carry at least 128 bits of entropy and are stored hashed. |
| I-11 | CERT-In: 6 h incident clock, 180-day logs in India, NTP to NIC/NPL. |

## Banned patterns (lint-enforced where possible)

- `except Exception: pass`, bare `except`, or any catch that swallows an error (ruff BLE001, S110).
- `# type: ignore` / `# pyright: ignore` without a reason in the same comment.
- `print`, logging of request bodies, `requests` (use `httpx` inside the allowed modules).
- Tests that mock the database for retrieval logic. Integration tests use Testcontainers only;
  the test session aborts if `DATABASE_URL` is set.
- New dependencies without a licence check (see the licence policy in `docs/adr/0002-licence-policy.md`).
- Rendering model-supplied HTML in the UI.
- Writing `.env` files, secrets or migrations without an explicit request from a human owner.

## Definition of done

1. Acceptance criteria from the catalogue pass as automated tests.
2. Contracts updated and clients regenerated.
3. Linked do-not-replicate (DNR) items have regression tests.
4. No invariant regresses; the Proof gate passes if the answer path changed.
5. axe: zero serious violations on affected routes; keyboard paths work.
6. Logs, traces and metrics exist without content.
7. Runbook entry if operable; ADR if a decision was made.
8. Deployed to staging through the signed bundle and working there.
   *This phase (P0, local):* no staging or bundle yet; running on Spark A via the `make` targets
   is enough. See [ADR 0003](docs/adr/0003-local-processes-before-k3s.md).
9. Feature flag removed, or recorded with an owner and an expiry.

## Where things run

- **Spark A** (192.168.0.127): production serving only. Never CI, never experiments.
- **Spark B** (192.168.0.32): staging, eval judge, Langfuse, CI runner, batch OCR.
- Every Spark keeps at least 30 GiB of memory free. Never add a model without the budget sheet.

> **This phase (P0, local):** one machine. Spark A runs everything: models, API, Pulse, dev and
> benchmarks, as local processes (no k3s). Spark B is not in use yet. The "production only"
> rule for Spark A returns when Spark B is in use. See
> [ADR 0003](docs/adr/0003-local-processes-before-k3s.md).
