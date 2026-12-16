"""The OCR lab is an experiment: it must never ship in the wheel or gate CI."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"
LAB = "src/utinix/lens/ocr_lab"


def _config() -> dict[str, Any]:
    return tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))


def test_ocr_lab_is_excluded_from_the_wheel() -> None:
    wheel = _config()["tool"]["hatch"]["build"]["targets"]["wheel"]
    assert any(LAB in pattern for pattern in wheel["exclude"])


def test_ocr_lab_is_excluded_from_lint_and_type_gates() -> None:
    config = _config()
    assert any(LAB in pattern for pattern in config["tool"]["ruff"]["extend-exclude"])
    assert any(LAB in pattern for pattern in config["tool"]["pyright"]["exclude"])


def test_ocr_lab_is_not_an_importable_package() -> None:
    lab = PYPROJECT.parent / LAB
    assert not (lab / "__init__.py").exists(), "the lab must not be importable from utinix.lens"
