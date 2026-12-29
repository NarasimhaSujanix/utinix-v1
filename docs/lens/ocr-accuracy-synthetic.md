# OCR accuracy of the Lens pipeline on synthetic scans

Measured on 2026-12-24 and 25 for KN-06, on one Windows PC with an RTX 5080 (16 GB). It has not
been run on the Spark; that is issue #557. Handwriting, real scans of every language and the ONNX
readers: [ocr-accuracy-handwriting-languages.md](ocr-accuracy-handwriting-languages.md).

**Result:** English, Hindi and number tables read almost perfectly through the vision model, which
is the Knowledge lane's first reader. Odia is not read correctly by either reader. The Chat lane's
line reader cannot read Hindi or Odia and in some cases the page is still returned as read. Four
defects are listed below; none is fixed yet.

## Method

- **Answer key:** the synthetic documents in `backend/src/utinix_synth` (the markdown source of the
  corpus, and rows from the billing generator). A reader's own output is never the key.
- **Pages:** 34 documents, 41 pages, each rendered as an image-only PDF at 200 dpi, once clean and
  once degraded (turned 0.6 degrees, blur, noise, greyscale, JPEG quality 55). No page has a text
  layer, so every page goes to OCR.
- **Sample:**
  - 24 English policy documents (28 pages, 7 with a table).
  - 3 Hindi: the lineman FAQ at 11.5 pt and 9.5 pt, and a complaint register table.
  - 3 Odia: the 11 kV isolation SOP at 11.5 pt and 9.5 pt, and a complaint register table.
  - 1 English document with Odia, Hindi and Bengali lines.
  - 3 number tables of 2 pages each: 210 rows, 1,370 cells, 1,582 numbers.
- **Path:** the worker's own read path (production parser registry, sandboxed page renderer, the
  HTTP OCR client), then normalisation. Both lanes, no language setting. Each reader was also run
  alone on the same page pictures.
- **CER** is the character error rate: edit distance divided by the length of the answer key,
  summed over the group. Differences in reading order count as errors.

## Both lanes

| Group | Lane | Clean: CER | Clean: numbers found | Degraded: CER | Degraded: numbers found |
|---|---|---|---|---|---|
| English | Knowledge | 0.21 % | 558 / 558 | 0.00 % | 558 / 558 |
| English | Chat | 0.66 % | 558 / 558 | 3.15 % | 556 / 558 |
| Hindi | Knowledge | 0.07 % | 186 / 186 | 0.06 % | 186 / 186 |
| Hindi | Chat | 21.71 % | 183 / 186 | 21.56 % | 184 / 186 |
| Odia | Knowledge | 35.94 % | 213 / 230 | 44.10 % | 79 / 230 |
| Odia | Chat | 34.42 % | 216 / 230 | 35.21 % | 218 / 230 |
| English with Indic lines | Knowledge | 1.00 % | 33 / 33 | 0.92 % | 33 / 33 |
| English with Indic lines | Chat | 14.28 % | 33 / 33 | 20.25 % | 33 / 33 |
| Number tables | Knowledge | 0.00 % | 1,582 / 1,582 | 0.00 % | 1,582 / 1,582 |
| Number tables | Chat | 0.97 % | 1,579 / 1,582 | 1.15 % | 1,582 / 1,582 |

Nothing was refused and nothing timed out in 164 runs. The longest document took 10.1 s.

## Number tables

| Lane | Condition | Rows with every cell right | Cells right |
|---|---|---|---|
| Knowledge | clean | 210 / 210 | 1,370 / 1,370 |
| Knowledge | degraded | 210 / 210 | 1,370 / 1,370 |
| Chat | clean | 198 / 210 | 1,358 / 1,370 |
| Chat | degraded | 202 / 210 | 1,362 / 1,370 |

- Chat, clean: two identifiers each lost one digit and one cell was not read. Chat has no digit
  cross-check.
- Most of Chat's other wrong rows are an underscore read as a space in one label.
- Tables inside the English documents: Knowledge has 43 of 43 rows in order; Chat has 32 of 43
  clean and 26 of 43 degraded, because the line reader reads wrapped cells line by line.

## Each reader alone

| Group | Reader | Clean: CER | Degraded: CER | Seconds a page |
|---|---|---|---|---|
| English | line OCR | 0.66 % | 10.89 % | 0.49 |
| English | vision model | 0.21 % | 0.00 % | 1.06 to 1.09 |
| Hindi | line OCR | 83.90 % | 83.12 % | 0.57 to 0.62 |
| Hindi | vision model | 0.07 % | 0.06 % | 2.20 |
| Odia | line OCR | 81.89 % | 83.96 % | 0.51 to 0.58 |
| Odia | vision model | 36.15 % | 44.14 % | 1.57 to 4.56 |
| Number tables | line OCR | 0.97 % | 1.15 % | 1.00 to 1.05 |
| Number tables | vision model | 0.00 % | 0.00 % | 4.10 |

On the Indic characters only, the line reader gets 100 % of Devanagari and 100 % of Odia wrong. The
vision model gets under 0.1 % of Devanagari wrong and about 44 % of Odia.

## The digit cross-check and the held state

- The vision model read 30 tables. 23 were compared with the line reader's digits.
- 2 were held, both the Odia complaint register (clean and degraded). Both holds were right: the
  kept reading had wrong numbers against the answer key.
- No table with right numbers was held, and no compared table with a wrong number was passed.
- 7 tables were not compared: 6 hold fewer than 4 numbers, and for 1 the line reader's page failed
  its quality gate.

## Defects found

1. **Odia is not read.** The line reader gets every Odia character wrong. The vision model has 22
   to 25 % CER on Odia prose, swapping consonants, and both lanes return those documents as read
   with no finding. On the Odia table it writes characters and digits of other scripts.
2. **Chat can return unread Hindi or Odia as read.** The line reader writes Latin letters for
   Devanagari. Prose pages fail its quality gate and go to the vision model, which reads them. The
   Hindi complaint register passed the gate from the line reader and was returned as read with
   62 % CER; the Odia register did the same at about 60 %.
3. **`UTINIX_OCR_LANGUAGES` does not stop that, and in one case removed a hold.** Latin is always
   an accepted script, so a page of Latin gibberish still passes with `hi,en` or `or,en`. With
   `or,en` the Odia register in Knowledge went from held to read at 59 % CER: the vision reading
   failed the script check, the line reading was kept, and the digit cross-check only runs on a
   vision reading.
4. **The line reader loses word spaces on noisy or JPEG-compressed pages.** On the degraded English
   set it passed the gate on 10 of 28 pages. On those documents the letters are right (0.96 % CER
   with spaces ignored) but word recall is 67 %, and the result is read. Noise alone or JPEG
   compression alone causes it; turning, blur and greyscale do not. The vision model had no errors
   on the same pages.

Two smaller observations: the vision model wrote the first 92 characters of one English paragraph
twice on one clean page, and its only Hindi error is a dropped nukta (2 or 3 of 17 in the FAQ).

## Limits

- Synthetic pages only: no real scans, handwriting, stamps, multi-column pages, skew over 0.6
  degrees or resolution under 200 dpi.
- One Devanagari and Odia typeface (Nirmala UI) at two sizes; about 6,000 characters per script.
- The synthetic text uses ASCII digits only, so Devanagari and Odia digits are untested.
- The vision model made no digit error on English, Hindi or number-table pages, so how often the
  cross-check catches a single misread digit in an otherwise good table is still unknown.
- One run per condition and one degradation recipe, so there is no run-to-run spread. Read twice,
  the vision model gave identical text on every English, Hindi and number-table page, but different
  text on 6 of 8 Odia pages.
- Line OCR ran on the GPU. CPU, arm64 and the stages after normalisation were not covered.

The scripts and raw outputs are kept outside the repository with the rest of the Lens test output.
