# 0002. Licence policy for a resold product

- Status: Accepted (counsel review pending for items marked "counsel")
- Date: 2026-12-15 (amended 2026-12-24 by [0027](0027-conduit-gateway-on-litellm.md): LiteLLM)
- Owner: leads
- Reviewers: all layer teams

## Context

Utinix is sold to utilities and installed on their premises, so every component's licence travels
with it. Plan 02 lists the red flags per layer; plan 03 section 3 sets the policy below.

## Decision

1. No non-commercial licences (e.g. CC BY-NC weights), nothing archived, nothing that phones home.
2. Copyleft (AGPL, GPL) only for **unmodified, separately deployed** services (e.g. Grafana, Loki).
3. Source-available licences (ELv2, BSL, SSPL) are excluded from anything we ship.
4. Model weights under Llama, NVIDIA, OpenMDW or Gemma terms need counsel sign-off before the
   first customer contract (Prompt Guard 2 before P1 enforcement).
5. Every new dependency's licence is stated in the PR that adds it. CI will add a licence scan.

## Alternatives considered

| Option | Why not |
|---|---|
| OSI-permissive only | Excludes the Grafana stack and several best-in-class models with no equal substitute |
| Case by case | Inconsistent; surprises at contract time |

## Switch trigger

Counsel rules against an accepted class, or a customer contract forbids one.

## Consequences

Excluded by default: Open WebUI, LobeHub, Dify, Airbyte, Phoenix, jina v3/v4, MinerU,
Marker/Surya weights, PyMuPDF (unless licensed), HashiCorp Vault, immudb.

**Exception: LiteLLM** ([0027](0027-conduit-gateway-on-litellm.md), 2026-12-24, MD and leads). It
was excluded after two 2026 supply-chain compromises. It is now allowed only as its official Docker
image, run as a proxy, and only under these conditions:
- never imported into our code (import-linter `no-litellm-import`, which covers `utinix_server`
  too);
- MIT parts only: no `LITELLM_LICENSE` and no `enterprise/` features;
- the image is mirrored into our registry, pinned by digest, and scanned (vulnerabilities and
  licence) on every bump, with a named CVE owner;
- egress is blocked, telemetry is off, and no prompt content is logged.
