"""Check HTTP traffic against the control plane's committed OpenAPI document.

ADR-0018 makes ``services/control-plane/openapi.json`` the single source of
truth for the control-plane API. Every request the CLI or the builder MCP
server sends in a test goes through :class:`OpenApiContract`, which asserts:

* the method and path match an operation (path parameters are validated
  against their schemas, so an app id must be a UUID);
* every query parameter is declared and its value fits the schema;
* a JSON body is present exactly when the operation takes one, and it
  validates against the request schema (``additionalProperties: false``
  included);
* every response the fake server returns validates against the response
  schema of that status, so the fake cannot drift from the real server.

The document is re-read on every test session, so a change by the control
plane immediately shows up as a failing client test.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import httpx
from jsonschema import (
    Draft202012Validator,
    FormatChecker,
)

__all__ = ["OPENAPI_PATH", "REPO_ROOT", "Operation", "OpenApiContract", "contract"]

REPO_ROOT = next(
    p
    for p in Path(__file__).resolve().parents
    if (p / "pyproject.toml").is_file() and (p / "services").is_dir()
)
OPENAPI_PATH = REPO_ROOT / "services" / "control-plane" / "openapi.json"
_PARAM = re.compile(r"\{([^}]+)\}")


@dataclass(frozen=True, slots=True)
class Operation:
    """One OpenAPI operation with a compiled path matcher."""

    method: str
    template: str
    pattern: re.Pattern[str]
    spec: Mapping[str, Any]

    @property
    def key(self) -> str:
        """``METHOD /template`` for messages and route lists."""
        return f"{self.method} {self.template}"


def _compile(template: str) -> re.Pattern[str]:
    parts: list[str] = []
    last = 0
    for match in _PARAM.finditer(template):
        parts.append(re.escape(template[last : match.start()]))
        name = match.group(1)
        if name.endswith(":path") or name == "path":
            parts.append(f"(?P<{name.split(':')[0]}>.+)")
        else:
            parts.append(f"(?P<{name}>[^/:]+)")
        last = match.end()
    parts.append(re.escape(template[last:]))
    return re.compile("^" + "".join(parts) + "$")


def _coerce(value: str, schema: Mapping[str, Any]) -> Any:
    types = {schema.get("type")} | {s.get("type") for s in schema.get("anyOf", [])}
    if "integer" in types and value.lstrip("-").isdigit():
        return int(value)
    if "boolean" in types and value in {"true", "false"}:
        return value == "true"
    return value


class OpenApiContract:
    """Validator for requests and responses against one OpenAPI document."""

    def __init__(self, document: Mapping[str, Any]) -> None:
        self.document = document
        self._components = document.get("components", {})
        operations: list[Operation] = []
        for template, item in document["paths"].items():
            for method, spec in item.items():
                if method in {"get", "post", "put", "patch", "delete"}:
                    operations.append(Operation(method.upper(), template, _compile(template), spec))
        # Literal segments first: "/apps/{id}:fork" must not match "/apps/{id}".
        self.operations = sorted(operations, key=lambda o: -len(o.template.replace("{", "")))

    def routes(self) -> set[str]:
        """All ``METHOD /template`` keys."""
        return {o.key for o in self.operations}

    def _validator(self, schema: Mapping[str, Any]) -> Draft202012Validator:
        root = {**schema, "components": self._components}
        return Draft202012Validator(root, format_checker=FormatChecker())

    def _validate(self, value: Any, schema: Mapping[str, Any], where: str) -> None:
        errors = sorted(self._validator(schema).iter_errors(value), key=lambda e: list(e.path))
        if errors:
            first = errors[0]
            location = "/".join(str(p) for p in first.absolute_path)
            raise AssertionError(f"{where}: {first.message} at '{location}'")

    def match(self, method: str, path: str) -> tuple[Operation, dict[str, str]]:
        """The operation serving ``method path``; fails the test if there is none."""
        for op in self.operations:
            if op.method != method:
                continue
            found = op.pattern.match(path)
            if found:
                return op, {k: unquote(v) for k, v in found.groupdict().items()}
        raise AssertionError(f"{method} {path} is not a route of the control plane (openapi.json)")

    def check_request(self, request: httpx.Request) -> Operation:
        """Validate a request; returns its operation."""
        path = request.url.path
        op, path_params = self.match(request.method, path)
        declared = {p["name"]: p for p in op.spec.get("parameters", [])}
        for name, value in path_params.items():
            param = declared.get(name)
            assert param is not None and param["in"] == "path", f"{op.key}: undeclared {name}"
            self._validate(_coerce(value, param["schema"]), param["schema"], f"{op.key} {name}")
        for name, value in request.url.params.multi_items():
            param = declared.get(name)
            assert param is not None and param["in"] == "query", (
                f"{op.key}: query parameter {name!r} is not declared"
            )
            self._validate(_coerce(value, param["schema"]), param["schema"], f"{op.key} ?{name}")
        body_spec = op.spec.get("requestBody")
        content = request.content
        if body_spec is None:
            assert not content, f"{op.key} takes no request body"
        else:
            schema = body_spec["content"]["application/json"]["schema"]
            assert content, f"{op.key} needs a JSON body"
            self._validate(json.loads(content), schema, f"{op.key} body")
        return op

    def check_response(self, op: Operation, response: httpx.Response) -> None:
        """Validate a (fake) response against the declared response schema."""
        declared = op.spec.get("responses", {}).get(str(response.status_code))
        if response.status_code >= 400:  # noqa: PLR2004 - problem details are generic
            return
        assert declared is not None, f"{op.key} does not declare status {response.status_code}"
        schema = declared.get("content", {}).get("application/json", {}).get("schema")
        if schema is not None:
            self._validate(response.json(), schema, f"{op.key} response")


@cache
def contract() -> OpenApiContract:
    """The contract of the committed OpenAPI document (read once per session)."""
    return OpenApiContract(json.loads(OPENAPI_PATH.read_text(encoding="utf-8")))
