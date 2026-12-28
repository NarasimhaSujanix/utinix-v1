"""Docling, PDFium and torch load only in the parser child: never in the API or worker process."""

from __future__ import annotations

import subprocess
import sys

PARSER_PACKAGES = frozenset({"docling", "docling_core", "pypdfium2", "torch"})


def test_api_and_server_main_never_import_parsers() -> None:
    code = (
        "import sys, utinix.api.lens_adapters, utinix_server.main, utinix_server.lens_worker; "
        "sys.stdout.write(' '.join(sorted({name.split('.')[0] for name in sys.modules})))"
    )
    result = subprocess.run(  # noqa: S603 - fixed argv, no shell, no external input
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True
    )
    loaded = set(result.stdout.split())
    assert {"utinix", "utinix_server"} <= loaded
    assert loaded.isdisjoint(PARSER_PACKAGES)
