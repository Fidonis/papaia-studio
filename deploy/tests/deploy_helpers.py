"""Paths and loaders shared by the deployment artefact tests."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml

DEPLOY_DIR = Path(__file__).resolve().parent.parent
COMPOSE_DIR = DEPLOY_DIR / "compose"
ADDON_DIR = DEPLOY_DIR / "papaia-addon"
HELM_DIR = DEPLOY_DIR / "helm" / "papaia-studio"
CONFIG_EXAMPLES_DIR = DEPLOY_DIR / "config-examples"


def load_yaml(path: Path) -> Any:
    """Load one YAML document (merge keys and anchors resolved by PyYAML)."""
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def load_yaml_documents(path: Path) -> list[dict[str, Any]]:
    """Load every non-empty document of a multi-document YAML file."""
    with path.open(encoding="utf-8") as handle:
        return [doc for doc in yaml.safe_load_all(handle) if doc is not None]


def iter_services(compose: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield ``(name, service)`` for every service of a Compose file."""
    services: dict[str, dict[str, Any]] = compose["services"]
    yield from services.items()


def schema_errors(value: Any, schema: dict[str, Any], where: str = "$") -> list[str]:  # noqa: PLR0912 - one branch per keyword
    """Validate ``value`` against the small JSON Schema subset the fixtures use.

    The deployment tests run in the root environment without a JSON Schema
    library, and the local schema copies need only ``type``, ``enum``,
    ``required``, ``properties``, ``additionalProperties: false``, ``items``,
    ``pattern`` and the length and item-count bounds. An unsupported keyword
    is an error, so a schema can never silently validate less than it says.
    """
    supported = {
        "$schema", "$comment", "type", "enum", "required", "properties",
        "additionalProperties", "items", "pattern", "minLength", "maxLength",
        "minItems", "maxItems",
    }  # fmt: skip
    unknown = set(schema) - supported
    if unknown:
        return [f"{where}: unsupported schema keywords {sorted(unknown)}"]
    errors: list[str] = []
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{where}: {value!r} not in {schema['enum']}")
    kind = schema.get("type")
    if kind == "object":
        if not isinstance(value, dict):
            return [*errors, f"{where}: expected an object"]
        properties: dict[str, Any] = schema.get("properties", {})
        errors += [
            f"{where}: missing {key}" for key in schema.get("required", []) if key not in value
        ]
        if schema.get("additionalProperties") is False:
            errors += [f"{where}: unexpected {key}" for key in value if key not in properties]
        for key, sub in properties.items():
            if key in value:
                errors += schema_errors(value[key], sub, f"{where}.{key}")
    elif kind == "array":
        if not isinstance(value, list):
            return [*errors, f"{where}: expected an array"]
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get(
            "maxItems", len(value)
        ):
            errors.append(f"{where}: {len(value)} items outside the bounds")
        for index, item in enumerate(value):
            errors += schema_errors(item, schema.get("items", {}), f"{where}[{index}]")
    elif kind == "string":
        if not isinstance(value, str):
            return [*errors, f"{where}: expected a string"]
        if len(value) < schema.get("minLength", 0) or len(value) > schema.get(
            "maxLength", len(value)
        ):
            errors.append(f"{where}: length outside the bounds")
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            errors.append(f"{where}: {value!r} does not match {schema['pattern']}")
    elif kind is not None:
        errors.append(f"{where}: unsupported type {kind}")
    return errors


_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def interpolate(text: str, env: dict[str, str]) -> str:
    """Compose interpolation of ``${A}``, ``${A:-x}``, ``${A-x}``, ``${A:+x}`` and ``${A+x}``.

    Nested expressions in the alternative are resolved too; ``$$`` stays an
    escaped ``$``. Enough to render the shipped Compose files in tests
    without a Docker client.
    """
    out: list[str] = []
    i = 0
    while i < len(text):
        if text.startswith("$$", i):
            out.append("$$")
            i += 2
            continue
        if not text.startswith("${", i):
            out.append(text[i])
            i += 1
            continue
        depth, j = 1, i + 2
        while depth:
            if text.startswith("${", j):
                depth, j = depth + 1, j + 2
                continue
            depth -= text[j] == "}"
            j += 1
        out.append(_expression(text[i + 2 : j - 1], env))
        i = j
    return "".join(out)


def _expression(body: str, env: dict[str, str]) -> str:
    name = _NAME.match(body)
    assert name is not None, body
    var, rest = name.group(0), body[name.end() :]
    value = env.get(var)
    for op in (":-", "-", ":+", "+"):
        if rest.startswith(op):
            alternative = interpolate(rest[len(op) :], env)
            empty_counts = op.startswith(":")
            present = value is not None and (value != "" or not empty_counts)
            if op.endswith("-"):
                return value if present and value is not None else alternative
            return alternative if present else ""
    assert rest in {"", "?"} or rest.startswith(("?", ":?")), body
    return value or ""
