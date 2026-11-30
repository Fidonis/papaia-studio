"""A model backend's class is read strictly in the control plane (unknown = no route).

Seed, config-as-code and the typed route take a backend class only when it is
exactly a name of the scale; ``bogus``, ``""``, ``Confidential`` and a missing
value are refused. A stored row that still holds such a value (written before
this check, or by hand) gives its alias no route: the catalog view marks it
closed and 'Verwaltung' shows it closed, never the highest class.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from papaia_studio_control_plane.api.schemas import LlmModelIn
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import LlmModel
from papaia_studio_control_plane.services.catalog import llm_model_entry
from papaia_studio_control_plane.services.catalog_seed import apply_seed_dir
from papaia_studio_control_plane.services.platform_sources import route_bound
from papaia_studio_core.classes import DataClass
from papaia_studio_core.model_routes import PlatformRoutes
from papaia_studio_core.policy import route_llm
from papaia_studio_core.presets import load_preset

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = ROOT / "packages/core/tests/fixtures/platform-catalog/core-gateway.services.json"
INTERNAL = {"Authorization": "Bearer " + "i" * 40}
PADMIN = {"roles": ("platform_admin",)}
#: ``None``: the field is left out.
BAD: tuple[str | None, ...] = ("bogus", "", "Confidential", None)


def _backend(value: str | None) -> dict[str, Any]:
    backend: dict[str, Any] = {
        "id": "papaia-litellm",
        "base_url": "https://litellm.example.test/v1",
        "model": "papaia-chat",
        "location": "local",
    }
    if value is not None:
        backend["max_class"] = value
    return backend


def _routes() -> PlatformRoutes:
    document: dict[str, Any] = json.loads(GOLDEN.read_text("utf-8"))
    return PlatformRoutes.from_catalog(document)


@pytest.mark.parametrize("value", BAD)
def test_the_typed_route_and_config_as_code_refuse_an_unknown_class(value: str | None) -> None:
    with pytest.raises(ValidationError):
        LlmModelIn.model_validate({"alias": "papaia-chat", "backends": [_backend(value)]})


@pytest.mark.parametrize("value", BAD)
def test_a_stored_unknown_class_gives_no_route(value: str | None) -> None:
    """Regression: the lenient parser made ``bogus`` and ``""`` the highest class."""
    row = LlmModel(
        alias="papaia-chat",
        backends=[_backend(value)],
        location="local",
        max_class="" if value is None else value,
        required_groups=[],
    )
    entry = llm_model_entry(row)
    assert entry.closed
    assert route_llm([entry], DataClass.PUBLIC, load_preset()).model is None


def test_a_stored_known_class_still_routes() -> None:
    row = LlmModel(
        alias="papaia-chat",
        backends=[_backend("internal")],
        location="local",
        max_class="internal",
        required_groups=["staff"],
    )
    entry = llm_model_entry(row)
    assert not entry.closed
    assert entry.max_class is DataClass.INTERNAL
    assert entry.required_groups == frozenset({"staff"})


@pytest.mark.parametrize("value", BAD)
def test_the_platform_bound_of_an_unknown_backend_class_is_closed(value: str | None) -> None:
    assert route_bound(_routes(), _backend(value)) == ("closed", None)


async def test_the_seed_skips_a_model_with_an_unknown_class(
    api: Any, ctx: AppContext, tmp_path: Path
) -> None:
    root = tmp_path / "seed"
    folder = root / "acme" / "llm-models"
    folder.mkdir(parents=True)
    for name, value in (
        ("bogus", "bogus"),
        ("empty", ""),
        ("cased", "Confidential"),
        ("good", "internal"),
    ):
        (folder / f"{name}.yaml").write_text(
            "backends:\n  - {id: gw, base_url: 'https://litellm.example.test/v1', "
            f"model: papaia-chat, location: local, max_class: '{value}'}}\n",
            encoding="utf-8",
        )
    (folder / "missing.yaml").write_text(
        "backends:\n  - {id: gw, base_url: 'https://litellm.example.test/v1', "
        "model: papaia-chat, location: local}\n",
        encoding="utf-8",
    )
    result = await apply_seed_dir(ctx, root)
    assert result.applied == ["acme/llm-models/good"]
    assert sorted(result.failed) == [
        "acme/llm-models/bogus",
        "acme/llm-models/cased",
        "acme/llm-models/empty",
        "acme/llm-models/missing",
    ]
    bundle = await api.client.get(
        "/internal/v1/policy-bundle", params={"tenant": "acme"}, headers=INTERNAL
    )
    assert bundle.status_code == 200, bundle.text
    assert [m["alias"] for m in bundle.json()["llm_models"]] == ["good"]
