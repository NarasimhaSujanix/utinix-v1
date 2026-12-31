# Utinix_AI_DGX_Spark: the whole product on one machine

Owner: Lens (Narasimha), with Bedrock for the host. The Employee and Admin apps, the API, the
database, the upload scanner and OCR for scans and handwriting, in containers. Built for a DGX Spark
(arm64, Ubuntu 24.04) and for a Windows or Linux PC with an NVIDIA card (x86-64), from one Dockerfile.

| File | What |
|---|---|
| `Utinix_AI_DGX_Spark.Dockerfile` | Three images: `app` (API and workers), `ocr`, `web` |
| `compose.yaml` | The stack. Needs one of the next two for the model servers |
| `compose.forge.yaml` | On the Spark: use the servers `make forge-up` already runs |
| `compose.models.yaml` | On a PC: embed, rerank and guard in containers |
| `compose.claude.yaml` | Optional: Claude as an answer model (ADR 0030) |
| `compose.indic.yaml` | A second OCR reader for Telugu, Kannada, Gujarati, Punjabi, Tamil, Odia, Manipuri and Santali print. Off unless added |
| `pc.conf` | Sizes for a 16 GB card |
| `fetch-models.sh` | Downloads the pinned OCR weights and checks their hashes |
| `stack.py` | Start-up inside the containers: passwords, migrations, logins, first collection |
| `check.py` | Puts one document through the running stack and asks a question about it |

> **Ask the lead before starting this on Spark A.** The Spark must keep 30 GiB free. OCR (`vlm` and
> `ocr`) is budgeted at 17 GiB in `deploy/cortex/catalogue.yaml` (`lens_ocr`); the database, the virus
> scanner, the API and the workers come on top. Check `free -g` before and after.

## On the DGX Spark

Needs Docker with the NVIDIA container runtime, `uv`, and the Forge servers running
(`make forge-up`: reason 18000, embed 18001, rerank 18002, guard 18006 on 127.0.0.1).

```bash
cd deploy/dgx-spark
export UTINIX_OCR_MODELS=/srv/utinix/ocr-weights
./fetch-models.sh
docker compose -f compose.yaml -f compose.forge.yaml up -d --build --wait
python3 check.py scan.pdf "What does the note on this page say?"
```

The first start downloads the virus signatures and can take 10 minutes. The apps listen on
127.0.0.1 only. From your own computer:

```bash
ssh -L 18100:127.0.0.1:18100 -L 18101:127.0.0.1:18101 <user>@<spark>
```

Employee app: <http://localhost:18100>. Admin app: <http://localhost:18101>.

## On a PC

Docker Desktop with GPU support, and Git Bash. Use drive paths (`C:/...`).

```bash
cd deploy/dgx-spark
export UTINIX_OCR_MODELS=C:/utinix/ocr-weights
export UTINIX_HF_HOME=C:/Users/<you>/.cache/huggingface
bash fetch-models.sh --with-servers
docker compose --env-file pc.conf -f compose.yaml -f compose.models.yaml up -d --build --wait
python check.py scan.pdf
```

The Spark's 35B answer model does not fit on a PC, so without Claude a question ends in
`model_timeout`. To try answers with a small stand-in (Qwen3-4B, for testing only), download
`Qwen/Qwen3-4B-AWQ` at the revision in `compose.models.yaml`, then swap it for the OCR model:

```bash
C="docker compose --env-file pc.conf -f compose.yaml -f compose.models.yaml"
$C stop lens-worker ocr vlm
$C --profile small-answers up -d --no-deps --wait reason
```

`$C --profile small-answers rm -sf reason && $C up -d --wait` goes back to reading documents.

## With the second OCR reader

For documents in the languages the OCR model reads badly
([how badly, and what this changes](../../docs/lens/ocr-accuracy-handwriting-languages.md)):

```bash
./fetch-models.sh --with-indic
```

Then add `-f compose.indic.yaml` to the command above. It needs about 3 GB more GPU memory. It does
nothing for handwriting. **Not on Spark A yet:** it has no entry in `deploy/cortex/catalogue.yaml`.
Measure it, add it to the budget and run `make forge-check` first.

## With Claude

Set `LITELLM_MASTER_KEY` (any long random value) and `ANTHROPIC_API_KEY` in the shell, never in a
file here, and add `-f compose.claude.yaml` last to the command above. Claude then appears in the
model menu. Without the Forge servers, "Utinix Reason" still does not answer: pick Claude.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `UTINIX_OCR_MODELS` | required | The weights folder, mounted read-only |
| `UTINIX_CHAT_PORT`, `UTINIX_ADMIN_PORT` | 18100, 18101 | Ports on 127.0.0.1 |
| `UTINIX_OCR_LANGUAGES` | none | Expected languages, for example `hi,en` |
| `UTINIX_OCR_CONCURRENCY` | 2 | Pages of one document read at once |
| `UTINIX_VLM_KV_BYTES`, `UTINIX_VLM_GPU_FRACTION` | 2 GiB, 0.08 | The OCR model's cache, and its share of GPU memory |
| `UTINIX_INDIC_KV_BYTES`, `UTINIX_INDIC_GPU_FRACTION` | 1 GiB, 0.05 | The same for the second OCR reader |
| `UTINIX_OIDC_ISSUER`, `UTINIX_OIDC_CLIENT_ID`, `_SECRET`, `_REDIRECT_URI`, `UTINIX_ORG_ID` | none | Keycloak sign-in. `UTINIX_ORG_ID` is also the organisation the workers serve: set it before the first upload, because files of another organisation are not moved |

**Without `UTINIX_OIDC_ISSUER` there is no sign-in:** everyone who can reach the ports is the same
development user, a knowledge owner. Do not publish the ports on another address before it is set.

## Keep and remove

Documents, the database and the passwords are in Docker volumes. `docker compose ... down` keeps
them, and waits up to 14 minutes for the file the worker is reading (do not add `-t`: it changes
the wait of every container). `down -v` deletes them all, and nothing here makes a backup. The database password exists only
in the `db-secret` volume, so back up both or neither.

## What was tested

On 2026-12-29, on Windows 11 with an RTX 5080 (16 GB):

- the whole path in x86-64 containers: upload, virus scan, OCR, index, search, and an answer with
  verified quotes, one of them from an English handwritten note. The answer came from the small
  stand-in model;
- a one-page scan with print and handwriting is searchable 3 to 16 s after upload;
- memory: about 11 GiB on the card for all four model servers, of which 4 for OCR; outside the card
  4.8 GiB for the OCR model's server, 1 GiB each for the OCR service and the virus scanner, and under
  0.5 GiB for everything else;
- the arm64 images, under emulation: every program starts, and the OCR image reads a page with both
  readers;
- the Claude relay reaches api.anthropic.com and nothing else. No question was sent to Claude.

On 2026-12-30, on a DGX Spark: 41 of 41 made-up scans were read, 7.7 s each on average. The lowest
free memory was 43.6 GiB, over the 30 GiB floor.

**Not tested:** how accurate the reading is on the Spark (it was not scored there), and sign-in with
Keycloak.

How well handwriting is read: [ocr-accuracy-handwriting-languages.md](../../docs/lens/ocr-accuracy-handwriting-languages.md).
English is good. **About one Hindi handwritten character in three is wrong**, so check a Hindi
handwritten page against the paper before relying on it.

## When it breaks

| What you see | Do |
|---|---|
| `failed`, `scan_pending` | Nothing: the virus scan is still running and the job retries by itself |
| `quarantined`, `ValueError` | The collection has no group that may read it. Give it a default audience |
| `clamav` stays unhealthy | It needs the internet for its signatures at the first start |
| `vlm` exits with a memory error | The card is full: lower `UTINIX_VLM_KV_BYTES`, or stop another model |
| Answers end in `model_timeout` | The `reason` server is not running or not reachable |
