"""Hardened YAML loading for manifests and presets.

PyYAML's safe loader is safe against code execution but still accepts two
things that matter for governance documents:

* aliases, which allow exponential expansion ("billion laughs") once the
  document is walked by a validator, and
* duplicate mapping keys, where the last one silently wins, so a second
  ``constraints:`` block could replace the first one unnoticed.

Both are rejected here. The loader also records the source line of every key
path so that validation errors can point at the offending line.
"""

from __future__ import annotations

from typing import Any

import yaml

__all__ = ["LineIndex", "YamlDocumentError", "load_yaml_document"]

LineIndex = dict[tuple[str | int, ...], int]


class YamlDocumentError(ValueError):
    """YAML syntax or structure error with an optional 1-based line."""

    def __init__(self, message: str, line: int | None) -> None:
        super().__init__(message)
        self.line = line


class _StrictLoader(yaml.SafeLoader):
    def compose_node(self, parent: yaml.Node | None, index: int) -> yaml.Node | None:
        if self.check_event(yaml.AliasEvent):
            event = self.peek_event()  # type: ignore[no-untyped-call]
            raise yaml.composer.ComposerError(
                None, None, "YAML aliases are not allowed", event.start_mark
            )
        return super().compose_node(parent, index)

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen: set[Any] = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            try:
                duplicate = key in seen
            except TypeError as exc:
                raise yaml.constructor.ConstructorError(
                    None, None, "mapping keys must be scalars", key_node.start_mark
                ) from exc
            if duplicate:
                raise yaml.constructor.ConstructorError(
                    None, None, f"duplicate key {key!r}", key_node.start_mark
                )
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


def _line_index(node: yaml.Node | None) -> LineIndex:
    index: LineIndex = {}

    def walk(current: yaml.Node, path: tuple[str | int, ...]) -> None:
        index.setdefault(path, current.start_mark.line + 1)
        if isinstance(current, yaml.MappingNode):
            for key_node, value_node in current.value:
                key = str(key_node.value)
                index[(*path, key)] = key_node.start_mark.line + 1
                walk(value_node, (*path, key))
        elif isinstance(current, yaml.SequenceNode):
            for position, item in enumerate(current.value):
                walk(item, (*path, position))

    if node is not None:
        walk(node, ())
    return index


def load_yaml_document(text: str) -> tuple[Any, LineIndex]:
    """Load exactly one YAML document; return the data and its line index."""
    loader = _StrictLoader(text)
    try:
        node = loader.get_single_node()
        data = loader.construct_document(node) if node is not None else None
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        line = mark.line + 1 if mark is not None else None
        problem = getattr(exc, "problem", None) or str(exc)
        raise YamlDocumentError(f"YAML error: {problem}", line) from exc
    finally:
        loader.dispose()
    return data, _line_index(node)
