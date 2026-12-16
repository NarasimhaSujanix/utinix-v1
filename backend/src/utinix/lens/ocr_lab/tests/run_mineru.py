"""Run MinerU2.5-Pro over a PDF via an in-process vLLM engine. Writes per-page markdown + timing.

Usage (inside the mineru-runner container):
    python run_mineru.py /input/<file>.pdf /output/<name>
Model weights mounted at /model.
"""
import os
import sys
import time

import pypdfium2 as pdfium
from PIL import Image  # noqa: F401  (ensure Pillow present)

MODEL = os.environ.get("MINERU_MODEL", "/model")


def render_pdf(path, dpi=200):
    pdf = pdfium.PdfDocument(path)
    imgs = []
    for i in range(len(pdf)):
        imgs.append(pdf[i].render(scale=dpi / 72).to_pil().convert("RGB"))
    return imgs


def build_client():
    from vllm import LLM
    from mineru_vl_utils import MinerUClient

    kwargs = dict(
        model=MODEL,
        trust_remote_code=True,
        gpu_memory_utilization=0.85,
        max_model_len=8192,
    )
    try:
        from mineru_vl_utils import MinerULogitsProcessor

        llm = LLM(**kwargs, logits_processors=[MinerULogitsProcessor])
    except TypeError:
        # older/newer vLLM: logits_processors not a constructor arg
        llm = LLM(**kwargs)
    except ImportError:
        llm = LLM(**kwargs)
    return MinerUClient(backend="vllm-engine", vllm_llm=llm)


def main():
    pdf_path, out_dir = sys.argv[1], sys.argv[2]
    os.makedirs(out_dir, exist_ok=True)
    images = render_pdf(pdf_path)
    print(f"[run_mineru] rendered {len(images)} pages", flush=True)

    client = build_client()
    print("[run_mineru] engine ready", flush=True)

    t0 = time.time()
    for idx, img in enumerate(images):
        content = client.two_step_extract(img)
        try:
            from mineru_vl_utils.post_process import json2md

            md = json2md(content)
        except Exception:
            md = content if isinstance(content, str) else str(content)
        with open(os.path.join(out_dir, f"page_{idx}.md"), "w", encoding="utf-8") as f:
            f.write(md)
        print(f"[run_mineru] page {idx} done ({time.time()-t0:.1f}s elapsed)", flush=True)
    dt = time.time() - t0
    print(f"[run_mineru] DONE {len(images)} pages in {dt:.1f}s = {len(images)/dt:.2f} pages/s", flush=True)


if __name__ == "__main__":
    main()
