"""Config-as-code: a model backend's class is read strictly (unknown = no route).

The check of a document refuses an unknown, empty or wrongly cased class. The
catalog view built from documents (used for local checks before an upload)
reads the same way: such a backend gives its alias no route, never the
highest class, which for a route would be the widest ceiling.
"""

from __future__ import annotations

from typing import Any

import pytest

from papaia_studio_cli.configdocs import ConfigError, catalog_from_documents, load_documents
from papaia_studio_core.classes import DataClass
from papaia_studio_core.policy import route_llm
from papaia_studio_core.presets import load_preset

#: ``None``: the field is left out.
BAD: tuple[str | None, ...] = ("bogus", "", "Confidential", None)


def _class_field(value: str | None) -> str:
    return "" if value is None else f", max_class: '{value}'"


def _model_doc(value: str | None) -> str:
    return (
        "apiVersion: papaia-studio/v1\nkind: LlmModel\nmetadata: {name: default}\n"
        "spec: {backends: [{location: local" + _class_field(value) + "}]}\n"
    )


def _backend_doc(value: str | None) -> str:
    return (
        "apiVersion: papaia-studio/v1\nkind: LlmBackend\nmetadata: {name: local}\n"
        "spec: {location: local" + _class_field(value) + ", models: {default: m1}}\n"
    )


def _raw_model(value: str | None) -> dict[str, Any]:
    backend: dict[str, Any] = {"location": "local"}
    if value is not None:
        backend["max_class"] = value
    return {"kind": "LlmModel", "metadata": {"name": "default"}, "spec": {"backends": [backend]}}


def _raw_backend(value: str | None) -> dict[str, Any]:
    spec: dict[str, Any] = {"location": "local", "models": {"default": "m1"}}
    if value is not None:
        spec["max_class"] = value
    return {"kind": "LlmBackend", "metadata": {"name": "local"}, "spec": spec}


@pytest.mark.parametrize("value", BAD)
def test_the_document_check_refuses_an_unknown_class(value: str | None) -> None:
    with pytest.raises(ConfigError, match="max_class must be one of the data classes"):
        load_documents(_model_doc(value), "models.yaml")
    with pytest.raises(ConfigError, match="max_class must be one of the data classes"):
        load_documents(_backend_doc(value), "backends.yaml")


@pytest.mark.parametrize("value", BAD)
@pytest.mark.parametrize("raw", [_raw_model, _raw_backend], ids=["LlmModel", "LlmBackend"])
def test_the_catalog_view_gives_an_unknown_class_no_route(raw: Any, value: str | None) -> None:
    """Regression: the lenient parser made ``bogus`` and ``""`` the highest class."""
    entry = catalog_from_documents([raw(value)]).llm_models["default"]
    assert entry.closed
    preset = load_preset()
    assert route_llm([entry], DataClass.PUBLIC, preset).model is None


def test_a_known_class_still_routes() -> None:
    entry = catalog_from_documents([_raw_model("internal")]).llm_models["default"]
    assert not entry.closed
    assert entry.max_class is DataClass.INTERNAL
    assert route_llm([entry], DataClass.INTERNAL, load_preset()).model is entry
