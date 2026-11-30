"""Applying per-document classes to tool results (S4, ADR-0041).

The rules live in the catalog (:class:`papaia_studio_core.catalog.DocumentClassification`);
this module applies them to one MCP tool result inside the gateway:

* The payload is the tool's ``structuredContent``. Servers that only answer
  with text content are read by parsing the first text block as JSON; the
  parsed value then replaces the text answer, so what the app receives is
  what was classified.
* Every item gets ``max(tool class, matching rule classes)``. The result label
  is the join of all item classes, *including* items the reader will not
  see: withholding must not be an oracle (ADR-0030).
* Items above the reader's clearance are removed from the list
  (``ifc_rows_withheld``); the remaining items are returned unchanged.
* When the payload cannot be parsed or an item lacks the attribute, the
  ``when_unreadable`` mode decides: ``highest_rule_class`` labels the whole
  result with at least the highest rule class (and withholds per item as far
  as items are readable), ``refuse`` fails the call with ``data_class``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from papaia_studio_core.catalog import DocumentClassification
from papaia_studio_core.classes import DataClass

__all__ = ["DocClassOutcome", "apply_document_classes", "parse_payload"]


@dataclass(frozen=True, slots=True)
class DocClassOutcome:
    """The filtered payload, its label class, withheld count and readability."""

    payload: Any
    label_class: DataClass
    withheld: int
    unreadable: bool


def parse_payload(payload: Any) -> Any:
    """The structured value of a tool result (JSON text content parsed)."""
    if isinstance(payload, dict) and set(payload) == {"content"}:
        blocks = payload["content"]
        if isinstance(blocks, list) and blocks and isinstance(blocks[0], dict):
            text = blocks[0].get("text")
            if isinstance(text, str):
                try:
                    return json.loads(text)
                except ValueError:
                    return None
        return None
    return payload


def apply_document_classes(
    rules: DocumentClassification,
    payload: Any,
    *,
    tool_class: DataClass,
    clearance: DataClass,
    tool: str | None = None,
) -> DocClassOutcome:
    """Classify and filter one tool result (see the module docstring).

    ``tool`` selects the item key when the rules map tools to keys
    (ADR-0046): ``search_documents`` lists under ``results`` while
    ``get_document`` answers with one document.
    """
    value = parse_payload(payload)
    if value is None:
        result = rules.classify_result({}, tool_class, tool=tool)
        return DocClassOutcome(None, max(result.result_class, tool_class), 0, True)
    result = rules.classify_result(value, tool_class, tool=tool)
    if not result.item_classes:
        # Nothing readable to filter: the whole value carries the result class.
        return DocClassOutcome(value, result.result_class, 0, result.unreadable)
    key = rules.items_key(tool)
    if key:
        items = value[key]
        kept = [
            item
            for item, item_class in zip(items, result.item_classes, strict=True)
            if item_class <= clearance
        ]
        withheld = len(items) - len(kept)
        filtered: Any = {**value, key: kept}
    else:
        withheld = 0 if result.item_classes[0] <= clearance else 1
        filtered = value if withheld == 0 else None
    return DocClassOutcome(filtered, result.result_class, withheld, result.unreadable)
