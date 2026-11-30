"""Model aliases bounded by the platform catalog, as 'Verwaltung' shows them (STU-04-A3).

A seeded or imported backend class above the catalog class of its route is
accepted; the gateway uses the catalog class and the list says so. A catalog
that gives the route no usable class shows the alias as closed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.services.platform_sources import model_routes, route_bound
from papaia_studio_control_plane.settings import Settings
from papaia_studio_core.model_routes import PlatformRoutes, RouteProblem

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = ROOT / "packages/core/tests/fixtures/platform-catalog/core-gateway.services.json"
PADMIN = {"roles": ("platform_admin",)}


def _model(max_class: str, route: str = "papaia-chat") -> dict[str, Any]:
    return {
        "alias": "papaia-chat",
        "backends": [
            {
                "id": "papaia-litellm",
                "base_url": "https://litellm.example.test/v1",
                "model": route,
                "location": "local",
                "max_class": max_class,
            }
        ],
    }


def _catalog(chat_class: str) -> str:
    document: dict[str, Any] = json.loads(GOLDEN.read_text("utf-8"))
    for model in document["models"]:
        if model["alias"] == "papaia-chat":
            model["max_class"] = chat_class
    return json.dumps(document)


@pytest.fixture
def settings(settings: Settings, tmp_path: Path) -> Settings:
    return settings.model_copy(update={"platform_services_file": tmp_path / "services.json"})


async def _listed(api: Any) -> dict[str, Any]:
    listed = await api.request("GET", "/api/v1/llm-models", "u-padm", claims=PADMIN)
    assert listed.status_code == 200, listed.text
    (entry,) = [m for m in listed.json() if m["alias"] == "papaia-chat"]
    return dict(entry)


async def test_a_backend_above_the_catalog_class_is_accepted_and_shown_bounded(
    api: Any, settings: Settings
) -> None:
    assert settings.platform_services_file is not None
    settings.platform_services_file.write_text(_catalog("internal"), "utf-8")
    created = await api.create_catalog_entry(
        "/api/v1/llm-models/papaia-chat", "u-padm", PADMIN, _model("confidential")
    )
    assert created.status_code == 200, created.text
    assert created.json()["max_class"] == "confidential"
    assert created.json()["platform_bound"] == "bounded"
    entry = await _listed(api)
    assert entry["platform_bound"] == "bounded"
    assert entry["platform_max_class"] == "internal"


async def test_a_backend_within_the_catalog_class_is_shown_as_such(
    api: Any, settings: Settings
) -> None:
    assert settings.platform_services_file is not None
    settings.platform_services_file.write_text(_catalog("confidential"), "utf-8")
    await api.create_catalog_entry(
        "/api/v1/llm-models/papaia-chat", "u-padm", PADMIN, _model("internal")
    )
    entry = await _listed(api)
    assert (entry["platform_bound"], entry["platform_max_class"]) == ("within", "confidential")


@pytest.mark.parametrize(
    "content",
    [None, "{not json", "unknown-route"],
    ids=["catalog-missing", "catalog-invalid", "route-missing"],
)
async def test_an_unusable_catalog_shows_the_alias_closed(
    api: Any, settings: Settings, content: str | None
) -> None:
    assert settings.platform_services_file is not None
    route = "papaia-chat"
    if content == "unknown-route":
        settings.platform_services_file.write_text(_catalog("internal"), "utf-8")
        route = "vendor-model"
    elif content is not None:
        settings.platform_services_file.write_text(content, "utf-8")
    await api.create_catalog_entry(
        "/api/v1/llm-models/papaia-chat", "u-padm", PADMIN, _model("internal", route)
    )
    entry = await _listed(api)
    assert (entry["platform_bound"], entry["platform_max_class"]) == ("closed", None)


def test_stand_alone_there_is_no_platform_bound() -> None:
    assert route_bound(None, {"model": "papaia-chat", "max_class": "confidential"}) == (
        "none",
        None,
    )
    closed = PlatformRoutes.closed(RouteProblem.MODELS_EMPTY)
    assert route_bound(closed, {"model": "papaia-chat"}) == ("closed", None)


def test_the_routes_follow_the_configured_file(ctx: AppContext) -> None:
    path = ctx.settings.platform_services_file
    assert path is not None
    routes = model_routes(ctx)
    assert routes is not None and routes.problem is RouteProblem.CATALOG_ABSENT
    path.write_text(_catalog("personal"), "utf-8")
    routes = model_routes(ctx)
    assert routes is not None
    assert routes.ceiling("papaia-chat").catalog_class == "personal"
