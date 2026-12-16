# Run the PaddleOCR-VL-1.8 document-parse pipeline on a PDF, using the running vLLM server.
# Usage: .\run_paddleocr_pdf.ps1 -Pdf "E:\path\to\file.pdf" [-Name myrun]
# Requires serve_paddleocr.ps1 to be running (server on localhost:8118).
param(
  [Parameter(Mandatory=$true)][string]$Pdf,
  [string]$Name = "run"
)
$ErrorActionPreference = "Stop"
$lab  = "E:\Narasimha\utinix-v1\backend\src\utinix\lens\ocr_lab"
$PIPE = "ccr-2vdh3abv-pub.cnc.bj.baidubce.com/paddlepaddle/paddleocr-vl:paddleocr3.8-nvidia-gpu"

$pdfDir  = Split-Path -Parent $Pdf
$pdfName = Split-Path -Leaf $Pdf
New-Item -ItemType Directory -Force -Path "$lab\tests\output","$lab\tests\cache" | Out-Null

docker run --rm --gpus all `
  --env HOME=/cache --env PADDLE_PDX_MODEL_SOURCE=bos `
  --mount "type=bind,source=$lab\tests\cache,target=/cache" `
  --mount "type=bind,source=$lab\tests\output,target=/output" `
  --mount "type=bind,source=${pdfDir},target=/input,readonly" `
  --add-host host.docker.internal:host-gateway `
  $PIPE `
  paddleocr doc_parser -i "/input/$pdfName" `
    --pipeline_version v1.8 `
    --use_layout_deform True `
    --vl_rec_backend vllm-server `
    --vl_rec_server_url "http://host.docker.internal:8118/v1" `
    --save_path "/output/$Name"
