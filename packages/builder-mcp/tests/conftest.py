"""Shared fixtures for the builder MCP server tests.

The control-plane API is simulated with ``respx`` routes backed by an
in-memory draft (:class:`FakeControlPlane`), so tests can assert exactly which
requests a tool made, and in particular that none of them publishes.
"""

from __future__ import annotations

import base64
import json
import sys
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import pytest
import respx

# The contract-checked fake control plane is shared with the CLI tests.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "cli" / "tests" / "support"))

from fake_control_plane import NOW, FakeControlPlane  # noqa: E402

from papaia_studio_builder_mcp.auth import BuilderIdentity
from papaia_studio_builder_mcp.service import BuilderService
from papaia_studio_core.classes import DataClass

PUBLIC = "https://tools.example.com"
API = f"{PUBLIC}/api/v1"

MANIFEST = """\
apiVersion: papaia-studio/v1
kind: App
metadata:
  slug: purchase-requests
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
      tables: [requests, staff]
    - kind: tool
      connector: erp
      tools: [list_orders]
      access: read
  store:
    tables:
      - name: requests
        class: internal
        columns:
          - { name: title, type: text }
      - name: staff
        class: employee
        columns:
          - { name: title, type: text }
"""

APP_JS = "export function total(a, b) {\n  return a + b;\n}\n"
INDEX = (
    '<!doctype html>\n<html lang="en"><head><title>x</title>\n'
    '<script type="module" src="app.js"></script></head><body></body></html>\n'
)


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


CONNECTOR = {
    "name": "erp",
    "url": "https://erp.internal/mcp",
    "transport": "streamable_http",
    "auth_mode": "gateway_sts",
    "audience": "erp",
    "location": "local",
    "processor_agreement": False,
    "config": {},
    "enabled": True,
    "id": "6f1b8a2e-55c4-4c8f-9a37-111111111111",
    "created_at": NOW,
}
TOOLS = [
    {"name": "list_orders", "access": "read", "data_class": "internal"},
    {"name": "salaries", "access": "read", "data_class": "employee"},
]


class StaticTokens:
    """Token source returning a fixed control-plane token."""

    def __init__(self) -> None:
        self.calls = 0

    async def api_token(self, identity: BuilderIdentity) -> str:
        self.calls += 1
        return f"api-token-for-{identity.subject}"


@pytest.fixture
def manifest_text() -> str:
    """Manifest of the sample draft (touches internal and employee data)."""
    return MANIFEST


@pytest.fixture
def draft_files() -> dict[str, bytes]:
    return {
        "papaia-studio.yaml": MANIFEST.encode(),
        "app.js": APP_JS.encode(),
        "index.html": INDEX.encode(),
        "fixtures/gateway.json": json.dumps(
            {
                "data": {
                    "erp/list_orders": {"result": [{"id": 1}]},
                    "erp/salaries": {"result": [{"amount": 1}]},
                    "hr/unknown": {"result": []},
                },
                "store": {"requests": [{"title": "Chairs"}], "staff": [{"title": "x"}]},
                "llm": {"result": {"message": {"role": "assistant", "content": "hi"}}},
                "user": {"display_name": "Demo User", "locale": "en"},
            }
        ).encode(),
    }


@pytest.fixture
def control_plane(draft_files: dict[str, bytes]) -> FakeControlPlane:
    """Fake with the sample app (draft ``main``) and the ``erp`` connector."""
    fake = FakeControlPlane(PUBLIC)
    fake.add_app("purchase-requests", draft_files)
    fake.collections["connectors"].append(CONNECTOR)
    fake.tools["erp"] = [FakeControlPlane._tool_out(t) for t in TOOLS]
    return fake


@pytest.fixture
def identity() -> BuilderIdentity:
    return BuilderIdentity("user-1", "chat-client", DataClass.INTERNAL, "incoming-token")


@pytest.fixture
def template_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "templates"
    template = root / "starter"
    (template / "fixtures").mkdir(parents=True)
    (template / "papaia-studio.yaml").write_text(
        MANIFEST.replace("slug: purchase-requests", "slug: starter"), "utf-8"
    )
    (template / "app.js").write_text(APP_JS, "utf-8")
    (template / "index.html").write_text(INDEX, "utf-8")
    (template / "fixtures" / "gateway.json").write_text("{}", "utf-8")
    monkeypatch.setenv("PAPAIA_STUDIO_TEMPLATES_DIR", str(root))
    return root


@pytest.fixture
async def http() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient() as client:
        yield client


@pytest.fixture
def tokens() -> StaticTokens:
    return StaticTokens()


@pytest.fixture
def service(http: httpx.AsyncClient, tokens: StaticTokens) -> BuilderService:
    return BuilderService(api_url=PUBLIC, public_url=PUBLIC, tokens=tokens, http=http)


@pytest.fixture
def router(control_plane: FakeControlPlane) -> Iterator[respx.MockRouter]:
    """respx router with the fake control plane; unmatched requests fail the test."""
    with respx.mock(assert_all_called=False, assert_all_mocked=True) as mock:
        control_plane.install(mock)
        control_plane.router = mock
        yield mock
