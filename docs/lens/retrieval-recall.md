# Retrieval recall on the golden set

Measured on 2026-12-28 for KN-06 (issue #132), on one Windows PC with an RTX 5080. Not run on the
Spark.

**Result:** the P0 gate (recall@20 of at least 0.90) is met for Markdown, DOCX and clean scans. Text
PDF just misses it, at 0.895, because its Hindi pages are stored damaged. Reading those pages with
the vision model instead brings it to 0.938; that change is in a separate PR and needs OCR to be on.
The questions are drafts that no subject expert has checked, so this is a baseline, not a sign-off.

## Results

117 cases with an answer, over the 41 documents of the synthetic corpus.

| Format | Passages | recall@1 | recall@5 | recall@20 | In the 6 after rerank |
|---|---|---|---|---|---|
| Markdown | 286 | 0.806 | 0.973 | **1.000** | 0.984 |
| DOCX | 331 | 0.772 | 0.956 | **0.996** | 0.954 |
| Text PDF | 608 | 0.530 | 0.819 | **0.895** | 0.785 |
| Text PDF, broken Hindi pages read by OCR | 608 | 0.556 | 0.862 | **0.938** | 0.828 |
| Scanned PDF, read by OCR | 616 | 0.556 | 0.871 | **0.946** | 0.828 |
| Markdown, with 2,475 unrelated passages | 2,761 | 0.755 | 0.964 | **1.000** | 0.981 |
| Text PDF, with 2,475 unrelated passages | 3,083 | 0.504 | 0.811 | **0.895** | 0.789 |

The answer model sees only the last column: search returns 20 passages and the reranker keeps 6. That
column moves by about 0.004 between runs of the same files.

| recall@20 by language | Cases | Text PDF | Text PDF, broken Hindi read by OCR |
|---|---|---|---|
| English | 101 | 0.962 | 0.962 |
| Hindi | 8 | 0.250 | 0.875 |
| Hindi-English | 4 | 0.875 | 0.875 |
| Odia | 3 | 0.333 | 0.333 |
| Bengali | 1 | 1.000 | 1.000 |

- **Permissions and versions:** in none of the 122 cases did a document come back that the asker may
  not read, or that was not in force on the date asked. 5 cases ask directly for something the asker
  may not read. 12 are traps where an older or newer version gives a different answer.
- **Control:** when each case is scored on another case's question, recall@20 falls to between
  0.02 and 0.11, so the score depends on the question.

## Method

- **Cases:** `evals/golden/f1_policy/retrieval.jsonl` (100) and `f2_safety/retrieval.jsonl` (22).
  117 have an answer; 5 only check that a barred document stays hidden.
- **Path:** the real worker code (parsers, masking, chunking, BGE-M3 embeddings) into a throwaway
  Postgres, then the search and rerank calls that chat makes. No answer model is called.
- **Scoring:** a clause is found when every answer phrase of the case has been seen in passages of
  the right document version that name the clause's heading.
- **Unrelated passages:** a local folder of real documents, used only to make the index larger. All
  of their passages were in force on every date the cases ask about.
- **Scans:** the text PDFs turned into pictures of their pages, read by the vision model. They are
  clean pictures; real scans are worse.

## What the PDF run showed

1. **Fixed in #564: headings cut from their text.** "3. Supersession" and "3.1 ..." became two
   passages, so 222 of 832 passages were only a heading. A heading now stays with the first text or
   table under it, which leaves 608 passages.
2. **Hindi text PDFs are stored damaged.** The PDF text layer comes out with spaces inside words.
   PDFium marks real and false spaces the same way, so the text cannot be repaired. The separate PR
   sends such pages to the vision model. A page with only a few damaged Hindi words is not caught.
3. **Open: Odia text PDFs are damaged too,** also with repeated letters.
4. **Open: the reranker drops right answers.** In text PDFs, 16 clauses are found by search but are
   not among the 6 passages the model sees.

## Limits

- The questions were written by an AI from the same documents they are scored on, and 22 of them use
  much of the clause's own wording. Real questions will be harder. Every case says in `validated_by`
  that no expert has checked it. A second AI review corrected 41 cases before this run.
- The corpus is small: of the 286 Markdown passages an asker can see fewer than 200, and search returns
  20. The runs with unrelated passages are the fairer test, though those passages are on other
  subjects.
- The full 300-case set, the judge and the CI gate belong to issue #133.
- The raw question is searched. Production masks it first and may rewrite it.

## How to run it

See `retrieval_recall.py` in [backend/scripts/README.md](../../backend/scripts/README.md).
