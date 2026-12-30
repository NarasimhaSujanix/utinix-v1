# 0034. The 22 scheduled languages and English in every layer

- Status: Proposed
- Date: 2026-12-28
- Owner: Shield + Proof (Kartick)
- Reviewers: leads, Weave (Madhan), Lens (Narasimha), Vault (Indra), Cortex/Forge (Lourdu Raju),
  Converse chat (Ajith), Converse admin

## Context

Utility staff and consumers write in their own language, in its script or in Latin letters
("mera bill kyun zyada hai"). Today each layer handles a different set:

| Layer | Languages today |
|---|---|
| Cortex models | Qwen3.6 answer model and Qwen3Guard: about 119 claimed; bge-m3: 100+ claimed; none measured per language |
| Weave reply language | 10: en, hi, bn, or, ta, te, kn, ml, gu, pa (by script; anything else is English) |
| Shield refusals and notices | 3: English, romanised Hindi, Bengali |
| Shield script guess | 12 scripts mapped to one language each; Marathi, Nepali, Konkani, Maithili, Sanskrit, Dogri and Bodo all read as Hindi |
| Shield IndicLID adapter | 22 codes, native and romanised (ADR 0020) |
| Lens OCR | `language_hints` per deployment; Devanagari line OCR is weak (ladder) |
| Evals (`evals/golden`) | 122 cases: 106 English, 8 Hindi, 4 Hinglish, 3 Odia, 1 Bengali |

A model's language claim is not a product's. A Santali speaker who is refused in English, or a
Marathi question answered in Hindi, is failed whatever the model can read.

## Decision

The product's languages are the 22 languages of the Eighth Schedule plus English, each in its
own script and romanised: as, bn, brx, doi, gu, hi, kn, ks, kok, mai, ml, mni, mr, ne, or, pa,
sa, sat, sd, ta, te, ur and en (ISO 639-1 where one exists, else ISO 639-3). Every layer
recognises all 23 codes and does something defined for each: its own behaviour, or a named
fallback language its readers know, never English by accident. A romanised message is answered in
its language's own script unless a romanised text exists (only Hindi has one today).

The fallbacks, until a native speaker writes the language's own texts:

| Language | Shown |
|---|---|
| Bodo, Dogri, Maithili, Sanskrit | Hindi |
| Konkani | Marathi |
| Kashmiri, Sindhi | Urdu |
| Manipuri (Meitei), Santali | English |

Shield's registry (`shield/internal/languages.py`) is the reference list until a shared list
lands in `contracts/`. Shield cannot be imported by Weave, Lens or Vault (module walls), so each
layer keeps its own table and a unit test that checks it has all 23 codes.

What each layer owes:

- **Shield** (#617, #618, #619): the registry; a script guess that tells the Devanagari, Bengali
  and Arabic-script languages apart by common words and letters; every fixed user-facing text in
  each language or its fallback; "my name is" cues in 21 of the 22 languages and injection cues in
  13. Still to come, each from a native speaker: injection cues for Bodo, Dogri, Konkani,
  Maithili, Sanskrit, Kashmiri, Sindhi, Santali and Manipuri, and a name cue for Bodo.
- **Weave**: detect all 23 (its `Lang` has 10); answer in the user's language and script; name
  the language to the model.
- **Lens**: OCR hints for every script, including Ol Chiki and Meetei Mayek; a plan for the
  Devanagari line-OCR gap.
- **Vault**: `to_tsvector('simple', ...)` already keeps every script; check that Ol Chiki and
  Meetei Mayek split into words.
- **Cortex/Forge**: serve IndicLID for the `language` slot; measure each model per language.
- **Converse chat and admin**: interface text in each language; a Noto font for every script; the
  `lang` attribute on user text; right-to-left layout for Urdu, Kashmiri and Sindhi.
- **Proof**: golden and red-team cases for every language, and a gate per language.

### Review

Shield's translations other than English, romanised Hindi and Bengali are drafts. A native
speaker reviews each language's texts before Shield enforces in that language; the reviewer
and date go in the PR that changes `messages.py`.

The texts use a masculine first person where the grammar needs one (Hindi, Gujarati, Punjabi,
Marathi, Urdu), as the romanised Hindi on `main` already did. Whether the assistant speaks in a
neutral voice instead is a product decision for the leads.

## Alternatives considered

| Option | Why not |
|---|---|
| Rely on the models' own language range | Nothing checks it, refusal and handover texts are ours, and the evals are 87% English |
| Ten languages, the ones Weave detects | Leaves out Assamese, Marathi, Urdu, Santali and others that utility consumers use |
| Every language falls back to English | A Maithili or Konkani reader is far better served by Hindi or Marathi than by English |
| One shared registry imported by every layer now | It needs a home below `shield` (`contracts/` or `config`); worth doing, but not a reason to wait |

## Switch trigger

- IndicLID is served: it replaces the script guess, and its accuracy on the golden set is
  recorded per language.
- A language has fewer than 20 golden cases: it may not be listed as supported to a customer.
- A native speaker reviews a language: its fallback is removed.

## Consequences

- Every layer gains a test that lists the 23 codes, so a new layer cannot quietly ship English
  only.
- Shield's texts are in one file a translator can review.
- The script guess reads common words; a short Marathi message with one Marathi word still reads
  as Hindi. That is acceptable for choosing a message, not for measuring anything.
- Evals grow by about 20 cases per language before any claim of support.
