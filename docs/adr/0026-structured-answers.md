# ADR 0026 — Structured answers: P0 block set, inline marks, capability flag

Status: Proposed
Date: 2026-12-23
Owner: Weave (Madhan); Converse chat: Ajith
Issue: [#488](https://github.com/SujanixPvtLtd/utinix-v1/issues/488)
Plan overridden: **03 §7.1** (the grounded-answer schema stays `answer: string`
for P0). This ADR replaces that string with a bounded `blocks[]` discriminated
union; acceptance needs the leads' sign-off, not the author's.
Invariants touched: **I-4** (verify every quote before text reaches the wire),
**I-6** (mask PII at every text field), **MR-37** (never render model-supplied HTML).

## Context

The chat mockup ("Compare leave types" on the demo at
`https://utinix-chat.d1zlpgcwo4q6sg.amplifyapp.com/#/chat/e2`) renders answers
as paragraph + heading + 5-column **table** with inline bold, a **callout** and
up to three **follow-up chips**, plus a step-trace disclosure. The real
backend on `main` (`16b7c20`) sends one plain-text string via `text.delta`.
The SPA already understands `block` events — `BlockRenderer` dispatches 29
block types, `TableBlock` even has a CSV download — so the gap is server-side
and in contracts.

Three questions block the implementation PR:

1. **Which blocks count as P0?** `contracts/blocks/catalogue.md` lists
   11 (paragraph, list, heading, table, code, callout, source-chips, notice,
   status-line, action, followups). `contracts/blocks/README.md` lists only
   5 (paragraph, list, source chips, notice, status line). Every schema in
   the directory matches catalogue.md, not README.md.
2. **Does the model get to use inline emphasis?** `paragraph.schema.json`
   today treats the paragraph text as opaque — no trusted markdown. The
   mockup renders `**bold**` and inline `` `code` ``.
3. **How do we roll this out safely?** Changing `answer: string` to
   `blocks: array` in the grounded-answer JSON schema is a cross-layer
   change. The FSM, Shield output rails, Proof golden set and the SPA all
   move at once unless there is a flag.

Separate hygiene item: **ADR 0025 is used twice on `main`** —
`0025-connector-token-storage.md` and `0025-share-chat-via-hashed-token.md`,
both Proposed. A lead should pick one to renumber; this ADR skips to 0026.

## Decision

### 1. P0 block set is the schemas on disk

| Block | Schema | Used by |
|---|---|---|
| `paragraph` | `paragraph.schema.json` | Every grounded answer body line |
| `list` | `list.schema.json` | Bullet / numbered enumerations |
| `heading` | `heading.schema.json` | Section marker within one answer |
| `table` | `table.schema.json` | Row / column data with a Copy and a CSV button |
| `code` | `code.schema.json` | Verbatim snippet, monospace, no highlight at P0 |
| `callout` | `callout.schema.json` | A boxed one-line fact (not a notice) |
| `source-chips` | `source-chips.schema.json` | Rendered from `citation` events, **not emitted** as a block by Weave |
| `notice` | `notice.schema.json` | Shield's `guard` / `info` / `error`; the FSM already emits this |
| `status-line` | `status-line.schema.json` | One terse state line: "Answered · 2 quotes" |
| `followups` | `followups.schema.json` | Up to 3 chip prompts at the end of an answer |

`action` is **not** in the P0 block set. The schema exists on disk for the
I-8 approval path, but the block ships only when `ActionRequest` (CH-23,
tracked as #229) lands — never as a grey-boxed, non-functional control.
`README.md`'s outdated one-liner is fixed in this PR. Nothing in the schemas
themselves changes.

### 2. Inline emphasis in text fields: only `**bold**` and `` `code` ``

- `paragraph.text`, `list.items[].text`, `heading.text`, `callout.text`,
  `table.head[]`, `table.rows[][]` and `table.foot[]` may contain `**…**`
  (bold) and `` `…` `` (inline code).
- `followups.items[]` is a plain prompt string — **no inline marks, no `[N]`
  citation refs, no facts that need verification**. A chip is a prompt the
  user would click to send; verified content belongs in the preceding
  blocks, not the follow-up strip.
- No other markdown: no headings inside paragraphs (`#`), no links
  (`[]()`), no images, no raw HTML, no `<script>`, no `>` blockquotes, no
  horizontal rules.
- Parsed in the SPA by the hand-written parser `web/chat/src/components/blocks/Inline.tsx`
  (merged in #495; step 5 of #488 applies it to every text field), not by a markdown library. The parser emits a
  React tree of `<strong>` and `<code>` nodes only. **No code path renders
  HTML from the model** (MR-37 invariant).
- JSON schema change (step 2 of #488) adds a `pattern`-free `string` for
  these fields but updates the schema's `description` to document the
  grammar. Characters `*` and `` ` `` are allowed; the parser handles
  escapes (`\*`, `` \` ``).

### 3. Rollout: a server-side switch in Weave, with a client-side mirror

A client-only flag is not enough — the SPA cannot ask Weave for blocks it
does not yet constrain the model to produce, and a shipped SPA cannot force
an older Weave to emit them. The authoritative switch lives on the server;
the client flag only decides what the SPA will render when blocks arrive.

- **Server-side switch (authoritative).** `weave.config.answer_schema:
  Literal["string", "blocks"]` (default `"string"`) is read at FSM start.
  `"string"`: `_answer_schema` stays `answer: string`, FSM emits
  `text.delta` and `citation` as today; **no `block` event is emitted
  beyond `notice`**.
  `"blocks"`: `_answer_schema` is the discriminated union from this ADR,
  FSM emits `block` events in reading order (and still emits a
  concatenated `text.delta` for one release as the fallback).
- The switch is wired per Weave process at P0, lifted to a per-tenant
  governance value after the Proof goldens pass on the structured path.
- **Client-side mirror: `VITE_RICH_ANSWERS`.** Default on; `"0"` turns it off
  (amended in #488 step 2: the server switch already defaults to `"string"`, so a
  client default of off would only hide blocks a lead chose to send). When `"0"`,
  the SPA renders `text.delta` as today and ignores every `block` event
  whose `block_type` is not `notice`. `notice` keeps working for Shield's
  helpline (`#419` fix in `#478`) so distress replies are unaffected.
  Otherwise the SPA renders `block` events through `BlockRenderer` and
  treats `text.delta` as the one-release fallback.
- The server switch is the environment variable `UTINIX_WEAVE_ANSWER_SCHEMA`
  (`blocks` or unset), read once at start-up into `ChatServices.answer_format`.
- Both flags are removed in the release after the goldens are green
  (owner: me, deadline: one release after merge of the FSM change).

### 4. I-4 per-field; Shield splits: `check_response` joined, `mask_answer` per-field

- **I-4 (quote verification) moves per-field.** `QuoteVerifier` scans every
  text field that *may* carry a `[N]` reference: paragraph text, heading
  text, list items, table `head` / `rows` / `foot` cells and callout text.
  Followups are **not** scanned — chips carry no verified facts and no
  `[N]`. A block that makes an uncited claim refuses the whole answer with
  `invalid_citation`, same as today.
- **I-6 split.** The output-safety rail and PII masking are not the same
  shape, so they split cleanly:
  - **`Shield.check_response` stays joined-text.** Output safety (harm,
    self-harm, helpline triggers) is a judgement over the *whole* answer,
    not any one field — a block-local rewrite can miss a pattern that
    spans a paragraph and a table cell. The FSM joins every field in
    reading order into one string, runs `check_response` once, and uses
    the verdict as before (`allow` / `block` / `handover`). Block paths
    stay unchanged.
  - **`Shield.mask_answer` runs per-field.** PII masking is a
    field-local substitution, and masking across joined text would
    corrupt the field boundaries. The FSM calls `mask_answer` on each
    text field and writes the masked value back into the block before
    the block leaves the FSM (keeps the `GateVerdict.text` path from
    `#478`).
- Nothing new on the wire **before** verify: blocks are buffered after
  parse, verified together, then emitted as `block` events, in order.

### 5. SSE event order inside one answer

After `message.started` and before `message.completed`, the FSM emits:

1. Any `thinking.delta` (if `showThinking`), as today.
2. The steps trace (step 3 of #488), as `tool.started` / `tool.finished`
   pairs: `search_documents` ("Searched 6 passages") and `verify_quotes`
   ("Checked 4 quotes"). Amended from `research.step`: the SPA draws
   `research.step` as the Research-mode progress card, while the "Worked"
   disclosure under an answer lists tool calls. Labels carry counts only (I-1).
3. One `text.delta` of the concatenated text (the one-release fallback).
4. `block` events in reading order (paragraphs, then a table, then a
   callout, etc.).
5. `citation` events as today, one per verified quote. The SPA builds
   the citation strip from these — **no separate `source-chips` block is
   emitted**; a second wire path would duplicate the same data.
6. `followups` block, if any.
7. `message.completed`.

`text.delta` is removed in the release after.

## Consequences

- **Grounded-answer JSON schema (`backend/src/utinix/api/wiring.py`,
  `_answer_schema`)** grows from `answer: string` to `blocks: array` plus
  `followups: array[≤3]`. Each block is a discriminated union keyed on
  `type`. xgrammar still constrains the model.
- **Weave FSM (`weave/internal/fsm.py`)** buffers blocks and verifies them
  before any `text.delta` or `block` reaches the wire (I-4 unchanged).
- **Shield** splits: `check_response` stays joined over the assembled
  answer text (output safety is a whole-answer judgement); `mask_answer`
  gets a per-field hook for PII. No new rails.
- **Proof** golden set gains EX-01 as a structured-answer regression
  (requires #133 harness).
- **Converse SPA** adds the inline-mark parser, `[N]` inside list items
  and table cells (`head` / `rows` / `foot`), and the block-event
  ordering. `VITE_RICH_ANSWERS` gates the new render path; the Weave
  server-side `answer_schema` switch decides what reaches the wire.
- **Docs/README hygiene** in this PR: `contracts/blocks/README.md` keeps the plan's P0 line
  and notes what this ADR would add; it changes when the ADR is Accepted.

## Alternatives rejected

- **Trust Markdown from the model.** Opens an HTML/XSS path even through
  a Markdown library; needs sanitisation that is not in the small-model
  budget. MR-37 is a hard rule.
- **Keep `text.delta` forever and parse Markdown in the SPA.** Breaks I-4:
  the verifier runs on a flat string, so a table cell's number could be
  uncited.
- **Big-bang swap without a flag.** Breaks the demo while Proof goldens
  shift. The flag costs one `if` on the client side.
- **Add every mockup block (chart, kpis, agentplan, …) at P0.** Those
  blocks need per-layer data flows that do not exist today; Plan 03
  places them in P1–P3. Keep them unschemad for now.

## What this PR does, and what it does not

- **This PR:** adds this ADR as Proposed, and notes in `contracts/blocks/README.md` what it
  would add to the P0 set.
- **This PR does not:** touch `_answer_schema`, the FSM, Shield,
  Proof goldens or the SPA. Those are step 2 onwards of #488 and start
  after the lead ruling on this ADR.

Owners of the follow-up PRs (one per Weave work slice, each ≤ 400 lines):

| Step | Branch (proposed) | Area |
|---|---|---|
| 2: grounded schema → blocks + followups | `feat/weave-488-blocks-schema` | weave, contracts |
| 3: research steps in the grounded lane | `feat/weave-488-research-steps` | weave |
| 4: general lane adopts blocks | `feat/weave-488-general-blocks` | weave |
| 5: SPA inline-mark parser and block order | `feat/chat-488-inline-marks` | converse-chat |
