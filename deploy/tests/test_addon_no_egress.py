"""The add-on runs without a route off the host and calls models only via the gateway.

STU-13, PLT-41, S-07: every network of the add-on is ``internal: true``. The
gateway reaches the platform's identity provider and model gateway, which the
core attaches to the app network; the builder MCP server reaches the gateway
on the app network. Models are called by alias with Studio's own key, which
the core makes for the aliases the manifest declares (``PAPAIA_MODEL_KEY``);
the platform's main key never reaches Studio.
"""

from __future__ import annotations

import json
import re
from importlib import resources
from typing import Any

import jsonschema
import pytest
from deploy_helpers import ADDON_DIR, iter_services, load_yaml, load_yaml_documents

from papaia_studio_core.classes import DataClass

MANIFEST = ADDON_DIR / "papaia-app.yaml"
COMPOSE = ADDON_DIR / "docker-compose.yml"
CATALOG = ADDON_DIR / "integration" / "papaia-studio" / "llm-catalog.yaml"
ALIASES = {"papaia-chat", "papaia-structured"}
#: A name the operator gives a model that reads images; the core ships none (ADR-0110).
DOCUMENTS = "papaia-documents"
#: Class of a model route in the platform catalog without an operator decision.
CATALOG_DEFAULT_CLASS = DataClass.INTERNAL


@pytest.fixture(scope="module")
def manifest() -> dict[str, Any]:
    data: dict[str, Any] = load_yaml(MANIFEST)
    return data


@pytest.fixture(scope="module")
def compose() -> dict[str, Any]:
    data: dict[str, Any] = load_yaml(COMPOSE)
    return data


def _env(compose: dict[str, Any], service: str) -> dict[str, Any]:
    env: dict[str, Any] = compose["services"][service]["environment"]
    return env


def _networks(service: dict[str, Any]) -> set[str]:
    networks = service.get("networks", [])
    return set(networks) if isinstance(networks, list) else set(networks)


# --- network ------------------------------------------------------------------


def test_no_network_has_a_route_off_the_host(compose: dict[str, Any]) -> None:
    """Network test of the ticket: no outbound route for any service."""
    networks: dict[str, dict[str, Any]] = compose["networks"]
    open_networks = sorted(
        name for name, spec in networks.items() if spec.get("internal") is not True
    )
    assert open_networks == []
    for name, service in iter_services(compose):
        assert _networks(service) <= set(networks), name
        # `none` (no interface but loopback) is the only mode allowed: `host`
        # or `container:` would share a network stack that has a route out.
        assert service.get("network_mode") in (None, "none"), name
        if service.get("network_mode") == "none":
            assert not _networks(service), name


def test_no_service_names_a_host_address(compose: dict[str, Any]) -> None:
    for name, service in iter_services(compose):
        assert "extra_hosts" not in service, name


def test_the_core_attaches_identity_provider_and_model_gateway(manifest: dict[str, Any]) -> None:
    attached = manifest["networks"]["attach"]
    assert {"keycloak", "model-gateway"} <= set(attached)


def test_the_gateway_reaches_the_identity_provider_on_the_platform_network(
    compose: dict[str, Any],
) -> None:
    env = _env(compose, "papaia-studio-gateway")
    assert env["PAPAIA_STUDIO_OIDC_ISSUER"] == "${OIDC_ISSUER}"
    assert env["PAPAIA_STUDIO_OIDC_BACKCHANNEL_ORIGIN"] == (
        "${PAPAIA_STUDIO_OIDC_BACKCHANNEL_ORIGIN:-https://keycloak:8443}"
    )
    # The provider's internal certificate comes from the core's local CA.
    assert env["SSL_CERT_FILE"] == "${PAPAIA_STUDIO_SSL_CERT_FILE:-/certs/local-ca.crt}"
    assert "papaia-studio-net" in _networks(compose["services"]["papaia-studio-gateway"])


def test_the_builder_mcp_server_reaches_the_gateway_on_the_app_network(
    compose: dict[str, Any],
) -> None:
    service = compose["services"]["papaia-studio-builder-mcp"]
    assert _networks(service) == {"papaia-studio-net"}
    env = _env(compose, "papaia-studio-builder-mcp")
    assert env["PAPAIA_STUDIO_BUILDER_GATEWAY_ORIGIN"] == "http://papaia-studio-gateway:8080"


# --- models -------------------------------------------------------------------


def _exposes_schema() -> dict[str, Any]:
    text = (
        resources.files("papaia_kit")
        .joinpath("_data/schemas/exposes.v1.schema.json")
        .read_text(encoding="utf-8")
    )
    schema: dict[str, Any] = json.loads(text)
    return schema


def test_the_manifest_declares_the_model_needs(manifest: dict[str, Any]) -> None:
    exposes = manifest["exposes"]
    jsonschema.validate(exposes, _exposes_schema())
    needs = {
        need["alias"]: need
        for entry in exposes
        for need in entry.get("models", {}).get("needs", [])
    }
    assert set(needs) == ALIASES | {DOCUMENTS}
    assert "json_schema" in needs["papaia-structured"]["features"]
    # The builder's context is never above `internal` (ADR-0008).
    assert needs["papaia-structured"]["max_class"] == "internal"
    # The models ride on the interface entry; the personal-area entry needs none.
    (entry,) = [e for e in exposes if "models" in e]
    assert entry["id"] == "papaia-studio"


def test_the_document_model_is_open_to_the_key_and_not_set_up_by_itself(
    manifest: dict[str, Any],
) -> None:
    """The key opens the name; whether pages go to a model stays a decision of two people."""
    (need,) = [
        n
        for e in manifest["exposes"]
        for n in e.get("models", {}).get("needs", [])
        if n["alias"] == DOCUMENTS
    ]
    # `document.read` asks for a schema and falls back to a JSON object.
    assert {"chat", "json_schema", "json_object"} <= set(need["features"])
    # The platform catalog lists only names of this form, and Studio closes any other route.
    assert re.fullmatch(r"papaia-[a-z0-9-]{1,40}", need["alias"])
    seed = ADDON_DIR / "integration" / "papaia-studio" / "seed" / "default" / "llm-models"
    assert not (seed / f"{DOCUMENTS}.yaml").exists()
    console = ADDON_DIR.parents[1] / "apps/console/src/features/admin/models/models.ts"
    assert f'DOCUMENT_MODEL = "{DOCUMENTS}"' in console.read_text(encoding="utf-8")


def test_models_are_called_with_the_module_key(compose: dict[str, Any]) -> None:
    env = _env(compose, "papaia-studio-gateway")
    assert env["PAPAIA_STUDIO_SECRET_LITELLM"] == "${PAPAIA_MODEL_KEY:-}"
    assert env["PAPAIA_STUDIO_BUILDER_LLM_ALIAS"] == "papaia-structured"
    assert "PAPAIA_STUDIO_BUILDER_LLM_URL" not in env


@pytest.mark.parametrize(
    "path",
    [MANIFEST, COMPOSE, ADDON_DIR / ".env.example", ADDON_DIR / "README.md", CATALOG],
    ids=lambda p: p.name,
)
def test_the_main_key_of_the_model_gateway_is_never_asked_for(path: Any) -> None:
    text = path.read_text(encoding="utf-8")
    assert "LITELLM_MASTER_KEY" not in text
    assert "PAPAIA_STUDIO_LITELLM_API_KEY" not in text


def test_the_catalog_seed_names_aliases_only(manifest: dict[str, Any]) -> None:
    (backend,) = [d for d in load_yaml_documents(CATALOG) if d["kind"] == "LlmBackend"]
    spec = backend["spec"]
    assert spec["base_url"] == "http://model-gateway:4000/v1"
    assert spec["credential_ref"] == "env:PAPAIA_STUDIO_SECRET_LITELLM"
    assert spec["models"] == {alias: alias for alias in ALIASES}
    # Not above what the manifest declares for the conversation alias, and not
    # above the default class of the platform catalog (STU-04-A3).
    needs = {
        n["alias"]: n for e in manifest["exposes"] for n in e.get("models", {}).get("needs", [])
    }
    own = DataClass(spec["max_class"])
    assert own <= DataClass(needs["papaia-chat"]["max_class"])
    assert own <= CATALOG_DEFAULT_CLASS


def test_the_seed_creates_both_aliases_without_a_second_person(manifest: dict[str, Any]) -> None:
    """STU-13-A3: with a model in the core, Studio needs no reconfiguration."""
    from papaia_studio_control_plane.api.schemas import LlmModelIn  # noqa: PLC0415

    folder = ADDON_DIR / "integration" / "papaia-studio" / "seed" / "default" / "llm-models"
    needs = {
        n["alias"]: n for e in manifest["exposes"] for n in e.get("models", {}).get("needs", [])
    }
    seeded = {}
    for path in sorted(folder.glob("*.yaml")):
        (doc,) = load_yaml_documents(path)
        model = LlmModelIn.model_validate(doc)
        assert path.stem == model.alias
        seeded[model.alias] = model
    assert set(seeded) == ALIASES
    for alias, model in seeded.items():
        (backend,) = model.backends
        assert str(backend.base_url).rstrip("/") == "http://model-gateway:4000/v1"
        assert backend.model == alias
        assert backend.api_key_ref == "env:PAPAIA_STUDIO_SECRET_LITELLM"
        assert backend.location == "local"
        assert backend.max_class <= DataClass(needs[alias]["max_class"])
        # The seed never claims more than the default class of the platform catalog.
        assert backend.max_class <= CATALOG_DEFAULT_CLASS
