# Retrieval recall on the golden set

Measured on 2026-12-28 for KN-06 (issue #132), on one Windows PC with an RTX 5080. Not run on the
Spark.

**Result:** the P0 gate (recall@20 of at least 0.90) is met for Markdown, DOCX and text PDF. Text
PDF passes by less than one case, and Hindi and Odia text PDFs fail badly. Scanned PDFs are not
measured. The questions are drafts that no subject expert has checked, so this is a baseline, not
a sign-off.

## Results

117 cases with an answer, over the 41 documents of the synthetic corpus.

| Format | Passages | recall@1 | recall@5 | recall@20 | In the 6 after rerank |
|---|---|---|---|---|---|
| Markdown | 286 | 0.803 | 0.983 | **1.000** | 0.987 |
| DOCX | 331 | 0.778 | 0.966 | **1.000** | 0.970 |
| Text PDF | 608 | 0.538 | 0.850 | **0.906** | 0.803 |
| Markdown, with 2,475 unrelated passages | 2,761 | 0.786 | 0.983 | **1.000** | 0.987 |
| Text PDF, with 2,475 unrelated passages | 3,083 | 0.521 | 0.850 | **0.906** | 0.803 |

The answer model sees only the last column: search returns 20 passages and the reranker keeps 6.

| Text PDF by language | Cases | recall@20 | In the 6 after rerank |
|---|---|---|---|
| English | 101 | 0.970 | 0.871 |
| Hindi | 8 | 0.250 | 0.125 |
| Hindi-English | 4 | 1.000 | 0.750 |
| Odia | 3 | 0.333 | 0.333 |
| Bengali | 1 | 1.000 | 1.000 |

- **Permissions:** 14 cases ask for something in a document the asker may not read. It was returned
  in none of them.
- **Control:** when each case is scored on another case's question, recall@20 falls to between 0.03
  and 0.11, so the score depends on the question.

## Method

- **Cases:** `evals/golden/f1_policy/retrieval.jsonl` (100) and `f2_safety/retrieval.jsonl` (22).
  117 have an answer; 5 only check that a barred document stays hidden. 9 of the 117 are traps
  where an older version of the document gives a different answer.
- **Path:** the real worker code (parsers, masking, chunking, BGE-M3 embeddings) into a throwaway
  Postgres, then the search and rerank calls that chat makes. No answer model is called.
- **Scoring:** a clause is found when every answer phrase of the case has been seen in passages of
  the right document version that name the clause's heading.
- **Unrelated passages:** a local folder of real documents, used only to make the index larger.

## What the PDF run showed

1. **Fixed: headings cut from their text.** "3. Supersession" and "3.1 ..." became two passages, so
   222 of 832 passages were only a heading. A heading now stays with the first text or table under
   it. Passages fell to 608 and recall@20 rose from 0.897 to 0.906; recall@1 fell from 0.581 to
   0.538.
2. **Open: Hindi and Odia text PDFs are stored damaged.** The PDF text layer comes out with spaces
   inside words, and Odia also with repeated letters. PDFium marks real and false spaces the same
   way, so they cannot be told apart by that mark. The quality gate accepts these pages. The test
   PDFs were printed from a browser; PDFs from other programs may behave differently.
3. **Open: the reranker drops right answers.** In text PDFs, 13 clauses are found by search
   but are not among the 6 passages the model sees.

## Limits

- The questions were written by an AI from the same documents they are scored on. Real questions
  will be harder. Every case says so in `validated_by`.
- The full 300-case set, the judge and the CI gate belong to issue #133.
- The raw question is searched. Production masks it first and may rewrite it.

## How to run it

See `retrieval_recall.py` in [backend/scripts/README.md](../../backend/scripts/README.md).
