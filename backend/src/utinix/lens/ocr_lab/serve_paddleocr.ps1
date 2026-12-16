# Serve PaddleOCR-VL-1.8 recognizer on a local vLLM endpoint (http://localhost:8118/v1)
# Uses PaddlePaddle's official vLLM 0.19.0 image + the *infer* checkpoint (NOT the HF safetensors;
# stock vllm/vllm-openai is the wrong version and fails with a text_config AttributeError).
# Blackwell RTX 5080 / 16 GB: gpu-util kept at 0.70 so the layout pipeline container has room too.
$ErrorActionPreference = "Stop"
$lab   = "E:\Narasimha\utinix-v1\backend\src\utinix\lens\ocr_lab"
$infer = "$lab\models\PaddleOCR-VL-1.8_infer"
$VLLM  = "ccr-2vdh3abv-pub.cnc.bj.baidubce.com/paddlepaddle/paddleocr-genai-vllm-server:paddleocr3.8-nvidia-gpu-vllm0.19.0"

docker rm -f paddleocr-vllm 2>$null | Out-Null
docker run --rm --name paddleocr-vllm --gpus all `
  --mount "type=bind,source=${infer},target=/model,readonly" `
  -p 8118:8118 --ipc=host `
  $VLLM `
  vllm serve /model --served-model-name PaddleOCR-VL-1.8-0.9B `
  --trust-remote-code --max-model-len 16384 --max-num-batched-tokens 16384 `
  --no-enable-prefix-caching --mm-processor-cache-gb 0 `
  --gpu-memory-utilization 0.70 `
  --host 0.0.0.0 --port 8118
