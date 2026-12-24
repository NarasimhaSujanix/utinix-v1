# Architecture decision records

Short MADR-style records: context, decision, alternatives, the **switch trigger**, and the
measurement that would reverse the decision. One decision per file, `NNNN-kebab-title.md`.
Every switch away from a default in plan 03 section 3 needs an ADR.

## Index

| # | Decision | Status | Owner |
|---|---|---|---|
| [0000](0000-template.md) | Template | - | - |
| [0001](0001-monorepo-and-module-walls.md) | Monorepo, modular monolith, module walls | Accepted | leads |
| [0002](0002-licence-policy.md) | Licence policy for a resold product | Accepted (counsel review pending) | leads |
| [0003](0003-local-processes-before-k3s.md) | Local processes before k3s on Spark A | Accepted (this phase) | Bedrock (Lourdu Raju) |
| [0004](0004-reason-model-and-memory-budget.md) | Reason model and memory budget | Accepted | Cortex + Forge (Lourdu Raju) |
| 0005 | bge-m3 vs Qwen3-Embedding | Due P0 | Lens (Narashimha) + Vault (Indra) |
| [0006](0006-retrieval-function-and-fail-closed-rules.md) | Retrieval function and fail-closed rules | Proposed | Vault (Indra) |
| [0007](0007-masking-at-ingress-no-unmask.md) | Masking at ingress with no unmask | Proposed | Shield + Proof (Kartick) |
| 0008 | Gate numbers and one config value | Due P0 | Shield + Proof (Kartick) |
| 0009 | Judge model (different family, pinned by hash) | Due P0 | Shield + Proof (Kartick) |
| [0010](0010-langfuse-off-the-serving-box.md) | Langfuse off the serving box, and not before masking | Accepted | Pulse (Lourdu Raju, Indra) |
| 0011 | Identity: Keycloak, OIDC + PKCE, BFF session cookie | Due P0 | Keystone (Rajesh) |
| [0011](0011-keycloak-oidc-pkce-bff-session.md) | Keycloak, OIDC code + PKCE, server-side BFF session | Proposed | Keystone (Rajesh) |
| [0012](0012-conduit-in-process-gateway.md) | Conduit as an in-process module (no LiteLLM) | Proposed | Conduit (Dasharatha) |
| [0013](0013-databases-schemas-and-roles.md) | Databases, schemas and roles | Proposed | Vault (Indra) |
| [0014](0014-object-storage-for-files-and-artifacts.md) | Object storage for uploaded files and artifacts | Proposed | Vault (Indra) + Bedrock |
| [0015](0015-sujanix-fleet-console.md) | Sujanix fleet console (super-admin portal) | Proposed (new scope) | Pulse (Lourdu Raju, Indra) |
| [0016](0016-vllm-for-all-servers.md) | vLLM 0.33 for all three model servers | Accepted | Cortex + Forge (Lourdu Raju) |
| [0017](0017-pulse-stack-versions.md) | Pulse stack: Tempo 2.10 and the local Compose stack | Accepted | Pulse (Lourdu Raju, Indra) |
| [0018](0018-weave-event-contract.md) | Weave event contract: 12-event SSE union, buffer-then-commit citations | Accepted | Weave (Madhan) |
| [0020](0020-indic-first-small-guard-models.md) | Small, Indic-first guard models for Shield | Proposed | Shield + Proof (Kartick) |
| [0021](0021-general-chat-without-refusal.md) | General chat is answered, not refused | Accepted | Weave (Madhan) |
| [0022](0022-standalone-follow-up-questions.md) | Follow-ups are made standalone before routing and retrieval | Accepted | Weave (Madhan) |
| [0026](0026-docling-parser-licences.md) | Docling parser stack: licences, pinned weights, one importer | Proposed (counsel review pending) | Lens (Narasimha) |
| [0027](0027-held-ingestions.md) | Held ingestions: a draft version an owner accepts or rejects | Proposed | Lens (Narasimha) + Vault (Indra) |
