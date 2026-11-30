"""Shared fixtures for the deployment artefact tests.

The tests read the files under ``deploy/`` as data: they never start
containers. Container-level validation (``docker compose config``, Helm lint
and template, kubeconform) lives in ``deploy/scripts/validate.sh``.

``deploy/tests`` is not a workspace member, and pytest runs in importlib
mode, so the directory is put on ``sys.path`` here to make the shared helper
module importable from every test file.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from deploy_helpers import ADDON_DIR, COMPOSE_DIR, load_yaml  # noqa: E402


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
