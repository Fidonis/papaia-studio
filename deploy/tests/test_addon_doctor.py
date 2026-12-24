"""The add-on action ``doctor`` (BE-26, STU-25-A8): ``papaia-ctl addon run papaia-studio doctor``.

It runs ``doctor studio_app_domain`` in a one-shot container of the gateway
image: read-only, no secret, no credential, on the app network only (where
the core attaches its edge proxy), with the core's catalog mounted read-only.
How Studio stands with Flow and Data it asks the gateway, which alone is on
their networks (ADR-0091).
"""

from __future__ import annotations

import tomllib
from typing import Any

import pytest
from deploy_helpers import ADDON_DIR, DEPLOY_DIR, load_yaml

MANIFEST = ADDON_DIR / "papaia-app.yaml"
COMPOSE = ADDON_DIR / "docker-compose.yml"
GATEWAY_PYPROJECT = DEPLOY_DIR.parent / "services" / "gateway" / "pyproject.toml"
DOCTOR = "papaia-studio-doctor"


@pytest.fixture(scope="module")
def service() -> dict[str, Any]:
    compose: dict[str, Any] = load_yaml(COMPOSE)
    found: dict[str, Any] = compose["services"][DOCTOR]
    return found


def test_the_manifest_declares_the_action() -> None:
    manifest: dict[str, Any] = load_yaml(MANIFEST)
    action = manifest["actions"]["doctor"]
    assert action["service"] == DOCTOR
    # Fixed arguments only (the core passes nothing else).
    assert action["args"] == []
    for check in ("studio_app_domain", "studio_flow", "studio_data", "studio_task_source"):
        assert check in action["description"]


def test_the_action_runs_only_on_demand(service: dict[str, Any]) -> None:
    assert service["profiles"] == ["actions"]
    assert service["restart"] == "no"


def test_the_action_runs_the_doctor_of_the_gateway_image(service: dict[str, Any]) -> None:
    compose: dict[str, Any] = load_yaml(COMPOSE)
    assert service["image"] == compose["services"]["papaia-studio-gateway"]["image"]
    assert service["entrypoint"] == [DOCTOR]
    scripts = tomllib.loads(GATEWAY_PYPROJECT.read_text(encoding="utf-8"))["project"]["scripts"]
    assert scripts[DOCTOR] == "papaia_studio_gateway.doctor:main"


def test_the_action_sees_the_same_app_origin_as_console_and_gateway(
    service: dict[str, Any],
) -> None:
    env = service["environment"]
    assert env["PAPAIA_STUDIO_PUBLIC_URL"] == "${PAPAIA_STUDIO_PUBLIC_URL}"
    assert env["PAPAIA_STUDIO_USERCONTENT_URL"] == "${PAPAIA_STUDIO_USERCONTENT_URL}"
    assert env["PAPAIA_STUDIO_CORE_APP_DOMAIN"] == "${INGRESS_APP_DOMAIN:-}"
    assert env["PAPAIA_STUDIO_DOCTOR_EDGE_ORIGIN"].startswith(
        "${PAPAIA_STUDIO_DOCTOR_EDGE_ORIGIN:-https://"
    )


def test_the_action_holds_no_secret_and_reads_only(service: dict[str, Any]) -> None:
    env = service["environment"]
    for name, value in env.items():
        for word in ("SECRET", "PASSWORD", "TOKEN", "KEY"):
            assert word not in name, name
            assert word not in str(value), name
    volumes = service["volumes"]
    assert volumes
    assert all(str(volume).endswith(":ro") for volume in volumes)
    assert any(str(volume).endswith(":/run/papaia/platform:ro") for volume in volumes)


def test_the_action_stays_on_the_app_network(service: dict[str, Any]) -> None:
    assert service["networks"] == ["papaia-studio-net"]
    assert "ports" not in service
    assert "depends_on" not in service
