"""I-9 guard (#690): ``ApprovedPatternChange`` is self-asserted, since Shield (domain) cannot
import Weave's approvals service. So outside Shield only ``utinix.weave.approvals`` (the
ChangeRequest applier) may name the ways in to the live patterns. A private registry handed to
``Shield(patterns=...)`` would skip the ChangeRequest too, so nothing outside names it."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).parents[3] / "src"
SHIELD = Path("utinix/shield")
APPROVALS = Path("utinix/weave/approvals")
# guarded name -> the packages outside Shield that may name it
GUARDED: dict[str, tuple[Path, ...]] = {
    "apply_pattern_change": (APPROVALS,),
    "ApprovedPatternChange": (APPROVALS,),
    "CustomPatternRegistry": (),
}


def _names(source: str) -> set[str]:
    """Guarded names used: imported, read, as an attribute or as a ``getattr`` string."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.alias):
            found.add(node.name.rsplit(".", 1)[-1])
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.add(node.value)
    return found & set(GUARDED)


def _violations(path: Path, source: str) -> list[str]:
    if path.is_relative_to(SHIELD):
        return []
    return [
        f"{path}: {name}"
        for name in sorted(_names(source))
        if not any(path.is_relative_to(allowed) for allowed in GUARDED[name])
    ]


def test_only_shield_and_the_change_request_applier_can_change_live_patterns() -> None:
    files = sorted(SRC.rglob("*.py"))
    assert any(f.is_relative_to(SRC / SHIELD) for f in files)  # the scan reads the real tree
    violations = [
        v for f in files for v in _violations(f.relative_to(SRC), f.read_text(encoding="utf-8"))
    ]
    assert violations == []


@pytest.mark.parametrize(
    ("path", "source"),
    [
        ("utinix/api/x.py", "from utinix.shield.api import ApprovedPatternChange"),
        ("utinix/api/x.py", "from utinix.shield import api\napi.apply_pattern_change(c)"),
        ("utinix/conduit/x.py", "f = getattr(shield_api, 'apply_pattern_change')"),
        ("utinix_server/main.py", "from utinix.shield.api import CustomPatternRegistry as R"),
        ("utinix/weave/approvals/x.py", "from utinix.shield.api import CustomPatternRegistry"),
        ("utinix/weave/x.py", "from utinix.shield.api import apply_pattern_change"),
    ],
)
def test_the_guard_catches_a_way_in_from_outside(path: str, source: str) -> None:
    assert _violations(Path(path), source)


@pytest.mark.parametrize(
    ("path", "source"),
    [
        (
            "utinix/weave/approvals/x.py",
            "from utinix.shield.api import ApprovedPatternChange, apply_pattern_change",
        ),
        ("utinix/shield/api.py", "_LIVE = CustomPatternRegistry()"),
        ("utinix/api/x.py", "from utinix.shield.api import live_patterns"),
    ],
)
def test_the_guard_lets_shield_and_the_applier_through(path: str, source: str) -> None:
    assert _violations(Path(path), source) == []
