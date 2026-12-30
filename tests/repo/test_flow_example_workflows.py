"""The example workflows for papaia Flow take what the app templates hand over.

``docs/guides/examples/flow-*.yaml`` promise that Studio matches the fields by
itself. That holds only while their start form has the names the templates in
``packages/blocks/src/starters.ts`` hand over.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
EXAMPLES = REPO / "docs" / "guides" / "examples"
STARTERS = (REPO / "packages" / "blocks" / "src" / "starters.ts").read_text(encoding="utf-8")
#: Example, target of the template, field that carries the link to the entry.
PAIRS = [
    ("flow-driver-order.yaml", "driver-orders", "order_link"),
    ("flow-delivery-note.yaml", "delivery-note", "note_link"),
    ("flow-driver-order-done.yaml", "driver-order-done", "order_link"),
]


def handed_over(target: str) -> tuple[set[str], str]:
    """The field names and the link field of the template's hand-over."""
    found = re.search(
        rf'process: \{{\s*target: "{target}",\s*fields: \[(.*?)\],\s*link: "(\w+)"',
        STARTERS,
        re.DOTALL,
    )
    assert found, f"no template hands over to {target}"
    return set(re.findall(r'\{ name: "(\w+)"', found[1])), found[2]


@pytest.mark.parametrize(("name", "target", "link"), PAIRS)
def test_the_example_takes_the_fields_of_the_template(name: str, target: str, link: str) -> None:
    workflow: dict[str, Any] = yaml.safe_load((EXAMPLES / name).read_text(encoding="utf-8"))
    # Studio proposes the name of the workflow as the name of the target.
    assert workflow["metadata"]["name"] == target
    schema = workflow["spec"]["triggers"][0]["input_schema"]
    fields, link_field = handed_over(target)
    assert link_field == link
    assert set(schema["properties"]) == fields | {link}
    assert link in schema["required"]


@pytest.mark.parametrize(("name", "target", "link"), PAIRS)
def test_a_person_always_decides_and_sees_the_link(name: str, target: str, link: str) -> None:
    steps = yaml.safe_load((EXAMPLES / name).read_text(encoding="utf-8"))["spec"]["steps"]
    assert steps[0]["type"] == "approval@1"
    assert "when" not in steps[0]
    assert steps[0]["outcomes"] == ["approved", "rejected"]
    assert f"${{trigger.data.{link}}}" in steps[0]["details"].values()
