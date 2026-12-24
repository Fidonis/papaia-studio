"""The standalone stack builds its images with a plain ``docker compose up --build``.

Every component Dockerfile refuses a build without ``VERSION`` and
``KIT_VERSION``. ``make build-images`` and the release build pass them on the
command line; the standalone Compose file has to pass them itself.
"""

from __future__ import annotations

import re
import tomllib
from typing import Any

import pytest
from deploy_helpers import COMPOSE_DIR, DEPLOY_DIR, interpolate, iter_services, load_yaml

REPO = DEPLOY_DIR.parent
# `{ [ -n "${VERSION}" ] && ...; } || { echo "build arguments ... are required"`
REFUSAL = re.compile(r"\{([^{}]*(?:\$\{\w+\}[^{}]*)+)\} \|\| \{ echo \"build arguments")
ARGUMENT = re.compile(r"\$\{(\w+)\}")


def _component_builds() -> dict[str, dict[str, Any]]:
    """Services built from a Dockerfile of the repository root context."""
    services = iter_services(load_yaml(COMPOSE_DIR / "docker-compose.yml"))
    return {
        name: service["build"]
        for name, service in services
        if service.get("build", {}).get("context") == "../.."
    }


BUILDS = _component_builds()


def _version(path: str) -> str:
    data = tomllib.loads((REPO / path).read_text(encoding="utf-8"))
    return str(data.get("project", data)["version"])


def test_every_component_image_is_built_by_the_stack() -> None:
    assert set(BUILDS) == {
        "console", "gateway", "control-plane", "app-host", "demo-connector", "builder-mcp",
        "postgres-image",
    }  # fmt: skip


@pytest.mark.parametrize("name", sorted(BUILDS))
def test_the_build_passes_every_argument_the_dockerfile_requires(name: str) -> None:
    build = BUILDS[name]
    refusal = REFUSAL.search((REPO / build["dockerfile"]).read_text(encoding="utf-8"))
    assert refusal is not None, "the Dockerfile's own check was not found"
    required = set(ARGUMENT.findall(refusal.group(1)))
    assert required == {"VERSION", "KIT_VERSION"}
    args = {key: interpolate(str(value), {}) for key, value in build.get("args", {}).items()}
    assert required <= {key for key, value in args.items() if value}, name
    assert args["VERSION"] == _version("packages/core/pyproject.toml")
    assert args["KIT_VERSION"] == _version("kit.lock")
