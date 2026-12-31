# OCR accuracy: handwriting, and the 23 languages

Measured on 2026-12-29 for KN-06 and #611, on one Windows PC with an RTX 5080 (16 GB). Not yet run on
the Spark (#557). It adds to [ocr-accuracy-synthetic.md](ocr-accuracy-synthetic.md), which covers
printed synthetic scans.

**Result:** English handwriting is read well enough to search. Hindi handwriting is read with about
one character in three wrong: enough to find a page, not enough to quote from it. The vision model
reads Devanagari, Bengali, Malayalam and Perso-Arabic print; it does **not** read Gujarati, Kannada,
Odia, Gurmukhi, Tamil or Telugu print reliably, though its published language list has them.

CER is the character error rate: edit distance over the length of the answer key.

## Handwriting

The vision model is PaddleOCR-VL 1.8, through the OCR service and the Lens parser and gate.

| Pages | Before | Now | Now, median page |
|---|---|---|---|
| English, clean lines on a page (IAM, 20 pages) | 5.4 % | 5.4 % | 5.8 % |
| English, phone photos of real notes (GNHK, 60 pages) | 20 to 43 %, by run | 20.2 % | 7.4 % |
| Hindi, words on a page (20 pages) | 151 % | 33.4 % | 33.0 % |

Handwritten notes on 46 printed pages: 96.8 % of the English words found, 67 % of the Hindi words
below the print and 50 % of the Hindi words in the margin. The print itself stayed at 100 % of
words. Signatures and photos on those pages added no words.

What changed: picture regions are read, a page the layout model could not make out is read whole, a
region where the model ran on ("2.2.2.2") is retried, and an invention for a signature or logo is
dropped. 46 printed pages without handwriting read exactly as before (0.2 %).

A misread handwritten page can pass the quality gate: the vision model gives no confidence. An
answer that cites one should be checked against the page picture.

## Line OCR on ONNX Runtime

`OCR_ENGINE=onnxruntime` uses the small PP-OCRv5 models, on the CPU (8 threads).

| | Paddle, server models | ONNX Runtime, small models |
|---|---|---|
| English, clean | 0.66 % | 0.51 % |
| English, degraded | 10.89 % | 0.50 % |
| Hindi, handwriting | not read | not read |
| Seconds a page | about 2.5 | 1.2 to 1.5 |
| Memory after about 110 pages | about 4 GiB | 1.0 GiB |

The server models on ONNX Runtime took 11 to 49 s a page and are not used.

Chat reads with line OCR first. It now passes a page to the vision model when more than a tenth of
its lines score under 0.90. All 40 printed English pages stayed with line OCR (1.5 s); all 72 pages
with Hindi or handwriting went on (1.6 to 3.4 s). Printed Hindi in Chat went from 21.7 % to 0.1 %.

## The 23 languages, print

1,173 blocks with human-checked keys (the Sarvam Indic OCR benchmark), each read alone by the vision
model. A block's CER is capped at 100 %. The blocks come from books, papers and forms, many of them
poor scans, so the numbers are higher than for a clean office document.

| CER | Languages |
|---|---|
| under 10 % | English 0.9, Nepali 4.3, Marathi 5.0, Maithili 6.7, Konkani 7.3, Sindhi 9.2, Bodo 9.4, Bengali 9.7 |
| 10 to 20 % | Urdu 10.1, Sanskrit 10.4, Dogri 10.6, Hindi 10.9, Malayalam 15.8, Assamese 16.9 |
| 20 to 50 % | Kashmiri 27.5, Telugu 27.5, Tamil 37.4, Punjabi 40.4, Kannada 47.2 |
| over 50 % | Odia 50.5, Santali 65.1, Gujarati 77.8, Manipuri 97.0 |

## A second reader for the weak languages (2026-12-30)

`altslate/indic-ocr-0.9b` (Apache-2.0) is PaddleOCR-VL 1.6 trained further on Indian print. It is
better at the weak scripts and worse at the rest, so the OCR service asks it only about a region of
text the vision model is unsure of, and keeps the better of the two readings
(`service.second_is_better`). It is **off by default**: start it with
[`compose.indic.yaml`](../../deploy/dgx-spark/compose.indic.yaml).

The choice was made on the 1,173 blocks above and half of the handwriting. These are 3,670 other
blocks of the same benchmark, 160 a language, that it had not seen:

| CER | Vision model alone | With the second reader |
|---|---|---|
| Manipuri | 97.2 % | 15.5 % |
| Telugu | 39.3 % | 16.0 % |
| Kannada | 54.4 % | 24.1 % |
| Gujarati | 79.7 % | 37.6 % |
| Punjabi | 52.2 % | 34.5 % |
| Santali | 63.9 % | 52.6 % |
| Odia | 58.9 % | 51.2 % |
| Tamil | 17.0 % | 14.3 % |
| Hindi | 9.0 % | 6.1 % |
| Kashmiri | 35.8 % | 33.7 % |
| Marathi | 5.8 % | 6.5 % |
| the other 12 | no change (Malayalam 12.2 to 11.9 %) | |
| **all 23** | **26.8 %** | **17.1 %** |

Review then added one rule: a second reading less than half as long as the first is refused. The
stored readings of the same 3,670 blocks were put through the rules as they are on main (2026-12-31;
no model was run): all 23 come to 17.2 %, and the second reader is asked about 42 % of the blocks.
The new rule refused 8 second readings: 1 rightly, 5 wrongly, 2 with the same number of errors
either way. Four languages moved: Odia 51.2 to 52.9 %, Santali 52.6 to 53.5 %, Telugu 16.0 to
16.3 %, Punjabi 34.5 to 33.5 %.

Whole pages, through the running service with and without the second reader (138 pages, 6 a
language, so one page moves a language a lot):

| CER | Vision model alone | With the second reader |
|---|---|---|
| Manipuri | 99.6 % | 11.7 % |
| Punjabi | 43.2 % | 13.4 % |
| Kannada | 53.5 % | 27.0 % |
| Telugu | 43.7 % | 28.3 % |
| Gujarati | 75.7 % | 41.5 % |
| Tamil | 24.9 % | 23.2 % |
| Odia | 79.0 % | 79.5 % |
| Santali | 37.5 % | 46.7 % |
| Sanskrit | 8.2 % | 10.1 % |
| the other 14 | within 0.6 points | |
| **all 23** | **29.4 %** | **20.6 %** |

Santali got worse on two pages that hold Santali and Bengali script in one block. Neither reader
could read the Santali; the vision model had read the Bengali lines, and they were lost when the
second reading was taken for the whole block. A second run of the same pages gave the same total,
with single languages moving by up to 2 points.

- **Better, not good.** Gujarati, Punjabi, Odia and Santali still have a third to a half of their
  characters wrong. Do not quote from them without looking at the page.
- **Handwriting and clean print do not change.** Whole pages, without and with: Hindi 33.3 and
  33.4 %, English lines 5.4 and 5.4 %, phone photos 20.6 and 20.4 %, print 0.2 and 0.2 %. Alone
  the second reader has 77 % of Hindi handwriting wrong. It returns Gujarati or Punjabi words for
  it, so a reading it is not sure of itself is never kept.
- **Cost.** English text is never sent twice; in the weak scripts nearly every region is. The model
  took about 3 GB of a 16 GB card. A page in a weak script took about 6 s instead of 2, and a
  page of Hindi handwriting 8 s instead of 4.5.
- **Down is down.** With the second reader configured and not answering, pages in doubt wait and are
  tried again, as they are for the vision model.

Hindi handwriting itself was tried with this model, with Qwen3.5-4B (62 % wrong) and with seven
changes to the picture (size, contrast, thicker strokes, margins). None beat the vision model alone.
`bodhan-ai/indic-ocr` says it reads handwriting in 12 Indian languages. It was not tried: its
weights are behind a licence of its own that someone has to accept first (ADR 0002).

## Limits

- The handwriting sets are public research data (GNHK, IAM, a Hindi word set), not utility
  documents. Hindi pages were assembled from single words, with no sentence to help the reader.
- The mixed pages were made by placing real handwriting on synthetic print.
- No handwriting was measured in any other Indian language.
- The second reader was measured on the same benchmark's scans, not on utility documents.
- Speed is for this PC. The Spark's CPU and memory differ.
