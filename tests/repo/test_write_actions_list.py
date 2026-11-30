"""``ui/write-actions.yaml``: every writing action of the list has exactly one class (PLT-59-A1)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from papaia_studio_core.write_actions import WriteAction, WriteClass

ROOT = Path(__file__).resolve().parents[2]
LIST = ROOT / "ui" / "write-actions.yaml"


def _actions() -> list[dict[str, Any]]:
    document = yaml.safe_load(LIST.read_text(encoding="utf-8"))
    assert document["version"] == 1
    actions: list[dict[str, Any]] = document["actions"]
    return actions


def test_no_action_is_unclassified() -> None:
    actions = _actions()
    assert actions
    ids = [a["id"] for a in actions]
    assert len(ids) == len(set(ids))
    for action in actions:
        assert set(action) == {"id", "action", "surface", "class"}, action["id"]
        assert action["class"] in {c.value for c in WriteClass}, action["id"]


def test_the_list_follows_the_declaration_rules() -> None:
    """The listed connection classes are what a declaration of that kind yields."""
    by_id = {a["id"]: a["class"] for a in _actions()}
    examples = {
        "connection.write.reversible": {"effect": "write", "undo": "remove_tag"},
        "connection.write": {"effect": "write"},
        "connection.send": {"effect": "send"},
        "connection.delete": {"effect": "delete"},
    }
    for action_id, declaration in examples.items():
        assert by_id[action_id] == WriteAction.model_validate(declaration).write_class.value
