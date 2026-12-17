# 0020. Small, Indic-first guard models for Shield

- Status: Proposed
- Date: 2026-12-17
- Owner: Shield + Proof (Kartick)
- Reviewers: Cortex + Forge (Lourdu Raju), leads, counsel (licences and the Indian-law table)

## Context

Plan 03 section 3 lists Prompt Guard 2 86M, granite-guardian-hap-38m, Granite Guardian 4.1 8B
FP8 and an NLI model for Shield. Apart from Prompt Guard 2, these are English-only, while users
write in Bengali, Hindi, Hinglish and other Indian languages. Granite Guardian alone takes 11.3 GiB.
Shield must also act on Indian law (BNS 2023, IT Act 2000 and IT Rules 2021, POCSO, SC/ST
Atrocities Act, DPDP Act 2023), not a generic harm list. Plan 03 also warns that general harm
classifiers over-refuse: Qwen3Guard flagged 79.7% of OR-Bench-Hard benign prompts in strict mode
and 37.5% in loose mode, against 10.5% for Llama Guard 4.

## Decision

| Slot | Plan 03 default | This ADR | Size | Languages | Licence |
|---|---|---|---|---|---|
| `injection`, `indirect_injection` | Prompt Guard 2 86M | unchanged | 86M backbone | multilingual, Hindi evaluated | Llama 4 Community (counsel) |
| `abuse` | granite-guardian-hap-38m | Hate-speech-CNERG/indic-abusive-allInOne-MuRIL | about 0.24B | bn, hi, mr, ur, code-mixed hi/kn/ml/ta/ur, en | AFL-3.0 |
| `safety` (question and answer) | Granite Guardian 4.1 8B FP8 (answer only) | Qwen/Qwen3Guard-Gen-0.6B | 0.6B | 119 incl. all major Indian languages | Apache-2.0 |
| `claim_verifier` | NLI (MiniCheck) | MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7 | 0.3B | 27 incl. hi, bn, mr, ta, ur | MIT |
| `entities` | Presidio + spaCy | Presidio + ai4bharat/IndicNER + spaCy `en_core_web_lg` | about 0.2B + 0.56 GB | 11 Indian languages + English | MIT |
| `language` | script guess | ai4bharat IndicLID | small | 22 languages, native and roman | MIT |

Qwen3Guard is never run in strict mode: "controversial" never goes above a flag. Its categories
map to harms and Indian law in `shield/internal/india_policy.py`; only threats and sexual content
block, self-harm hands over with the Tele-MANAS helpline, political topics are logged, and utility
topics (theft, accidents) only flag. Every slot starts in shadow; the answer check stays log-only
in P0.

## Alternatives considered

| Option | Why not |
|---|---|
| Granite Guardian 4.1 8B | English only; 11.3 GiB |
| l3cube-pune/IndicGuard (Gemma-3-4B LoRA) | Indic-specific and promising, but 4B, 2,048-token context, and Gemma terms need counsel; candidate to add once measured |
| Llama Guard 4 12B, Nemotron Safety Guard 8B | Too large for the 13 GiB Shield budget; licence review |
| MiniCheck Flan-T5-Large | English only |
| granite-guardian-hap-38m | English only |

## Switch trigger

In shadow, any slot above 1% benign false flags (3% end to end) on the golden set, or recall below
90% on the Hindi and Bengali red-team suites. Then measure IndicGuard 4B in the `safety` slot.

## Consequences

- Shield's models need about 5 GB instead of about 13 GiB, freeing GPU memory on Spark A.
- Every check now reads Indian languages; quality per language must be measured before enforcing.
- Counsel reviews the Indian-law table and the licences (Llama 4 Community, AFL-3.0) first.
