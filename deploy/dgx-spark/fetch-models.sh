#!/usr/bin/env bash
# Download the pinned OCR weights into UTINIX_OCR_MODELS and check every file against our hashes.
#
#   UTINIX_OCR_MODELS=/srv/utinix/ocr-weights ./fetch-models.sh
#   ./fetch-models.sh --with-servers   also embed, rerank and guard, into the Hugging Face cache
#                                      (compose.models.yaml; not needed where `make forge-up` runs)
#   ./fetch-models.sh --with-indic     also the second OCR reader (compose.indic.yaml)
#
# Needs uv and the internet. The containers themselves never download a model.
set -euo pipefail
: "${UTINIX_OCR_MODELS:?set UTINIX_OCR_MODELS to the weights folder}"
pins="$(cd "$(dirname "${BASH_SOURCE[0]}")/../lens" && pwd)"
hf() { uvx --managed-python --python 3.13 --from 'huggingface_hub==2.8.0' hf download "$@" >/dev/null; }

fetch() { # repository, revision: its folder is the repository's name
  echo "$1"
  hf "$1" --revision "$2" --local-dir "$UTINIX_OCR_MODELS/${1#*/}"
}
mkdir -p "$UTINIX_OCR_MODELS"
fetch PaddlePaddle/PP-OCRv5_mobile_det_onnx e6f4fa85f00e168c862bc462aebca69eef9b3d3d
fetch PaddlePaddle/en_PP-OCRv5_mobile_rec_onnx 3fafbc3b5dcf93dd72add9f48368be8a3a2cd33b
fetch PaddlePaddle/PP-DocLayoutV4_onnx beb3488e0d7f3a3610d5dc9c2277de8fbdf40d1c
fetch PaddlePaddle/PaddleOCR-VL-1.8 7ce6ff8e4aac449e61f6086641912161b09216ae

check() { # a list of hashes
  (cd "$UTINIX_OCR_MODELS" && tr -d '\r' <"$pins/$1" | sha256sum --check --strict --quiet)
}
check ocr-weights-onnx.sha256
if [[ " $* " == *" --with-indic "* ]]; then
  fetch altslate/indic-ocr-0.9b 88de73d8c83b6c85cba641b1e55d8d12019aa7d8
  check ocr-weights-indic.sha256
fi
echo "Weights in $UTINIX_OCR_MODELS match the pinned hashes."

if [[ " $* " == *" --with-servers "* ]]; then
  # Revisions as in deploy/cortex/catalogue.yaml.
  for pin in BAAI/bge-m3@5617a9f61b028005a4858fdac845db406aefb181 \
    Qwen/Qwen3-Reranker-0.6B@e61197ed45024b0ed8a2d74b80b4d909f1255473 \
    Qwen/Qwen3Guard-Gen-0.6B@fada3b2f655b89601929198343c94cd2f64d93cc; do
    echo "${pin%@*}"
    hf "${pin%@*}" --revision "${pin#*@}"
  done
fi
