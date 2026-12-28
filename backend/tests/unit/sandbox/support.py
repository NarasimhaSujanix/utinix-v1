"""Builds probe sandboxes with short test deadlines; shared by the sandbox test modules."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from utinix_server.parser_sandbox import SandboxedExtractor, SandboxLimits

BACKEND_DIR = Path(__file__).resolve().parents[3]
PROBE = "tests.unit.sandbox.probes:probe_extractor"


def make_sandbox(factory: str = PROBE, **limits: Any) -> SandboxedExtractor:
    return SandboxedExtractor(
        factory,
        frozenset({"text/plain"}),
        name="probe",
        sys_path=(str(BACKEND_DIR),),
        limits=replace(SandboxLimits(cap_seconds=2.0, base_seconds=2.0), **limits),
    )
