"""Studio in the personal area: the ``kind: me`` entry and the declaration (S-23, PLT-57, ME-20).

The personal area takes address, base path and audience of Studio's module
API from the ``exposes`` entry of kind ``me`` and renders from the manifest's
``personal_settings:``. The control plane answers from the same declaration
(``papaia_studio_control_plane.services.me_declaration.DECLARATION``), so the
two must never differ.
"""

from __future__ import annotations

import json
from importlib import resources
from typing import Any

import jsonschema
import pytest
from deploy_helpers import ADDON_DIR, load_yaml

from papaia_studio_control_plane.services.me_declaration import BASE_PATH, DECLARATION

MANIFEST = ADDON_DIR / "papaia-app.yaml"
COMPOSE = ADDON_DIR / "docker-compose.yml"


@pytest.fixture(scope="module")
def manifest() -> dict[str, Any]:
    data: dict[str, Any] = load_yaml(MANIFEST)
    return data


def _me_entry(manifest: dict[str, Any]) -> dict[str, Any]:
    entries: list[dict[str, Any]] = [e for e in manifest["exposes"] if e["kind"] == "me"]
    (entry,) = entries
    return entry


def test_the_me_entry_names_studios_own_audience(manifest: dict[str, Any]) -> None:
    schema = json.loads(
        resources.files("papaia_kit")
        .joinpath("_data/schemas/exposes.v1.schema.json")
        .read_text(encoding="utf-8")
    )
    jsonschema.validate(manifest["exposes"], schema)
    entry = _me_entry(manifest)
    assert entry["id"] == "studio.me" == DECLARATION["exposes"]
    assert entry["audience"] == "papaia-studio-me"
    assert entry["identity"] == ["person"]
    assert entry["address"] == {"service": "papaia-studio-gateway", "port": 8080, "path": BASE_PATH}
    # No role, model or delegation rides on the personal-area entry (least privilege).
    assert not {"roles", "models", "delegation"} & set(entry)


def test_the_manifest_declares_what_the_control_plane_serves(manifest: dict[str, Any]) -> None:
    assert manifest["personal_settings"] == DECLARATION


def test_every_path_of_the_declaration_lies_below_the_entry(manifest: dict[str, Any]) -> None:
    base = _me_entry(manifest)["address"]["path"]
    data = DECLARATION["data"]
    paths = [data["summary"], data["export"]] + [
        c["erasure_endpoint"] for c in data["categories"] if "erasure_endpoint" in c
    ]
    assert all(p.startswith(base + "/data/") for p in paths)


def test_the_gateway_serves_the_section() -> None:
    gateway = load_yaml(COMPOSE)["services"]["papaia-studio-gateway"]["environment"]
    assert gateway["PAPAIA_STUDIO_ME_ENABLED"] == "true"
    # Address and audience come from the entry; the gateway is not told another one.
    assert "PAPAIA_STUDIO_ME_AUDIENCE" not in gateway
