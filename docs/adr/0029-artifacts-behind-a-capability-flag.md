# ADR 0029 — Artifacts: Document and Code, stored by Vault, behind a capability flag

Status: Proposed
Date: 2026-12-24
Owners: Vault (store), Weave (generation), Converse chat (screens); lead sign-off needed
Plan: **03 AR-01..05, AR-02** (P1). This ADR pulls them into P0 *behind a capability flag*,
which AGENTS.md allows ("anything else is hidden behind a capability flag").
Invariants touched: **I-1, I-2, I-4, I-5, I-6, MR-37**.

## Context

Converse already has every artifact screen, on the mock API only: the gallery
(`ArtifactsPage`), the side panel (`SectionPanel` → `ArtifactsPanel`), the viewer page
(`ArtifactDetailPage`), the in-chat panel (`ArtifactPanel`), the `art` chip in an answer
(`ArtBlock`), and the publish and share dialogs. With the real backend the rail shows only
New chat and Chats (`routes/sitemap.ts`, `P0_SECTIONS`) and `PhaseGate` redirects
`/artifacts` home (DNR-06), because nothing behind them exists:

| Layer | Today |
|---|---|
| Contracts | `chat.yaml` has `/api/v1/artifacts` (list, get, versions, publish, share). No `art` block schema until this ADR. |
| Vault | No artifact table. |
| API | No artifact route. |
| Weave | Cannot make an artifact; no lane writes a document or code to keep. |

Plan 03 puts AR-01/03/04/05 and AR-02 for Document and Code in P1, other types in P2, and
says projects and artifacts ship "behind capability flags, and the quality gate takes
precedence".

## Decision

1. **Flag.** A capability `artifacts` in `GET /api/v1/capabilities` (already an open map of
   booleans, so no OpenAPI change). Off by default; on per environment by config. Converse
   shows the rail item, side panel and routes only when it is on; off, behaviour is exactly
   today's.
2. **Types.** `Document` (typed markdown: headings, paragraphs, lists, tables, the same
   inline-mark rule as ADR 0026) and `Code` (language + source text). Dashboard, Diagram, App
   and Report stay P2. **No HTML is ever stored or rendered** (MR-37); the contract's `html`
   field stays empty for these types.
3. **Store (Vault), in Postgres** *(amended 28 Dec 2026, Vault decision on #169)*. Bodies are
   a `body` column of `artifact_version`, written with the artifact in one transaction. They
   are model-written, masked text of at most 64 KiB, kept like chat message text
   (`conversation.message.text`); this is an exception to ADR 0014 for artifacts only. User
   uploads and, when they arrive, exported files stay in the object store. 0014's 90-day
   retention unless pinned still applies, run on these rows. The tables: `artifact` (id, org,
   owner, chat, message, type, title, current version, timestamps) and `artifact_version`
   (artifact, version, body, size ≤ 64 KiB checked against the body, citations, created_at,
   created_by), in the `conversation` schema. RLS: the owner only (I-5); identity from the
   verified session (I-2). Masking (I-6) depends on the type:
   - **Document:** the body goes through the same masking path as a chat answer
     (`mask_answer`, on every block field) before it is stored.
   - **Code:** never rewritten, because masking number-shaped literals (ports, UUIDs, test
     data) would corrupt the source. Shield's PII detectors run on the body instead, and a hit
     refuses the artifact (`unsafe_output`). Nothing PII-shaped is stored, and nothing is
     silently changed.
4. **Generation (Weave).** An artifact is a *body Weave already produced and checked*:
   - From the utility's documents (policy and draft lanes): the body is a block answer held to
     I-4 exactly like one shown in chat (every `[n]` verified, else regenerate once, else a
     typed refusal). Its citations are stored with the version.
   - Code: only from the general lane, and only code. "Checked" for Code means all of these,
     and nothing more (no parse or compile check in this step):
     1. Shield's output rails (`check_response`), as on any general reply;
     2. the PII detectors in decision 3; a hit refuses;
     3. no utility rule or figure in the body (ADR 0021), held by Proof cases from #536
        rather than a model judgement at run time;
     4. rendered only as text in a code block: never executed, never rendered as HTML (MR-37).
   - Weave asks Vault to store the body, *then* emits `block {type:"art", artifactId}`
     (`contracts/blocks/art.schema.json`). Nothing reaches the wire before it is stored and
     checked.
   - A user asks for one in words ("make this a document", "write the SQL"); Weave never
     makes an artifact unasked.
5. **API.** `GET /api/v1/artifacts` (mine only in step one), `GET /api/v1/artifacts/{id}`,
   `GET /api/v1/artifacts/{id}/versions`. Publish, share and comments stay mock-only: share
   needs I-10 tokens (ADR 0025's pattern) and its own ADR.
6. **Logs.** Counts, types and sizes only; never titles or bodies (I-1).

## Delivery (one small PR each)

1. This ADR and `art.schema.json` (contracts).
2. Vault: migration, port, fake, adapter, integration test. **The migration needs explicit
   approval from a human owner** (AGENTS.md).
3. API: the three read routes and the capability, behind the flag.
4. Weave: store-then-emit for Document and Code, with the I-4 regression tests.
5. Converse: rail, side panel and routes on when the capability is on; `services/api/artifacts`
   against the real routes; an end-to-end test with `VITE_REAL_CHAT`.

## Consequences

- The screens Converse built stop being mock-only for the two types that matter for P1.
- Weave's answer path does not change when the flag is off.
- Publish, share, comments, versions restore and the P2 types remain mock-only, hidden in real
  mode.

## Alternatives rejected

- **Turn the rail item on with no backend.** DNR-06 forbids demo screens.
- **Bodies in `ut-artifacts` through quarantine and the scanner (ADR 0014 as written).** Every
  artifact would wait for a malware scan of text Utinix wrote itself, which catches nothing
  and delays the artifact; the scanner would also need an owner before the artifact exists.
  The original choice in this ADR; replaced on #169.
- **A `SECURITY DEFINER` function writing clean text straight into `ut-artifacts`.** It would
  break the storage rule that only the scanner marks an object clean.
- **Let the model emit HTML artifacts.** MR-37; an App type needs a separate-origin sandboxed
  iframe (plan 03) and its own ADR in P2.
