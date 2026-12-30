# 0007. Masking at ingress with no unmask

- Status: Proposed
- Date: 2026-12-15
- Owner: Shield + Proof (Kartick)
- Reviewers: Weave (Madhan), Relay, Vault (Indra), Pulse (Lourdu Raju, Indra), leads

## Context

Invariant I-6: Aadhaar, phone and consumer numbers are masked at ingress, and there is no unmask
path. Plan 03 section 5.1 says consumer numbers are masked, not tokenised. Users of a power
utility paste these numbers all the time ("my consumer no is ..."), in English, Hindi, Bengali
and Hinglish, sometimes in Indian digits or split by spaces and invisible characters. Once a
number reaches the database, the vector index, a log line, a trace or a backup, it cannot be
found and removed reliably, and the DPDP Rules 2025 make us answerable for it. A model is not
needed to find these numbers: they have fixed shapes and, for Aadhaar, a check digit.

## Decision

`shield.api.mask(text) -> MaskedText` is the only producer of `MaskedText` and runs before text is
stored, embedded, logged or sent to a model (CH-33). It applies fixed rules (Tier-0), in order:

| Kind | Rule | Masked as |
|---|---|---|
| Aadhaar | 12 digits from 2-9, spaces or dashes allowed, Verhoeff check digit | `XXXX XXXX 2346` |
| Phone | 10 digits from 6-9, optional `+91`, `91` or `0` | `XXXXXX3210` |
| PAN | 5 letters (4th is the holder type), 4 digits, 1 letter | `XXXXX1234X` |
| Bank account | 9 to 18 digits within 40 characters of a bank word and no consumer word (English, Hindi, Bengali) | last 4 kept |
| Consumer number | 9 to 18 digits otherwise (WBSEDCL consumer IDs have 9 digits) | `XXXXX6789` |
| Long number | more than 18 digits | last 4 kept |
| Email | `name@domain` shape, checked first | `[EMAIL]` |
| Name | after a cue: "my name is", "mera naam", "myself", "Name:", "Shri", "Smt", "S/o", Hindi and Bengali cues; a listed public figure followed by an occasion word ("Dr B R Ambedkar Jayanti") is kept (#152) | `[NAME_1]`, `[NAME_2]`: numbered within one text only, carrying on after any token already in it; numbers restart in every message (#260) |
| Address | after "my address is" or "ঠিকানা", form labels (Vill, P.O., P.S., Dist, PIN), streets ("12 Lake Road"), "Kolkata - 700001" | `[ADDRESS]` |
| IFSC | `AAAA0XXXXXX` | allowed in prompts and answers; `SBIN0XXXXXX` in logs |
| Meter serial | make prefix + 8 digits | allowed in prompts and answers; `MTR-XXXX9921` in logs |
| Voter ID (EPIC) | `AAA9999999` | `XXXXXX4567` |

Each kind also has an action for answers and logs, as on the console's Personal data page
(`internal/pii_policy.py`): bank accounts block an answer, addresses show only to users whose
role permits, names stay in answers, emails stay for the utility's own domains, and logs mask
everything. Aadhaar, phone, consumer number, PAN and bank account are locked to mask in prompts.
The console's "tokenise" for consumer numbers is not built: a reversible token is an unmask
path. Consumer numbers in answers are masked too (plan 03 section 5.1).

Before matching, Indian digits become ASCII digits, invisible characters that could split a
number are removed, and Unicode tag characters are shown as `[hidden text: ...]`. Masks keep at
most the last four characters. Nothing is kept that could reverse a mask: no token vault, no
salted hash, no mapping table. Admins can add custom patterns (AD-SF-06); they run after Tier-0
on already masked text, so they can only mask more, and publishing them goes through a
four-eyes ChangeRequest (I-9). The answer is masked again before it is shown, for identifiers only:
names, emails and addresses in answers come from documents (an officer's name, a helpdesk mail) and stay.
Names with no cue need a model; Presidio sits behind an `EntityDetector` port. A seeded-identifier
scan across stores proves the result: the target is zero hits.

## Alternatives considered

| Option | Why not |
|---|---|
| Tokenise with a vault, unmask for authorised staff | An unmask path is exactly what I-6 forbids; the vault becomes the most valuable thing to steal |
| Salted hash (keep a joinable token) | A 10-digit space is small; hashes of phone and consumer numbers are reversible by brute force |
| NER model (Presidio + IndicNER) as the first pass | Slower, needs a GPU slot, misses numbers in mixed scripts; patterns with checksums are exact for these kinds |
| Mask only when a keyword is near ("Aadhaar", "phone") | Users often paste the bare number |

## Switch trigger

Revisit if (a) a workflow must look up a consumer by number inside the assistant (then the lookup
goes through a tool that receives the number directly from the user's form, never through model
text), or (b) the over-masking of 9- to 18-digit figures (amounts in paise, meter serials) shows up as
more than 1% of answers judged wrong because of a mask in the golden set.

## Consequences

- The model never sees a full identifier, so it cannot repeat or leak one; it also cannot quote a
  user's full consumer number back to them. Answers that need it must come from a tool.
- Any run of 9 or more digits is masked, as a consumer number unless only a bank word is near. This over-masks on
  purpose; the golden set measures the cost.
- Weave and Relay call `mask()` first; other layers accept `MaskedText`, never `str`, for user text.
- The seeded-identifier scan (`scan_for_identifiers`) must run in the P0 gate with zero hits, and
  each store owner provides a `ScanTarget` adapter.
