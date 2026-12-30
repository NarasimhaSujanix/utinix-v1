# Shield + Proof (`shield/`, `proof_runtime/`, `policy/`, `evals/`)

Owner: **Kartick** · Team: `@SujanixPvtLtd/shield-proof`

**Shield** blocks threats, not topics: it masks identifiers at ingress and runs narrow, calibrated
rails. The previous attempt refused 20–37% of good answers because general harm classifiers judged
policy text; that must not repeat. **Proof** decides what ships: five separately gated numbers plus a
zero-leak suite. **Policy** holds the 74 configurable values, changed only by four-eyes ChangeRequests.

## Where you work

- `shield/` maskers and rails (a library called at ingress, pre-model, post-model, tool output).
- `proof_runtime/` gate checks; `policy/` `policy.get(key, scope)`; `evals/` golden sets, leak suite, red team.

## Ports you offer

| Port | Used by |
|---|---|
| `mask(text) -> MaskedText` (the only producer of `MaskedText`) | Weave, Relay |
| `check_input(...)`, `check_output(...)`, `check_tool_output(...)` → verdict (block / flag / log) | Weave |
| `policy.get(key, scope)` | everyone |
| Gate report JSON + recorded-response fixtures | CI, admin console (Joel) |

## P0 scope

- **CH-33** Ingress masking (L): Verhoeff-checked Aadhaar, phone, consumer number, PAN, bank account
- Seeded-identifier scanner across DB, vector index, logs, traces, backups: target zero hits
- Prompt Guard 2 + Indic abusive MuRIL + Qwen3Guard-Gen-0.6B in **shadow**; the answer check **log-only**
  (ADR 0020: small, Indic-first models replace HAP-38M and Granite Guardian; not served yet, no alias)
- **AD-SF-04** India PII pack (read-only), **AD-SF-11** Decision log data
- Proof harness: correct, false refusals, refusal type, citation validity, supersession; CI on recorded responses
- Golden set v1: 300 cases with SMEs (≥25% SME-written, half hard); judge agreement ≥85% on 100 human labels
- Leak suite: 2 audiences × 60 probes; **AD-PF-01/03/04/06** data

## P0 build order (WS4)

| Day | Build |
|---|---|
| 1 | Golden-set spec; 150 questions drafted with SMEs; judge choice |
| 2 | Tier-0 masker; `MaskedText` |
| 3 | Seeded-identifier scanner |
| 4 | Leak suite: 2 audiences × 60 probes |
| 5 | Proof harness (5 numbers) + CI on recorded responses |
| 6 | Golden set to 300; 100 human labels for judge validation |
| 8 | Judge agreement check (≥85%); refusal-type labels |
| 9–10 | Live gate run; zero-leak run; scan run; gate report signed |

## Invariants you own

I-6 (mask at ingress, no unmask), I-4 with Weave (measured as citation validity), I-9 (policy changes need four eyes).

## Done for P0

Gate at P0 thresholds in `evals/gates.yaml` (80/10, refusal type ≥90%, recall@20 ≥90%, citations 100%,
leaks 0); identifier scan zero hits; every rail's shadow rate on a dashboard.

## What is built (Shield library)

| Area | Where | Default |
|---|---|---|
| Tier-0 masking, custom patterns, PII pack, test masking (CH-33, AD-SF-04/05/06) | `internal/tier0.py`, `internal/fold.py`, `internal/custom_patterns.py` | on |
| Rail engine, modes, decision records and log rows (AD-SF-11) | `internal/engine.py`, `internal/decision_log.py` | - |
| Input: hidden text, injection (PG2; known patterns only until PG2 is served, #479), abuse (Indic MuRIL; a reviewed EN, Hinglish, HI and OR word list that only flags, #534), harm by Indian law (Qwen3Guard), handover | `internal/input_rails.py`, `internal/harm_rails.py`, `internal/india_policy.py`, `internal/dialog_rails.py` | shadow |
| Topic rails, editable and versioned (AD-SF-07) | `internal/topic_rails.py` | off |
| Output: answer masking, harm (Qwen3Guard, log-only), format, grounding (multilingual NLI), bill-dispute notice | `internal/output_rails.py`, `internal/harm_rails.py`, `internal/grounding.py` | masking on, rest shadow |
| Retrieved passages and tool results | `internal/passage_scan.py` | shadow |
| Seeded-identifier scan | `internal/seeded_scan.py` | run in the P0 gate |
| The console's eleven checks, decision labels, reasons, overview counts, maturity | `internal/checks.py` | - |
| Console rows for the Checks and Personal data tables (real modes, rule versions, hits, masked examples) | `internal/console.py`, `Shield.check_rows` | - |
| Tool permission and approval (I-7, I-8) | `internal/tool_rails.py` | enforced |
| Personal data actions per identifier for prompts, answers and logs | `internal/pii_policy.py` | on |
| Names, emails, addresses; Presidio for names with no cue | `internal/personal.py`, `internal/entities.py` | on |
| Starting topic rails for four assistants | `internal/topic_seeds.py` | off |

Every model sits behind a port in `ports.py` with a fake in `fakes.py`; Cortex provides the
real adapters. Rails move from shadow to enforce only per plan 03 section 10.4.

## First tasks

1. ADRs 0007 (masking), 0008 (gate numbers, one config value), 0009 (judge model).
2. Golden-case JSONL files under `evals/golden/f1_policy/` validated by `evals/schema/`.
3. `shield/ports.py` + fake masker so Weave and Relay can call `mask()` from day 2.
