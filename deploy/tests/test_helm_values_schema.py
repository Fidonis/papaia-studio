"""The chart's default values satisfy its own values schema.

``helm lint --strict`` and ``helm template`` refuse values the schema does not
declare, so a new block in ``values.yaml`` without a matching schema entry
breaks every install. This check runs without helm or docker, so the deploy
tests catch the mismatch on any machine.
"""

from __future__ import annotations

import copy
import json
from typing import Any

import jsonschema
import pytest
from deploy_helpers import HELM_DIR, load_yaml

SCHEMA_FILE = HELM_DIR / "values.schema.json"
VALUES_FILE = HELM_DIR / "values.yaml"

HANDOVER_ON = {
    "enabled": True,
    "dataUrl": "https://data.example.com",
    "tokenEndpoint": "https://idp.example.com/realms/example/protocol/openid-connect/token",
    "clientId": "papaia-studio-data",
    "clientSecretRef": "env:PAPAIA_STUDIO_SECRET_DATA",
}


@pytest.fixture(scope="module")
def schema() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
    jsonschema.Draft7Validator.check_schema(data)
    return data


@pytest.fixture(scope="module")
def values() -> dict[str, Any]:
    data: dict[str, Any] = load_yaml(VALUES_FILE)
    return data


def _errors(values: dict[str, Any], schema: dict[str, Any]) -> list[str]:
    validator = jsonschema.Draft7Validator(schema)
    return [
        f"/{'/'.join(str(part) for part in error.absolute_path)}: {error.message}"
        for error in validator.iter_errors(values)
    ]


def test_default_values_match_the_schema(values: dict[str, Any], schema: dict[str, Any]) -> None:
    assert _errors(values, schema) == []


def test_every_top_level_block_is_declared(values: dict[str, Any], schema: dict[str, Any]) -> None:
    assert schema["additionalProperties"] is False
    assert sorted(set(values) - set(schema["properties"])) == []


def test_schema_refuses_unknown_blocks(values: dict[str, Any], schema: dict[str, Any]) -> None:
    """Guard: the validator really applies ``additionalProperties: false``."""
    changed = copy.deepcopy(values)
    changed["undeclaredBlock"] = {}
    assert _errors(changed, schema)


def test_enabled_data_handover_matches_the_schema(
    values: dict[str, Any], schema: dict[str, Any]
) -> None:
    changed = copy.deepcopy(values)
    changed["dataHandover"].update(HANDOVER_ON)
    assert _errors(changed, schema) == []


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("dataUrl", ""),
        ("tokenEndpoint", ""),
        ("tokenEndpoint", "http://idp.example.com/token"),
        ("clientId", ""),
        ("clientSecretRef", ""),
        ("clientSecretRef", "plain-secret"),
        ("audience", ""),
        ("issuer", "idp.example.com"),
        ("unknownSetting", "x"),
    ],
)
def test_schema_refuses_an_incomplete_data_handover(
    values: dict[str, Any], schema: dict[str, Any], key: str, value: str
) -> None:
    """Mirrors the gateway's start-up check, so the chart fails before the pod does."""
    changed = copy.deepcopy(values)
    changed["dataHandover"].update(HANDOVER_ON)
    changed["dataHandover"][key] = value
    assert _errors(changed, schema)
