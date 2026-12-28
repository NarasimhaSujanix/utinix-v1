# syntax=docker/dockerfile:1
# The OCR service (service.py) on PaddleOCR's own image. No weights are inside: they are mounted
# read-only at /models and pinned by ../ocr-weights.sha256.
#
#   docker build -t utinix-lens-ocr deploy/lens/ocr
#   GPUs of the RTX 50 series (CUDA sm_120) need the -sm120 base; see ../README.md.
ARG PADDLE_IMAGE=ccr-2vdh3abv-pub.cnc.bj.baidubce.com/paddlepaddle/paddleocr-vl:paddleocr3.8-nvidia-gpu
FROM ${PADDLE_IMAGE}
# 555, not 444: the mode is also given to the /app folder this creates, which must be entered.
COPY --chmod=555 service.py /app/service.py
# PaddleX writes locks and temporary files under HOME; the root file system is read-only.
ENV HOME=/tmp PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True
USER 1000:1000
WORKDIR /tmp
EXPOSE 8119
# Building the models takes a minute or two on a cold disk.
HEALTHCHECK --interval=15s --timeout=5s --start-period=300s --retries=3 \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8119/healthz', timeout=4)"]
ENTRYPOINT ["python", "/app/service.py"]
