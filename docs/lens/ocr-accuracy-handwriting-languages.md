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

`altslate/indic-ocr-0.9b` (Apache-2.0) did better on the weak ones (Punjabi 9.8, Telugu 10.1,
Manipuri 12.7, Kannada 15.1, Gujarati 19.9, Tamil 20.4) and much worse on Hindi handwriting (77.3
against 35.0). It could be a second reader for those languages. It is not deployed: that needs a
decision and a place on the memory budget.

## Limits

- The handwriting sets are public research data (GNHK, IAM, a Hindi word set), not utility
  documents. Hindi pages were assembled from single words, with no sentence to help the reader.
- The mixed pages were made by placing real handwriting on synthetic print.
- No handwriting was measured in any other Indian language.
- Speed is for this PC. The Spark's CPU and memory differ.
