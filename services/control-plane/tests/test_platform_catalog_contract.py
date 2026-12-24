"""A platform catalog of the current contract in the control plane (kit 0.4).

An entry may declare ``widgets``, an operator may lower an operation's class
(``data_class_declared`` keeps the provider's), and a model may have any name of
the model gateway. A reader of an older kit refuses the whole file, which takes
every platform connection and every model route away. Here the control plane
reads such a file, and what it offers is the same as without the new entry.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from papaia_kit.catalog import content_hash

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.services import platform_sources
from papaia_studio_control_plane.settings import Settings
from papaia_studio_core.classes import DataClass
from papaia_studio_core.platform_services import load_catalogue

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "docs" / "contracts" / "examples" / "platform-services.example.json"


@pytest.fixture
def settings(settings: Settings, tmp_path: Path) -> Settings:
    """The shared settings plus an issuer and a catalogue file for tenant ``acme``."""
    return settings.model_copy(
        update={
            "oidc_issuer": "https://auth.example.test/realms/papaia",
            "platform_services_file": tmp_path / "services.json",
            "platform_services_tenant": "acme",
        }
    )


def _write(ctx: AppContext, document: dict[str, Any]) -> None:
    path = ctx.settings.platform_services_file
    assert path is not None
    path.write_text(json.dumps(document), encoding="utf-8")


async def _sync(ctx: AppContext) -> int:
    async with ctx.db.session() as session:
        return await platform_sources.run_sync(ctx, session, ctx.clock())


async def _listed(api: Any) -> dict[str, dict[str, Any]]:
    response = await api.request(
        "GET", "/api/v1/platform-sources", "u-cadm", claims={"roles": ("connector_admin",)}
    )
    assert response.status_code == 200, response.text
    return {item["id"]: item for item in response.json()}


MODELS = [
    {
        "alias": alias,
        "features": ["chat", "stream"],
        "context": 8192,
        "max_class": max_class,
        "test_backend": False,
    }
    for alias, max_class in (("papaia-chat", "confidential"), ("house-model-large", "internal"))
]


def _entry() -> dict[str, Any]:
    """An add-on no part of Studio knows, with a widget and a class the operator lowered."""
    entry: dict[str, Any] = {
        "id": "probe-4711.items",
        "provider": "probe",
        "version": "1.0.0",
        "kind": "mcp",
        "state": "running",
        "trust": "addon",
        "title": {"de": "Probe-Anbindung", "en": "Probe connection"},
        "address": "http://probe-mcp:8000/mcp",
        "audience": "mcp-probe",
        "identity": ["person"],
        "operations": [
            {
                "name": "probe_read",
                "version": 1,
                "title": {"de": "Lesen", "en": "Read"},
                "via": "tools",
                "effect": "read",
                "retry": "safe",
                "input_schema": {"type": "object"},
                "output_schema": {"type": "object"},
                "data_class_max": "internal",
                "data_class_declared": "confidential",
                "rights_check": "server",
            }
        ],
        "widgets": [
            {
                "id": "items",
                "title": {"de": "Einträge", "en": "Items"},
                "operation": "probe_read",
                "input": {},
                "content_type": "list",
                "refresh": 300,
                "visible_for_roles": ["probe-user"],
            }
        ],
    }
    entry["content_hash"] = content_hash(entry)
    return entry


def _current(*extra: dict[str, Any]) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    return {**data, "services": [*data["services"], *extra], "models": MODELS}


def test_the_file_is_accepted_and_every_model_route_is_open() -> None:
    catalogue = load_catalogue(json.dumps(_current(_entry())).encode())
    assert catalogue.routes.problem is None
    assert catalogue.routes.ceiling("papaia-chat").catalog_class is DataClass.CONFIDENTIAL
    assert catalogue.routes.ceiling("house-model-large").catalog_class is DataClass.INTERNAL
    (probe,) = [s for s in catalogue.services if s.id == "probe-4711.items"]
    # The lowered class counts, the provider's declaration is for display.
    assert probe.functions[0].data_class is DataClass.INTERNAL
    assert probe.connectable


async def test_the_other_platform_connections_are_unchanged(api: Any, ctx: AppContext) -> None:
    _write(ctx, _current())
    await _sync(ctx)
    before = await _listed(api)
    assert before
    _write(ctx, _current(_entry()))
    assert await _sync(ctx) == 1
    after = await _listed(api)
    probe = after.pop("probe-4711.items")
    assert after == before
    assert probe["connectable"] is True
