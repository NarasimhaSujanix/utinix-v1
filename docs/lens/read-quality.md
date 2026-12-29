# Read Quality: what the number means

Every file read into Knowledge gets a report (`utinix.lens.internal.read_report`). It is shown to
knowledge owners in the Admin app and as a percentage in the Employee app.

**Read Quality = parts read with nothing in doubt / parts to read, rounded down.** A part is a
page, or the file itself when it has no pages, or a picture inside it.

| A page is not clean when | Code |
|---|---|
| no reader could read it, or it is a scan and no OCR is deployed | `not_read` |
| it may be in a script nothing here reads (Santali, Manipuri) | `script_not_read` |
| the reader was guessing in places | `unsure` |
| two readers read different numbers in a table on it | `table_numbers` |
| no second reader could check a table's numbers | `table_unchecked` |

A picture that was not read is `picture_not_read`.

It is **how sure the readers were, not a measured accuracy.** Nobody has typed the page out to
compare it with. A page can be read with confidence and still be wrong.

## How "guessing" is decided

Line OCR gives a score for each line: more than a tenth of the lines under 0.90 is guessing
(`has_unsure_lines`). The vision model gives none, so the OCR service asks vLLM how likely each
token was and returns two counts. More than 1 % of tokens below an even chance is guessing
(`MAX_UNSURE_TOKENS`).

Measured on 2026-12-29 with PaddleOCR-VL-1.8 on an RTX 5080, against typed-out pages. "Badly read"
is more than 10 % of characters wrong, "well read" at most 5 %.

| Pages | Badly read, flagged | Well read, flagged |
|---|---|---|
| Printed English, handwriting in English and Hindi, print with handwriting (192). The 1 % was chosen on part of these | 50 of 56 | 18 of 82 |
| of which printed English (46) | none was badly read | 0 of 46 |
| 23 languages, printed (136). Not used to choose the 1 % | 55 of 64 | 27 of 57 |

So a page called clean is usually well read, not always: about one badly read page in eight is not
flagged. Most of those miss text altogether, which certainty cannot show. In Indic scripts about
half of the well-read pages are flagged too, and an owner can accept them.

The page gate (`judge_page`) does not use this number: it warns, and refuses nothing.
