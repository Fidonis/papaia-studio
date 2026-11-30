"""The Manager's role page reaches the control plane only when it is set (RE-77).

Compose hands an unset variable over as an empty string, which the control
plane reads as "no link"; Helm leaves the variable out. Both accept only an
``https:`` page.
"""

from __future__ import annotations

from typing import Any

import yaml
from deploy_helpers import COMPOSE_DIR, interpolate
from test_helm_ha import _by_kind, _manifests, _render
from test_helm_internal_tls import _env as _helm_env

VARIABLE = "PAPAIA_STUDIO_CP_MANAGER_ROLES_URL"
PAGE = "https://manager.example.com/users?module=studio"


def _compose(env: dict[str, str]) -> Any:
    path = COMPOSE_DIR / "docker-compose.yml"
    rendered = yaml.safe_load(interpolate(path.read_text(encoding="utf-8"), env))
    services: dict[str, Any] = rendered["services"]
    return services["control-plane"]["environment"][VARIABLE]


def test_compose_hands_over_an_empty_value_when_unset() -> None:
    # ``KEY:`` with nothing after it: Docker Compose starts the control plane
    # with an empty (or no) variable, which the control plane reads as unset.
    assert _compose({}) in {None, ""}
    assert _compose({VARIABLE: PAGE}) == PAGE


def test_helm_sets_the_page_only_when_configured() -> None:
    def env(*sets: str) -> dict[str, str]:
        deployments = _by_kind(_manifests(*sets), "Deployment")
        return _helm_env(deployments["control-plane"])

    assert VARIABLE not in env()
    assert env(f"controlPlane.managerRolesUrl={PAGE}")[VARIABLE] == PAGE


def test_helm_refuses_a_page_without_https() -> None:
    result = _render("controlPlane.managerRolesUrl=http://manager.example.com/users")
    assert result.returncode != 0
    assert "managerRolesUrl" in result.stderr
