# deploy/lens: OCR for the Lens worker

Owner: Lens (Narasimha). Wiring with Bedrock (Lourdu Raju) and Cortex.

Scanned pages and pictures have no text for a parser to read. With `UTINIX_LENS_OCR=on` the Lens
worker draws each such page in its sandboxed child and sends the picture to the OCR service here.
The flag is off by default (register: [docs/flags.md](../../docs/flags.md)); with it off a scan is
refused as `needs_ocr`, as before.

| File | What |
|---|---|
| `compose.yaml` | Three services: `vlm` (vLLM serving PaddleOCR-VL), `ocr` (the OCR service), `worker` (the Lens worker, only with `--profile worker`) |
| `compose.local.yaml` | Publishes the OCR service on `127.0.0.1:8119` for a worker run as a local process |
| `ocr/service.py`, `ocr/Dockerfile` | The OCR service, on PaddleOCR's own image |
| `worker.Dockerfile` | The Lens worker with every parser; x86-64 and arm64 |
| `ocr-weights.sha256` | The pinned weights; `ocr-weights-onnx.sha256` is the set for ONNX Runtime ([dgx-spark](../dgx-spark/README.md)), `ocr-weights-indic.sha256` the optional second reader's, `docling-weights.sha256` is Docling's |

**On the Spark A budget sheet as `lens_ocr`.** `deploy/cortex/catalogue.yaml` budgets 17 GiB and a
GPU memory fraction of 0.08 for the OCR model server and the OCR service together. This stack's own
default fraction is 0.70, sized for a 16 GB card: on Spark A set `UTINIX_VLM_GPU_FRACTION=0.08`, and
ask the lead before starting it, as for [`deploy/dgx-spark`](../dgx-spark/README.md). On a
development machine it runs as below.

## Start

1. Put the weights in one folder, one sub-folder per model (`PP-OCRv5_server_det`,
   `PP-OCRv5_server_rec`, `PP-DocLayoutV4`, `PaddleOCR-VL-1.8`), and check them:

   ```bash
   export UTINIX_OCR_MODELS=/srv/utinix/ocr-weights
   (cd "$UTINIX_OCR_MODELS" && sha256sum --check --strict "$OLDPWD/deploy/lens/ocr-weights.sha256")
   ```

2. Start the two OCR services and wait until both are healthy (about 1 minute warm, 3 cold):

   ```bash
   docker compose -f deploy/lens/compose.yaml -f deploy/lens/compose.local.yaml up -d --build --wait
   curl -s http://127.0.0.1:8119/healthz      # {"ocr_lite": true, "ocr_vlm": true}
   ```

3. Start the worker with OCR on:

   ```bash
   UTINIX_LENS_OCR=on UTINIX_OCR_URL=http://127.0.0.1:8119 uv run utinix-lens-worker
   ```

To run the worker in a container as well, leave out `compose.local.yaml`, set the worker's
variables (below) and add `--profile worker`. Nothing is published then.

On Windows (Docker Desktop) use Git Bash with `MSYS_NO_PATHCONV=1` and a drive path for
`UTINIX_OCR_MODELS`.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `UTINIX_OCR_MODELS` | required | The weights folder, mounted read-only |
| `UTINIX_OCR_DEVICE` | `cpu` | `gpu:0` runs line OCR and layout detection on the GPU (see GPU below) |
| `UTINIX_OCR_CPU_THREADS` | 8 | Threads per CPU model |
| `UTINIX_VLM_GPU_FRACTION` | 0.70 | vLLM's share of GPU memory. Sized for a 16 GB card; a unified-memory Spark needs its own number from the budget sheet |
| `UTINIX_VLM_MEMORY`, `UTINIX_OCR_MEMORY` | 16g, 12g | Container memory caps |
| `UTINIX_OCR_GPU_MEMORY_MB` | 0 (no limit) | Most GPU memory line OCR may take (Paddle's `FLAGS_gpu_memory_limit_mb`). Only for a card with room to spare: see GPU below |
| `UTINIX_PADDLE_IMAGE`, `UTINIX_VLM_IMAGE` | PaddleOCR 3.8 images | Pin by digest before any shared deployment |

The worker reads `UTINIX_LENS_OCR`, `UTINIX_OCR_URL`, `UTINIX_OCR_CONCURRENCY` (pages read at once
by one job, default 2) and `UTINIX_OCR_LANGUAGES` (for example `hi,en`; turns on the check that a
page came back in an expected script). A wrong value stops the worker at start-up.

Measured on the development machine (RTX 5080 16 GB, 12 threads): the OCR container holds 1.4 GiB
of memory when idle and about 4 GiB after a long run on the CPU; vLLM holds 3.7 GiB of memory and
11.4 GiB of GPU memory at fraction 0.70. A full scanned page at 200 dpi takes line OCR about 2.5 s
on the CPU and 0.3 to 0.4 s on the GPU when nothing else runs; in a full run with two pages at
once the middle call is 3.0 s (CPU) or 1.2 s (GPU), and 3.2 s for the vision model.

## What keeps it safe

Page pictures and the text read from them are personal data that is not masked yet (I-6), and the
OCR service has no login. So:

- the `ocr` network is `internal`: no route out, and nothing published unless `compose.local.yaml`
  adds `127.0.0.1`. Never publish 8119 or 8118 on another address;
- every container has a read-only root, no capabilities, `no-new-privileges`, a memory cap and a
  non-root user; weights are mounted read-only and never inside an image;
- models load offline (`HF_HUB_OFFLINE`), and vLLM's usage reporting is off;
- the service decodes a picture in memory, writes none to disk and logs only status codes, timings
  and error type names (I-1). vLLM does not log requests unless `--enable-log-requests` is added:
  do not add it;
- `PaddleOCR-VL-1.8` contains Python that vLLM runs (`--trust-remote-code`). `ocr-weights.sha256`
  pins those files too: check it after every copy.

## GPU

The default PaddleOCR image carries Paddle built for CUDA 12.6, which has no kernels for RTX 50
cards (`sm_120`). On such a card keep `UTINIX_OCR_DEVICE=cpu`, or build on the `-sm120` image:

```bash
export UTINIX_PADDLE_IMAGE=ccr-2vdh3abv-pub.cnc.bj.baidubce.com/paddlepaddle/paddleocr-vl:paddleocr3.8-nvidia-gpu-sm120
export UTINIX_OCR_DEVICE=gpu:0
export UTINIX_VLM_GPU_FRACTION=0.45   # on a 16 GB card: leave room for line OCR
docker compose -f deploy/lens/compose.yaml build ocr
```

This was run on the RTX 5080 over 39 real files. The service reports `device: gpu:0` and reads the
same lines as on the CPU. What it bought:

- Chat (line OCR first): documents with scanned pages took 61 s instead of 165 s, and a 23 page scan
  that ran out of Chat's 60 s on the CPU is read in about 40 s.
- Knowledge (vision model first): no gain on one card, 182 s against 186 s. Line OCR on the same
  GPU slows the vision model a little.
- Leave room on the card: the two readers share it. With the vision model at 0.60 of a 16 GB card,
  single calls took up to 29 s, Knowledge took 320 s instead of 189 s and one Chat file timed out.
  At 0.45 no line OCR call took over 4 s. The card was full in both runs (15.9 GiB; the desktop
  alone uses under 0.5 GiB), so line OCR had about 6 GiB at 0.60 and about 8 GiB at 0.45.

- Line OCR takes memory as it needs it and does not give it back, so on a 16 GB card it fills the
  card within about an hour of use. Its calls then go from about 1 s to 15 to 30 s and a Chat
  file can run out of its 60 s. `docker restart` of the `ocr` container puts it right (11 s again
  for the file that had timed out). On a card this size either restart `ocr` when calls slow
  down, or keep line OCR on the CPU, which is slower and steady.
- A limit (`UTINIX_OCR_GPU_MEMORY_MB`) is not the answer on 16 GB. At 5,000 MB, 34 of 128 line
  OCR calls ran out of memory. At 6,500 MB the 39 files ran fastest (Chat 68 s, Knowledge 153 s)
  but a PDF whose scanned pages render at the 16 megapixel limit ran out of memory every time.
  The limit is for a machine with room: with far more memory than the two readers need (about
  7 GiB for the vision model at 0.45 of 16 GB, and 5 to 8 GiB for line OCR on the largest
  pages), set it generously, for example 12,000, so line OCR cannot grow into memory other
  models need. That value is an estimate and has not been run.
- `UTINIX_VLM_GPU_FRACTION` is a share of the whole card: 0.45 is 7.3 GiB of 16 GB but about
  57 GB of 128 GB. On a large machine set it to the memory the model needs (about 0.08 of 128 GB).

The `-sm120` image is 16 GB; its last layer is 5 GB.

The vision model is on the GPU either way. PaddlePaddle publishes these images for x86-64 only, so
this stack does not run on a Spark (arm64). [`dgx-spark/`](../dgx-spark/README.md) does the same
work there with the standard vLLM image and ONNX Runtime instead of Paddle.

## When it breaks

| What you see | Cause | Do |
|---|---|---|
| Jobs fail as `dependency_unavailable` / `ocr`, retried | The OCR service is down, busy (503), slow, or out of memory (log line `reader_out_of_memory`) | `docker compose ... ps`, then the `ocr` and `vlm` logs. Jobs retry by themselves. For out of memory: restart `ocr`, raise or remove `UTINIX_OCR_GPU_MEMORY_MB` |
| OCR calls take 15 s or more, Chat files time out | The GPU card is full (`nvidia-smi`) | Restart the `ocr` container; see GPU above |
| A document quarantined as `low_quality` with pages listed | Both readers failed the quality gate on those pages, or a table's digits disagreed | Look at the pages. This is the gate working, not an outage |
| `vlm` restarts with `failed to map segment` | `/tmp` mounted without `exec` | Keep `tmpfs: /tmp:exec` on `vlm` |
| `ocr` restarts with `libcuda.so.1` | No GPU attached to the container | Keep the GPU reservation on `ocr`, also with `cpu` |
| `ocr` exits by itself (code 3) | A model inside it stopped working; it restarts on purpose | Check the log line `reader_down` and the host's memory |
| Worker refuses to start | A flag has a value other than `on`/`off`, the URL is missing, or a language code is unknown | Fix the variable named in the message |
