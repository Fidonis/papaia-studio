"""Shared fixtures for the CLI tests.

Network access is never real: HTTP goes through ``respx``; the keyring is an
in-memory fake; configuration and credential files live in ``tmp_path``.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import keyring.errors
import pytest
import respx

# Test support modules (fake control plane, OpenAPI contract) live next to the
# tests; importlib import mode does not put this directory on sys.path.
sys.path.insert(0, str(Path(__file__).parent / "support"))

from fake_control_plane import FakeControlPlane  # noqa: E402

SERVER = "https://tools.example.com"

MANIFEST = """\
apiVersion: papaia-studio/v1
kind: App
metadata:
  slug: purchase-requests  # the app address
  name: Purchase requests
  description: Collect purchase requests
  team: purchasing
  purpose: Internal purchase approvals
  criticality: low
spec:
  runtime: static
  entry: index.html
  sdk: "^1.0"
  visibility: { reach: private }
  permissions:
    - kind: store
      tables: [requests]
  store:
    tables:
      - name: requests
        class: internal
        columns:
          - { name: title, type: text }
          - { name: amount, type: decimal }
"""

INDEX_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Purchase requests</title>
<script type="module" src="app.js"></script></head><body><main></main></body></html>
"""

APP_JS = "export const answer = 42;\n"


class FakeKeyring:
    """In-memory keyring; ``broken`` simulates a host without a keyring backend."""

    def __init__(self, *, broken: bool = False) -> None:
        self.broken = broken
        self.data: dict[tuple[str, str], str] = {}

    def _check(self) -> None:
        if self.broken:
            raise keyring.errors.NoKeyringError("no backend")

    def get_password(self, service_name: str, username: str) -> str | None:
        self._check()
        return self.data.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self._check()
        self.data[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        self._check()
        if (service_name, username) not in self.data:
            raise keyring.errors.PasswordDeleteError("missing")
        del self.data[(service_name, username)]


def write_app(root: Path, files: dict[str, str] | None = None) -> Path:
    """Write a small valid app into ``root`` and return it."""
    content = {"papaia-studio.yaml": MANIFEST, "index.html": INDEX_HTML, "app.js": APP_JS}
    content.update(files or {})
    for rel, text in content.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


@pytest.fixture
def server() -> str:
    """Base URL of the fake papaia Studio server."""
    return SERVER


@pytest.fixture
def fake_keyring() -> FakeKeyring:
    """A working in-memory keyring."""
    return FakeKeyring()


@pytest.fixture
def broken_keyring() -> FakeKeyring:
    """A keyring that behaves like a host without any backend."""
    return FakeKeyring(broken=True)


@pytest.fixture
def make_app() -> Callable[..., Path]:
    """Factory writing a valid app (plus extra files) into a directory."""
    return write_app


@pytest.fixture
def manifest_text() -> str:
    """The manifest of the sample app."""
    return MANIFEST


@pytest.fixture
def app_dir(tmp_path: Path) -> Path:
    """A valid app directory."""
    return write_app(tmp_path / "app")


@pytest.fixture(autouse=True)
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Point configuration to a temporary directory and clear influential variables."""
    config = tmp_path / "config"
    monkeypatch.setenv("PAPAIA_STUDIO_CONFIG_DIR", str(config))
    for name in (
        "PAPAIA_STUDIO_SERVER",
        "PAPAIA_STUDIO_TOKEN",
        "PAPAIA_STUDIO_CLIENT_ID",
        "PAPAIA_STUDIO_LANG",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    yield config


@pytest.fixture
def cp(server: str) -> Iterator[FakeControlPlane]:
    """The contract-checked fake control plane; unmatched HTTP fails the test."""
    fake = FakeControlPlane(server)
    with respx.mock(assert_all_called=False, assert_all_mocked=True) as router:
        fake.install(router)
        fake.router = router
        yield fake


@pytest.fixture
def sample_files() -> dict[str, bytes]:
    """Files of the sample app as bytes (what ``app_dir`` contains)."""
    content = {"papaia-studio.yaml": MANIFEST, "index.html": INDEX_HTML, "app.js": APP_JS}
    return {k: v.encode() for k, v in content.items()}
