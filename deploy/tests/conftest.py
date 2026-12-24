"""Shared fixtures for the deployment artefact tests.

The tests read the files under ``deploy/`` as data and start no containers,
except those that take ``postgres_image``. Container-level validation
(``docker compose config``, Helm lint and template, kubeconform) lives in
``deploy/scripts/validate.sh``.

``deploy/tests`` is not a workspace member, and pytest runs in importlib
mode, so the directory is put on ``sys.path`` here to make the shared helper
module importable from every test file.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tomllib
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from deploy_helpers import ADDON_DIR, COMPOSE_DIR, DEPLOY_DIR, load_yaml  # noqa: E402


@pytest.fixture(scope="session")
def standalone_compose() -> dict[str, Any]:
    """The standalone Compose file."""
    data: dict[str, Any] = load_yaml(COMPOSE_DIR / "docker-compose.yml")
    return data


@pytest.fixture(scope="session")
def addon_compose() -> dict[str, Any]:
    """The papAIa add-on Compose file."""
    data: dict[str, Any] = load_yaml(ADDON_DIR / "docker-compose.yml")
    return data


def _docker_reachable() -> bool:
    docker = shutil.which("docker")
    if docker is None:
        return False
    info = subprocess.run([docker, "info"], capture_output=True, check=False)  # noqa: S603
    return info.returncode == 0


@pytest.fixture(scope="session")
def postgres_image() -> Iterator[str]:
    """The PostgreSQL image, built from ``services/postgres`` for this session.

    The add-on pins a digest that exists only after the release build, so the
    tests build the image instead of pulling it, and remove it afterwards.
    """
    if not _docker_reachable():
        pytest.skip("builds the PostgreSQL image; Docker is not reachable")
    root = DEPLOY_DIR.parent
    kit = tomllib.loads((root / "kit.lock").read_text(encoding="utf-8"))["version"]
    tag = f"papaia-studio-postgres-test:{uuid.uuid4().hex[:12]}"
    build = [
        "docker", "build", "--file", str(root / "services" / "postgres" / "Dockerfile"),
        "--tag", tag, "--build-arg", "VERSION=test", "--build-arg", f"KIT_VERSION={kit}",
        str(root),
    ]  # fmt: skip
    done = subprocess.run(build, capture_output=True, text=True, check=False)  # noqa: S603
    assert done.returncode == 0, done.stderr[-2000:]
    yield tag
    subprocess.run(["docker", "image", "rm", tag], capture_output=True, check=False)  # noqa: S603, S607
