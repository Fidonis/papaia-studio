"""The shipped migrations form one linear chain with unique revision ids."""

from __future__ import annotations

import ast
from collections import Counter

from alembic.config import Config
from alembic.script import ScriptDirectory

from papaia_studio_control_plane.migrations import MIGRATIONS_DIR


def _declared_revisions() -> list[tuple[str, str | None]]:
    """``(revision, down_revision)`` as written in each file (Alembic hides duplicates)."""
    found: list[tuple[str, str | None]] = []
    for path in sorted((MIGRATIONS_DIR / "versions").glob("*.py")):
        values: dict[str, str | None] = {}
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            if (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and node.target.id in {"revision", "down_revision"}
                and node.value is not None
            ):
                values[node.target.id] = ast.literal_eval(node.value)
        found.append((str(values["revision"]), values.get("down_revision")))
    return found


def test_revision_ids_are_unique() -> None:
    """Two files with the same revision id would make upgrades fail after a merge."""
    counts = Counter(rev for rev, _ in _declared_revisions())
    assert [rev for rev, n in counts.items() if n > 1] == []


def test_each_revision_has_one_successor_and_the_file_name_matches() -> None:
    """No two migrations branch off the same parent; the file prefix names the revision."""
    parents = Counter(down for _, down in _declared_revisions())
    assert [down for down, n in parents.items() if n > 1] == []
    for path in (MIGRATIONS_DIR / "versions").glob("*.py"):
        prefix = path.name.split("_", 1)[0]
        assert f'revision: str = "{prefix}"' in path.read_text(encoding="utf-8"), path.name


def test_single_head() -> None:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.set_main_option("path_separator", "os")
    config.set_main_option("version_locations", str(MIGRATIONS_DIR / "versions"))
    assert len(ScriptDirectory.from_config(config).get_heads()) == 1
