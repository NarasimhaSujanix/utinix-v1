# MinerU2.5-Pro runner: vLLM base (Blackwell-capable torch) + MinerU client lib + PDF renderer.
FROM vllm/vllm-openai:latest
RUN pip install --no-cache-dir "mineru-vl-utils[vllm]" pypdfium2 || \
    pip install --no-cache-dir mineru-vl-utils pypdfium2
ENTRYPOINT []
