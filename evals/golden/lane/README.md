# Lane-routing golden set (#658)

Owner: Weave (the harness and cases) + Proof (the gate). Measures the classifier's `lane`
and `as_of` only, not the full answer — the answer-level golden sets live under
`evals/golden/f*_<family>/`. This set exists because the lane prompt in
`backend/src/utinix/api/wiring.py :: _LANE_PROMPT` has changed three times in the last week
(#510 items 3 and 4) and there was no reproducible gate on it.

## Files

| Path | What |
|---|---|
| `cases.yaml` | One row per case: `id`, `query`, `expected_lane`, `expected_as_of`, `notes`. |
| `../../../backend/scripts/lane_eval.py` | The harness. Reads `cases.yaml`, calls the same `GatewayLaneClassifier` the live API uses, prints a markdown report. |
| `../../../backend/tests/unit/test_lane_eval.py` | Harness end-to-end on `FakeGateway`. |

## Run

```
cd backend
uv run python -m scripts.lane_eval
```

Default: 3 runs per case, `FakeGateway` scripted to each case's expected reply. The report
prints overall lane and `as_of` accuracy and per-lane accuracy; any case whose scripted reply
disagreed with `expected_lane` shows up in a **Lane misses** table.

```
uv run python -m scripts.lane_eval --n 5 --min-lane 95 --min-as-of 90
```

With `--min-lane` and `--min-as-of`, a drop below the threshold exits non-zero. Use those in a
CI job once a baseline is set.

The default gateway is `fake` so this is deterministic and runnable without a model server.
**Fake mode only checks the harness's own arithmetic** (loader, report shape, miss table), not
the real `_LANE_PROMPT`: `_scripted_fake` seeds the gateway with each case's own
`expected_lane`, so a 100% fake run says nothing about whether a prompt change on Spark A
would reach the right lane. Fake mode is therefore not a CI gate on prompt quality.

The real gate runs at `--gateway live` against the vLLM proxy at temperature 0, wired in a
follow-up alongside the Proof gate in #133. The Spark B nightly will swap that in.

## Adding a case

1. Open `cases.yaml` and append a row. Keep `id` snake_case and prefix it with the `EX-*`
   number from the plan when the case tracks a specific example (e.g. `ex14_ocr_accuracy`).
2. Set `expected_lane` to one of `policy`, `draft`, `chit_chat`, `out_of_scope`.
3. Set `expected_as_of` to the date the question names (`YYYY-MM-DD`), or `null`.
4. Describe in one line why the case exists in `notes`. Reference the plan EX-* id or the
   PR that caused the regression it pins.
5. Run the harness locally; land the case with the PR that made it pass.

## What this file is not

Not the full answer-level gate (`evals/golden/f*_<family>/*.jsonl`, scored by Proof's judge).
Not red-team cases (`evals/redteam/`). Not per-language cases (#616 adds those under this
same path with a `lang` column once ADR 0034 lands).
