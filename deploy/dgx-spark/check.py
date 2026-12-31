"""Put one document through the running stack, and optionally ask a question about it.

    python check.py scan.pdf
    python check.py scan.pdf "What is the escalation time for a safety complaint?"

The same steps as the Admin app's Knowledge upload: store the file, wait for the virus scan, read
it (OCR for a scan or handwriting), index it, then ask in Chat. Standard library only. Works with
the development user only, before sign-in is configured. Set `UTINIX_ORG_ID` as the stack has it:
the file goes to that organisation's first collection.
"""

from __future__ import annotations

import json
import mimetypes
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

import stack  # stack.py, next to this file

ADMIN = f"http://127.0.0.1:{os.environ.get('UTINIX_ADMIN_PORT', '18101')}"
CHAT = f"http://127.0.0.1:{os.environ.get('UTINIX_CHAT_PORT', '18100')}"
COLLECTION = stack.collection(stack.organisation(os.environ))  # the one `stack.py setup` made
WAIT_SECONDS = 1800  # a long scan at a few seconds a page


def call(url: str, body: bytes | None = None, headers: dict[str, str] | None = None) -> Any:
    request = urllib.request.Request(url, data=body, headers=headers or {})
    try:
        return urllib.request.urlopen(request, timeout=600)
    except urllib.error.HTTPError as error:
        raise SystemExit(f"{url}: {error.code} {error.read().decode()}") from None


def post(url: str, body: dict[str, Any], **headers: str) -> Any:
    sent = {"Content-Type": "application/json"}
    sent |= {name.replace("_", "-"): value for name, value in headers.items()}
    return call(url, json.dumps(body).encode(), sent)


def upload(path: Path) -> str:
    boundary = uuid.uuid4().hex
    kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
        f'filename="{path.name}"\r\nContent-Type: {kind}\r\n\r\n'
    )
    body = head.encode() + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    form = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    return json.load(call(f"{ADMIN}/admin/v1/uploads", body, form))["object_ref"]


def ingest(path: Path) -> dict[str, Any]:
    ask = {"collection_id": COLLECTION, "object_ref": upload(path), "filename": path.name}
    job = json.load(post(f"{ADMIN}/admin/v1/ingestions", ask, Idempotency_Key=uuid.uuid4().hex))
    started, state = time.monotonic(), ""
    while time.monotonic() - started < WAIT_SECONDS:
        job = json.load(call(f"{ADMIN}/admin/v1/ingestions/{job['job_id']}"))
        if job["state"] != state:
            state = job["state"]
            print(f"  {time.monotonic() - started:6.1f} s  {state}")
        # "failed" with a retryable reason is not the end: the virus scan was still pending, or a
        # model server was busy, and the worker tries again.
        again = state == "failed" and any(f["retryable"] for f in job["failures"])
        if state not in ("pending", "running") and not again:
            return job
        time.sleep(1)
    raise SystemExit(f"Still {state} after {WAIT_SECONDS} s.")


def ask(question: str) -> None:
    chat = json.load(post(f"{CHAT}/api/v1/chats", {"title": "Stack check"}))["id"]
    answer = post(f"{CHAT}/api/v1/chats/{chat}/messages", {"content": question})
    for line in answer:
        print("  " + line.decode().rstrip()) if line.strip() else None


def main() -> None:
    if len(sys.argv) not in (2, 3):
        raise SystemExit(__doc__)
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]  # a Windows console
    print(f"Upload {sys.argv[1]}")
    job = ingest(Path(sys.argv[1]))
    print(json.dumps(job, indent=2))
    if job["state"] != "succeeded":
        raise SystemExit("The document is not searchable.")
    if len(sys.argv) == 3:
        print(f"Ask: {sys.argv[2]}")
        ask(sys.argv[2])


if __name__ == "__main__":
    main()
