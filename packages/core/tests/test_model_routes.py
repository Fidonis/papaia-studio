"""Class of each model route from the platform catalog's ``models`` block (STU-04, PLT-06).

The fixture is the platform's golden catalog of a stack with the model gateway
(see ``fixtures/platform-catalog/README.md`` for its source commit).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from papaia_studio_core.catalog import LlmLocation, LlmModelEntry
from papaia_studio_core.classes import DataClass
from papaia_studio_core.model_routes import PlatformRoutes, RouteCeiling, RouteProblem
from papaia_studio_core.platform_services import load_catalogue
from papaia_studio_core.policy import route_llm
from papaia_studio_core.presets import load_preset

GOLDEN = Path(__file__).parent / "fixtures" / "platform-catalog" / "core-gateway.services.json"


def _golden() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(GOLDEN.read_text("utf-8"))
    return data


def _chat(value: Any) -> dict[str, Any]:
    document = _golden()
    for model in document["models"]:
        if model["alias"] == "papaia-chat":
            model["max_class"] = value
    return document


def test_the_golden_catalog_gives_every_alias_its_class() -> None:
    routes = PlatformRoutes.from_catalog(_golden())
    assert dict(routes.classes) == {
        "papaia-chat": DataClass.CONFIDENTIAL,
        "papaia-embed": DataClass.INTERNAL,
        "papaia-structured": DataClass.PERSONAL,
        "papaia-vision": DataClass.INTERNAL,
    }
    assert routes.problem is None
    assert routes.ceiling("papaia-chat") == RouteCeiling("papaia-chat", DataClass.CONFIDENTIAL)


def test_the_mirrored_catalog_carries_the_routes() -> None:
    catalogue = load_catalogue(GOLDEN.read_bytes())
    assert catalogue.routes.ceiling("papaia-structured").catalog_class is DataClass.PERSONAL


@pytest.mark.parametrize(
    ("backend", "catalog", "effective"),
    [
        (DataClass.CONFIDENTIAL, DataClass.INTERNAL, DataClass.INTERNAL),
        (DataClass.INTERNAL, DataClass.CONFIDENTIAL, DataClass.INTERNAL),
        (DataClass.PROFESSIONAL_SECRET, DataClass.EMPLOYEE, DataClass.EMPLOYEE),
        (DataClass.PUBLIC, DataClass.SPECIAL, DataClass.PUBLIC),
    ],
)
def test_the_effective_class_is_the_lower_of_both(
    backend: DataClass, catalog: DataClass, effective: DataClass
) -> None:
    assert RouteCeiling("papaia-chat", catalog).bound(backend) is effective


@pytest.mark.parametrize(
    ("document", "problem"),
    [
        (None, RouteProblem.CATALOG_ABSENT),
        ({"format": "papaia.platform-services/1"}, RouteProblem.MODELS_MISSING),
        ({"models": []}, RouteProblem.MODELS_EMPTY),
        ({"models": "papaia-chat"}, RouteProblem.CATALOG_INVALID),
        ({"models": [["papaia-chat"]]}, RouteProblem.CATALOG_INVALID),
        ({"models": [{"max_class": "internal"}]}, RouteProblem.CATALOG_INVALID),
    ],
)
def test_an_unusable_catalog_closes_every_route(
    document: dict[str, Any] | None, problem: RouteProblem
) -> None:
    routes = PlatformRoutes.from_catalog(document)
    assert routes.problem is problem
    ceiling = routes.ceiling("papaia-chat")
    assert ceiling.closed and ceiling.problem is problem
    assert ceiling.bound(DataClass.PUBLIC) is None


@pytest.mark.parametrize(
    ("value", "problem"),
    [
        ("bogus", RouteProblem.CLASS_UNKNOWN),
        ("", RouteProblem.CLASS_UNKNOWN),
        ("Confidential", RouteProblem.CLASS_UNKNOWN),
        (" internal", RouteProblem.CLASS_UNKNOWN),
        (3, RouteProblem.CLASS_UNKNOWN),
        (None, RouteProblem.CLASS_MISSING),
    ],
)
def test_a_class_that_is_not_exactly_on_the_scale_closes_the_route(
    value: Any, problem: RouteProblem
) -> None:
    routes = PlatformRoutes.from_catalog(_chat(value))
    ceiling = routes.ceiling("papaia-chat")
    assert ceiling == RouteCeiling("papaia-chat", None, problem)
    assert ceiling.bound(DataClass.PUBLIC) is None
    # The other routes keep their class.
    assert routes.ceiling("papaia-embed").catalog_class is DataClass.INTERNAL


def test_an_entry_without_max_class_closes_its_route() -> None:
    document = _golden()
    for model in document["models"]:
        if model["alias"] == "papaia-chat":
            del model["max_class"]
    ceiling = PlatformRoutes.from_catalog(document).ceiling("papaia-chat")
    assert ceiling.problem is RouteProblem.CLASS_MISSING


def test_a_route_the_block_does_not_list_is_closed() -> None:
    routes = PlatformRoutes.from_catalog(_golden())
    assert routes.ceiling("vendor-model").problem is RouteProblem.ROUTE_MISSING
    assert routes.ceiling("Papaia-Chat").closed


def test_an_alias_listed_twice_takes_the_lower_class_and_a_broken_twin_closes_it() -> None:
    document = _golden()
    twin = {"alias": "papaia-chat", "features": ["chat"], "context": 8192}
    document["models"].append({**twin, "max_class": "public"})
    assert PlatformRoutes.from_catalog(document).classes["papaia-chat"] is DataClass.PUBLIC
    document["models"].append({**twin, "max_class": "bogus"})
    assert PlatformRoutes.from_catalog(document).ceiling("papaia-chat").closed


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.pop("models"),
        lambda d: d["models"][0].pop("max_class"),
        lambda d: d["models"][0].update(max_class="Confidential"),
        lambda d: d["models"][0].update(max_class="bogus"),
        lambda d: d["models"][0].update(max_class=""),
        lambda d: d["models"][0].update(unexpected=True),
    ],
    ids=["models-missing", "class-missing", "wrong-case", "bogus", "empty", "unknown-field"],
)
def test_the_kit_rejects_such_a_catalog_as_a_whole(mutate: Any) -> None:
    document = _golden()
    mutate(document)
    with pytest.raises(ValueError, match=r"models|\(root\)"):
        load_catalogue(json.dumps(document).encode("utf-8"))


def test_routing_never_picks_a_closed_route() -> None:
    preset = load_preset()
    closed = LlmModelEntry("a", LlmLocation.LOCAL, DataClass.PROFESSIONAL_SECRET, closed=True)
    open_ = LlmModelEntry("b", LlmLocation.LOCAL, DataClass.INTERNAL)
    assert route_llm([closed], DataClass.PUBLIC, preset).model is None
    assert route_llm([closed, open_], DataClass.PUBLIC, preset).model == open_
