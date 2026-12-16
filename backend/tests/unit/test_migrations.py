"""Migration hygiene that needs no database: one head, a linear history (backend/AGENTS.md)."""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND_DIR = Path(__file__).resolve().parents[2]


def _scripts() -> ScriptDirectory:
    return ScriptDirectory.from_config(Config(str(BACKEND_DIR / "alembic.ini")))


def test_exactly_one_head() -> None:
    heads = _scripts().get_heads()
    assert len(heads) == 1, f"migrations must have one head, found {heads}"


def test_history_is_linear() -> None:
    for revision in _scripts().walk_revisions():
        assert not revision.is_merge_point, f"{revision.revision} is a merge; rebase instead"
