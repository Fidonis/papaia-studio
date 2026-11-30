"""The deputy period reaches the control plane from the suite-wide setting (ADR-0074)."""

from __future__ import annotations

from typing import Any

import pytest
import yaml
from deploy_helpers import ADDON_DIR, COMPOSE_DIR, interpolate
from test_helm_ha import _by_kind, _manifests
from test_helm_internal_tls import _env as _helm_env

VARIABLE = "PAPAIA_STUDIO_CP_DEPUTY_MAX_DAYS"


def _control_plane(compose: str, env: dict[str, str]) -> str:
    path = (ADDON_DIR if compose == "addon" else COMPOSE_DIR) / "docker-compose.yml"
    rendered = yaml.safe_load(interpolate(path.read_text(encoding="utf-8"), env))
    services: dict[str, Any] = rendered["services"]
    name = "papaia-studio-control-plane" if compose == "addon" else "control-plane"
    return str(services[name]["environment"][VARIABLE])


@pytest.mark.parametrize("compose", ["addon", "standalone"])
def test_compose_follows_the_suite_value_unless_overridden(compose: str) -> None:
    assert _control_plane(compose, {}) == "90"
    assert _control_plane(compose, {"PAPAIA_DEPUTY_MAX_DAYS": "1095"}) == "1095"
    suite_and_empty = {"PAPAIA_DEPUTY_MAX_DAYS": "1095", VARIABLE: ""}
    assert _control_plane(compose, suite_and_empty) == "1095"
    assert _control_plane(compose, {"PAPAIA_DEPUTY_MAX_DAYS": "1095", VARIABLE: "30"}) == "30"


def test_helm_follows_the_global_value_unless_overridden() -> None:
    def value(*sets: str) -> str:
        deployments = _by_kind(_manifests(*sets), "Deployment")
        return _helm_env(deployments["control-plane"])[VARIABLE]

    assert value() == "90"
    assert value("global.deputyMaxDays=1095") == "1095"
    assert value("global.deputyMaxDays=1095", "controlPlane.deputyMaxDays=30") == "30"
