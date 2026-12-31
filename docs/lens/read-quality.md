# Read Quality: what the number means

Every file read into Knowledge gets a report (`utinix.lens.internal.read_report`). Knowledge
owners see it in the Admin app under Knowledge > Read quality, where they accept a reading or have the
file read again. The Employee app shows the number to everyone who may read the file, in the collection's
Documents list and its Reading quality tab, and how many places no owner has accepted yet. Which pages,
and what was wrong with them, stays with the owners.

**Read Quality = parts read with nothing in doubt / parts to read, rounded down.** A part is a
page, or the file itself when it has no pages, or a picture inside it.

| A page is not clean when | Code |
|---|---|
| no reader could read it, or it is a scan and no OCR is deployed | `not_read` |
| it may be in a script nothing here reads (Santali, Manipuri) | `script_not_read` |
| the reader was guessing in places, or a page of Hindi whose words fell apart was kept as it is | `unsure` |
| two readers read different numbers in a table on it | `table_numbers` |
| no second reader could check a table's numbers | `table_unchecked` |

A picture that was not read is `picture_not_read`. One the reader was guessing at is `unsure`, with no page
number. Table numbers inside a picture are not reported.

A Knowledge file with a few pages marked `not_read` or `script_not_read` (up to one in five) is
still indexed: search finds its other pages, and nothing of the marked ones. With more than that,
or when an earlier version of the document is already searched, the file is refused. In
the second case the Admin app keeps showing the reading people search, and not which pages of the
refused file could not be read.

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
| Printed English, handwriting in English and Hindi, print with handwriting (192). The 1 % was chosen on part of these | 51 of 57 | 19 of 84 |
| of which printed English (46) | none was badly read | 0 of 46 |
| 23 languages, printed (235). Not used to choose the 1 % | 87 of 109 | 45 of 99 |

So a page called clean is usually well read, not always: in English one badly read page in ten is
not flagged, over all languages one in five. Certainty cannot show text the reader left out, nor a
script it does not know and takes for another: 10 of the 22 misses in the last row are pages of
Manipuri. For those a deployment has to say in its language hints that it holds them. In Indic
scripts nearly half of the well-read pages are flagged too, and an owner can accept them.

The page gate (`judge_page`) does not use this number: it warns, and refuses nothing.
