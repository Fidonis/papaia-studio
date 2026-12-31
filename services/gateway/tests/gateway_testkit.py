"""Test kit: a fully wired gateway with fakes, plus Docker-backed Postgres/Redis.

The harness wires the real application (:func:`papaia_studio_gateway.app.create_app`)
with in-memory session/download/budget stores, a fake control plane (an
``httpx.MockTransport``), a real MCP server running in process over Streamable
HTTP, and ``respx`` for HTTP backends (IdP, LLM backends, REST views).

Postgres- and Redis-backed tests start throwaway containers once per session.
Set ``PAPAIA_STUDIO_TEST_DATABASE_URL`` to use an existing database instead (CI
service containers); without Docker these tests are skipped with a reason.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import copy
import json
import os
import shutil
import socket
import subprocess
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import httpx2
import jwt
import psycopg
import pytest
from issuer_double import person_token
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from papaia_kit.catalog import Catalog

from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import manifest_from_mapping, person_ref
from papaia_studio_core.presets import load_preset
from papaia_studio_core.pseudonym import Pseudonymizer
from papaia_studio_core.scopes import format_scope, scopes_from_manifest
from papaia_studio_gateway.allowlist import OutboundHostPolicy, TokenEndpointAllowlist
from papaia_studio_gateway.app import Gateway, GatewayConfig, create_app
from papaia_studio_gateway.attachments import MemoryAttachmentStore
from papaia_studio_gateway.audit import AccessLog, ControlPlaneEventSink, SecurityEvents
from papaia_studio_gateway.bootstrap import oauth_clients
from papaia_studio_gateway.builder import BuilderService, BuilderSettings
from papaia_studio_gateway.claims import ClaimMapping, Identity
from papaia_studio_gateway.config import load_settings
from papaia_studio_gateway.console_frame import ConsoleFrame
from papaia_studio_gateway.controlplane import ControlPlaneClient
from papaia_studio_gateway.crypto import SealedBox, new_token, token_digest
from papaia_studio_gateway.downloads import MemoryDownloadStore
from papaia_studio_gateway.egress import EgressGate
from papaia_studio_gateway.flow_steps import FlowSteps, FlowTasksConfig
from papaia_studio_gateway.frames import Frame, implicit_frame_key
from papaia_studio_gateway.halt import HaltGuard
from papaia_studio_gateway.ifc import BOTTOM, Label
from papaia_studio_gateway.keys import KeyRing, MemoryKeyStore
from papaia_studio_gateway.knowledge import KnowledgeHints
from papaia_studio_gateway.llm import LlmProxy, MemoryBudgetLedger
from papaia_studio_gateway.mail import Mailer, MailSettings, MemoryEgressCounters
from papaia_studio_gateway.mcp_client import McpConnectorClient, tool_schema_hash
from papaia_studio_gateway.model_routes import ModelRoutes
from papaia_studio_gateway.my_tasks import MyTasks
from papaia_studio_gateway.oauth import MemoryOAuthStore, OAuthServer, OAuthSettings
from papaia_studio_gateway.offline import MemoryOfflineReceipts
from papaia_studio_gateway.oidc import OidcClient, TokenResponse
from papaia_studio_gateway.ratelimit import BucketSpec, MemoryRateLimiter
from papaia_studio_gateway.revocation import MemoryRevocationStore, RevocationService
from papaia_studio_gateway.rpc import IfcSettings, RpcService, RpcSettings
from papaia_studio_gateway.secrets import SecretResolver
from papaia_studio_gateway.sessions import MemorySessionStore, Session, seal_tokens
from papaia_studio_gateway.speech import SpeechSettings
from papaia_studio_gateway.state import PolicyState
from papaia_studio_gateway.storage_budget import StorageLedger
from papaia_studio_gateway.store import AppStore
from papaia_studio_gateway.sts import TokenService
from papaia_studio_gateway.token_exchange import TokenExchangeCache
from papaia_studio_gateway.usage import UsageTracker
from papaia_studio_gateway.views import ViewExecutor
from papaia_studio_gateway.volume import MemoryVolumeStore, VolumeGuard, VolumeSettings
from papaia_studio_gateway.web import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE

PUBLIC_URL = "https://tools.example.com"
#: The app host without a second domain (S-08 Nr. 1): below the base domain.
APP_ORIGIN = "https://apps.example.com"
ISSUER = "https://idp.example.com/realms/acme"
TENANT = "default"
APP_ID = "app-1"
RELEASE_ID = "r1"
SLUG = "purchase-requests"
MCP_URL = "http://mcp.test/mcp"
SESSION_KEY = bytes(range(32))
PSEUDONYM_KEY = b"p" * 32
BUILDER_MCP_SECRET = "builder-mcp-secret"  # noqa: S105 - test value


# ---------------------------------------------------------------------------
# Test data
# ---------------------------------------------------------------------------


def manifest_dict(**overrides: Any) -> dict[str, Any]:
    """A manifest exercising every permission kind."""
    manifest: dict[str, Any] = {
        "apiVersion": "papaia-studio/v1",
        "kind": "App",
        "metadata": {
            "slug": SLUG,
            "name": "Purchase requests",
            "team": "purchasing",
            "purpose": "Internal purchase approvals",
            "retention_days": 365,
        },
        "spec": {
            "visibility": {"reach": "org"},
            "permissions": [
                {"kind": "tool", "connector": "docs", "tools": ["search_documents"]},
                {"kind": "tool", "connector": "hr", "tools": ["list_staff"]},
                {
                    "kind": "tool",
                    "connector": "docs",
                    "tools": ["delete_document"],
                    "access": "delete",
                    "constraints": {"folder": {"in": ["scratch"]}},
                },
                {
                    "kind": "view",
                    "view": "open-orders",
                    "params": {"region": {"from_claim": "department"}},
                },
                {"kind": "view", "view": "absence-stats"},
                {"kind": "view", "view": "staff-list"},
                {"kind": "llm", "models": ["default"], "with_data": True},
                {"kind": "llm", "models": ["plain"]},
                {"kind": "store", "tables": ["requests"]},
                {"kind": "export", "formats": ["xlsx", "csv", "pdf"]},
            ],
            "store": {
                "tables": [
                    {
                        "name": "requests",
                        "class": "internal",
                        "columns": [
                            {"name": "title", "type": "text"},
                            {"name": "amount", "type": "decimal"},
                            {"name": "requester", "type": "principal", "personal": True},
                            {"name": "due", "type": "date"},
                            {"name": "urgent", "type": "boolean"},
                            {"name": "count", "type": "integer"},
                        ],
                        # Rights per table and role (spec S-10): the owning
                        # team and HR use the table; nobody else may.
                        "grants": [team_grant("purchasing"), team_grant("hr")],
                    }
                ]
            },
        },
    }
    manifest.update(overrides)
    return manifest


def team_grant(group: str) -> dict[str, Any]:
    """A table grant that gives ``group`` every operation on all rows."""
    return {
        "who": {"kind": "group", "id": group},
        "read": True,
        "insert": True,
        "update": True,
        "delete": True,
    }


def all_scopes(manifest: dict[str, Any]) -> list[str]:

    return sorted(format_scope(s) for s in scopes_from_manifest(manifest_from_mapping(manifest)))


def author_doc(**overrides: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "sub": "u-author",
        "tenant": TENANT,
        "groups": ["purchasing", "hr"],
        "roles": [],
        "qualifications": [
            {
                "level": 3,
                "source": "lms",
                "achieved_at": "2026-01-01T00:00:00Z",
                "valid_until": "2028-01-01T00:00:00Z",
            }
        ],
    }
    doc.update(overrides)
    return doc


def without_llm(manifest: dict[str, Any]) -> dict[str, Any]:
    """``manifest`` without model access.

    For tests of the store's own mechanics: in an app with model access,
    reading its table counts as receiving model output (PLT-60), and a later
    write in the same frame waits for the person (``test_injection_defence``).
    """
    manifest = copy.deepcopy(manifest)
    manifest["spec"]["permissions"] = [
        p for p in manifest["spec"]["permissions"] if p["kind"] != "llm"
    ]
    return manifest


def release_doc(**overrides: Any) -> dict[str, Any]:
    manifest = overrides.pop("manifest", manifest_dict())
    doc: dict[str, Any] = {
        "tenant": TENANT,
        "app_id": APP_ID,
        "slug": SLUG,
        "name": "Purchase requests",
        "release_id": RELEASE_ID,
        "status": "reviewed",
        "reviewed": True,
        "manifest": manifest,
        "approved_scopes": all_scopes(manifest),
        "author": author_doc(),
        "owners": ["u-author"],
        "tool_pins": {},
        "system_prompts": ["You are a careful assistant."],
    }
    doc.update(overrides)
    return doc


def bundle_doc(**overrides: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "version": 1,
        "tenant": TENANT,
        "preset": load_preset("midsize").model_dump(mode="json"),
        "connectors": [
            {
                "id": "docs",
                "url": MCP_URL,
                "tools": [
                    {"name": "search_documents", "data_class": "internal"},
                    {"name": "delete_document", "data_class": "internal", "max_access": "delete"},
                ],
            },
            {
                "id": "hr",
                "url": MCP_URL,
                "tools": [
                    {"name": "list_staff", "data_class": "internal", "required_groups": ["hr"]}
                ],
            },
        ],
        "data_sources": [
            {"id": "hr-api", "kind": "rest", "base_url": "https://hr.example.com/api"},
            {"id": "sales-db", "kind": "postgres", "dsn_ref": "env:PAPAIA_STUDIO_SECRET_SALES_DSN"},
        ],
        "views": [
            {
                "name": "open-orders",
                "data_class": "internal",
                "source": "hr-api",
                "query": "/orders",
                "params": {"region": {"type": "string"}},
            },
            {
                "name": "absence-stats",
                "data_class": "employee",
                "source": "hr-api",
                "query": "/absence",
                "aggregating": True,
                "k_min": 5,
            },
            {
                "name": "staff-list",
                "data_class": "employee",
                "source": "hr-api",
                "query": "/staff",
            },
        ],
        "llm_models": [
            {
                "alias": "default",
                "backends": [
                    {
                        "id": "eu-big",
                        "base_url": "https://llm-eu.example.com/v1",
                        "model": "big",
                        "location": "eu",
                        "max_class": "confidential",
                    },
                    {
                        "id": "local-small",
                        "base_url": "https://llm-local.example.com/v1",
                        "model": "small",
                        "location": "local",
                        "max_class": "professional_secret",
                    },
                ],
            },
            {
                "alias": "plain",
                "backends": [
                    {
                        "id": "eu-plain",
                        "base_url": "https://llm-eu.example.com/v1",
                        "model": "big",
                        "location": "eu",
                        "max_class": "confidential",
                    }
                ],
            },
        ],
    }
    doc.update(overrides)
    return doc


# ---------------------------------------------------------------------------
# Fake control plane
# ---------------------------------------------------------------------------


@dataclass
class FakeControlPlane:
    """Stateful stand-in for the control plane's internal and public API."""

    version: int = 1
    policy_version: int = 1
    switches: list[dict[str, str]] = field(default_factory=list)
    bundle: dict[str, Any] = field(default_factory=bundle_doc)
    releases: dict[tuple[str, str, str], dict[str, Any]] = field(default_factory=dict)
    drift_reports: list[dict[str, Any]] = field(default_factory=list)
    proxied: list[httpx.Request] = field(default_factory=list)
    seen_paths: list[str] = field(default_factory=list)
    usage_reports: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    file_safety_reports: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    storage_reports: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    resolve_assertions: list[str] = field(default_factory=list)
    fail: bool = False
    version_calls: int = 0
    security_events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    #: Draft files served at ``/api/v1/apps/{id}/drafts/{draft}/bundle``.
    draft_files: dict[str, bytes] = field(default_factory=dict)
    draft_head: str = "a" * 40
    commits: list[dict[str, Any]] = field(default_factory=list)
    #: App ids whose drafts the caller may not open (the control plane answers 404).
    foreign_apps: set[str] = field(default_factory=set)
    #: Names served at ``GET /api/v1/apps/{id}`` (the app as the caller may read it).
    app_names: dict[str, str] = field(default_factory=dict)
    #: Body of ``GET /api/v1/builder/manifest-options``; ``None`` answers 404.
    manifest_options: dict[str, Any] | None = None
    #: Subject revocation feed (M6); ``revocation_seq`` is the highest ``seq``.
    revocation_items: list[dict[str, Any]] = field(default_factory=list)
    reported_revocations: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    #: ``(tenant, sub)`` -> principal state document (grant refresh).
    principals: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    #: Kiosk devices: id -> document (with ``secret``); enrolment codes -> id.
    kiosk_devices: dict[str, dict[str, Any]] = field(default_factory=dict)
    kiosk_codes: dict[str, str] = field(default_factory=dict)
    #: Body of ``/internal/v1/assistant/apps`` (ADR-0072).
    assistant_apps: list[dict[str, Any]] = field(default_factory=list)
    #: Directory of ``/internal/v1/assistant/members``: every known account (ADR-0072).
    assistant_members: list[dict[str, Any]] = field(default_factory=list)
    #: Bodies the gateway sent to the member lookup.
    member_lookups: list[dict[str, Any]] = field(default_factory=list)
    #: Directory of ``/internal/v1/apps/people`` and the bodies sent to it (ADR-0104).
    people: list[dict[str, Any]] = field(default_factory=list)
    people_lookups: list[dict[str, Any]] = field(default_factory=list)
    #: Body of ``/api/v1/qualifications/me``; ``None`` answers 404.
    qualification: dict[str, Any] | None = None
    #: Studio's own task items per person (``sub`` of the principal assertion);
    #: ``/api/v1/me/tasks`` and ``/summary`` answer them (PLT-81). ``None``
    #: leaves both routes to the generic proxy answer.
    my_tasks: dict[str, list[dict[str, Any]]] | None = None
    #: Model tests the gateway asked for, with the person, and the answer (ADR-0110).
    model_tests: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    model_test_status: int = 204

    def add_revocation(self, **item: Any) -> None:
        item.setdefault("tenant", TENANT)
        item.setdefault("at", datetime.now(UTC).isoformat())
        item["seq"] = len(self.revocation_items) + 1
        self.revocation_items.append(item)

    def add_release(self, doc: dict[str, Any]) -> None:
        self.releases[(doc["tenant"], doc["slug"], doc["release_id"])] = doc

    def kill(self, level: str, target: str) -> None:
        self.switches.append({"tenant": TENANT, "level": level, "target": target})
        self.version += 1

    def handler(self, request: httpx.Request) -> httpx.Response:  # noqa: PLR0911, PLR0912, PLR0915
        if self.fail:
            return httpx.Response(503)
        path = request.url.path
        self.seen_paths.append(path)
        if path.startswith("/internal/v1/tenants/") and path.endswith("/storage-usage"):
            self.storage_reports.append((path.split("/")[4], json.loads(request.content)))
            return httpx.Response(200, json={"accepted": 1})
        if path.startswith("/internal/v1/tenants/") and path.endswith("/file-safety"):
            self.file_safety_reports.append((path.split("/")[4], json.loads(request.content)))
            return httpx.Response(204)
        if path.startswith("/internal/v1/tenants/") and path.endswith("/usage"):
            self.usage_reports.append((path.split("/")[4], json.loads(request.content)))
            return httpx.Response(200, json={"accepted": 1})
        if path == "/internal/v1/killswitch/version":
            self.version_calls += 1
            return httpx.Response(
                200,
                json={
                    "version": self.version,
                    "policy_version": self.policy_version,
                    "revocation_seq": len(self.revocation_items),
                },
            )
        if path == "/internal/v1/revocations":
            after = int(request.url.params["after_seq"])
            limit = int(request.url.params["limit"])
            page = [i for i in self.revocation_items if i["seq"] > after][:limit]
            return httpx.Response(
                200,
                json={"items": page, "last_seq": page[-1]["seq"] if page else after},
            )
        if path.startswith("/internal/v1/tenants/") and path.endswith("/revocations"):
            self.reported_revocations.append((path.split("/")[4], json.loads(request.content)))
            return httpx.Response(202)
        if path.startswith("/internal/v1/tenants/") and "/principals/" in path:
            parts = path.split("/")
            doc = self.principals.get((parts[4], parts[6]))
            return httpx.Response(200, json=doc) if doc else httpx.Response(404)
        if path == "/internal/v1/kiosk-devices:verify":
            body = json.loads(request.content)
            if "enrolment_code" in body:
                device_id = self.kiosk_codes.pop(body["enrolment_code"], None)
                device = self.kiosk_devices.get(device_id or "")
                return httpx.Response(200, json=device) if device else httpx.Response(404)
            device = self.kiosk_devices.get(body.get("device_id", ""))
            if device is None or device.get("secret") != body.get("secret"):
                return httpx.Response(404)
            return httpx.Response(200, json={k: v for k, v in device.items() if k != "secret"})
        if path == "/internal/v1/killswitch":
            return httpx.Response(200, json={"version": self.version, "switches": self.switches})
        if path == "/internal/v1/policy-bundle":
            return httpx.Response(200, json=self.bundle)
        if path == "/internal/v1/releases/resolve":
            q = request.url.params
            self.resolve_assertions.append(request.headers.get("x-papaia-studio-principal", ""))
            doc = self.releases.get((q["tenant"], q["slug"], q["release"]))
            return httpx.Response(200, json=doc) if doc else httpx.Response(404)
        if path == "/internal/v1/assistant/members":
            body = json.loads(request.content)
            self.member_lookups.append(body)
            wanted = set(body["subs"])
            found = [m for m in self.assistant_members if m["sub"] in wanted]
            return httpx.Response(200, json={"members": found})
        if path == "/internal/v1/apps/people":
            body = json.loads(request.content)
            self.people_lookups.append(body)
            people = self.people
            if "subs" in body:
                people = [p for p in people if p["sub"] in body["subs"]]
            elif "ref" in body:
                people = [
                    p for p in people if person_ref(TENANT, body["app_id"], p["sub"]) == body["ref"]
                ]
            elif "search" in body:
                people = [p for p in people if body["search"].lower() in p["name"].lower()]
            return httpx.Response(200, json={"people": people, "more": False})
        if path == "/internal/v1/llm-model-tests":
            assertion = request.headers.get("x-papaia-studio-principal", "")
            claims = jwt.decode(assertion, options={"verify_signature": False})
            self.model_tests.append((claims["sub"], json.loads(request.content)))
            return httpx.Response(self.model_test_status)
        if path == "/internal/v1/assistant/apps":
            self.resolve_assertions.append(request.headers.get("x-papaia-studio-principal", ""))
            return httpx.Response(200, json={"apps": self.assistant_apps})
        if self.my_tasks is not None and path in {"/api/v1/me/tasks", "/api/v1/me/tasks/summary"}:
            self.proxied.append(request)
            assertion = request.headers.get("x-papaia-studio-principal", "")
            sub = jwt.decode(assertion, options={"verify_signature": False})["sub"]
            items = self.my_tasks.get(sub, [])
            if path.endswith("/summary"):
                return httpx.Response(
                    200, json={"open": len(items), "overdue": 0, "revision": f"r{len(items)}"}
                )
            return httpx.Response(200, json={"format": "papaia.task-item/1", "tasks": items})
        if path == "/api/v1/qualifications/me":
            self.proxied.append(request)
            if self.qualification is None:
                return httpx.Response(404, json={"title": "Not found"})
            return httpx.Response(200, json=self.qualification)
        if path == "/internal/v1/drift-reports":
            self.drift_reports.append(json.loads(request.content))
            return httpx.Response(202)
        if path.startswith("/internal/v1/tenants/") and path.endswith("/security-events"):
            self.security_events.append((path.split("/")[4], json.loads(request.content)))
            return httpx.Response(202)
        if path.startswith("/api/v1/apps/") and path.split("/")[4] in self.foreign_apps:
            self.proxied.append(request)
            return httpx.Response(404, json={"title": "Not found"})
        if (
            request.method == "GET"
            and path.count("/") == 4  # noqa: PLR2004 - /api/v1/apps/{id}
            and path.startswith("/api/v1/apps/")
            and path.split("/")[4] in self.app_names
        ):
            self.proxied.append(request)
            app_id = path.split("/")[4]
            return httpx.Response(200, json={"id": app_id, "name": self.app_names[app_id]})
        if path.startswith("/api/v1/apps/") and path.endswith("/bundle") and self.draft_files:
            self.proxied.append(request)
            return httpx.Response(
                200,
                json={
                    "commit_id": self.draft_head,
                    "files": [
                        {"path": p, "content_b64": base64.b64encode(c).decode("ascii")}
                        for p, c in sorted(self.draft_files.items())
                    ],
                },
            )
        if path.startswith("/api/v1/apps/") and path.endswith("/commits") and self.draft_files:
            self.proxied.append(request)
            body = json.loads(request.content)
            if body.get("parent") != self.draft_head:
                return httpx.Response(409, json={"title": "conflict"})
            self.commits.append(body)
            return httpx.Response(201, json={"sha": "b" * 40, "source": body.get("source")})
        if path == "/api/v1/builder/manifest-options":
            self.proxied.append(request)
            if self.manifest_options is None:
                return httpx.Response(404, json={"title": "Not found"})
            return httpx.Response(200, json=self.manifest_options)
        if path.startswith("/scim/v2/"):
            self.proxied.append(request)
            return httpx.Response(
                201,
                json={"echo": path},
                headers={
                    "Content-Type": "application/scim+json",
                    "Location": "https://cp.internal/scim/v2/Users/1",
                    "Set-Cookie": "evil=1",
                    "X-Internal": "x",
                },
            )
        if path.startswith("/api/v1/"):
            self.proxied.append(request)
            return httpx.Response(
                201,
                json={"echo": path},
                headers={"Location": "/api/v1/apps/1", "Set-Cookie": "evil=1", "X-Internal": "x"},
            )
        return httpx.Response(404)


# ---------------------------------------------------------------------------
# In-process MCP server
# ---------------------------------------------------------------------------


@dataclass
class McpFixture:
    """The test MCP server, the headers it saw and the pins of its tools."""

    server: MCPServer
    transport: httpx2.ASGITransport
    seen_headers: list[dict[str, str]]
    pins: dict[str, str]

    def factory(self, headers: dict[str, str], timeout: float) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(transport=self.transport, headers=headers, timeout=timeout)

    async def compute_pins(self) -> None:
        for tool in await self.server.list_tools():
            wire = tool.model_dump(by_alias=True, mode="json")
            self.pins[tool.name] = tool_schema_hash(wire)


def build_mcp_server() -> MCPServer:
    server = MCPServer("docs")

    @server.tool(description="Search documents", structured_output=True)
    def search_documents(query: str) -> dict[str, Any]:
        return {"rows": [{"id": i, "title": f"{query} {i}"} for i in range(10)]}

    @server.tool(description="List staff", structured_output=True)
    def list_staff() -> dict[str, Any]:
        return {"rows": [{"name": "A"}]}

    @server.tool(description="Search as JSON text", structured_output=False)
    def search_text(query: str) -> str:
        return json.dumps([{"id": i, "title": f"{query} {i}"} for i in range(10)])

    @server.tool(description="Describe in prose", structured_output=False)
    def describe() -> str:
        return "ten rows: " + ", ".join(str(i) for i in range(10))

    @server.tool(description="Search tagged documents", structured_output=True)
    def search_tagged(query: str) -> dict[str, Any]:
        return {
            "results": [
                {"id": 1, "title": "Rota", "tag_names": ["shared"]},
                {"id": 2, "title": "Salary review", "tag_names": ["hr", "salary"]},
                {"id": 3, "title": "Untagged"},
            ]
        }

    @server.tool(description="Lookup the source refuses for this person")
    def locked_lookup(query: str) -> str:
        raise ToolError("Access denied for this user")

    @server.tool(description="Delete a document")
    def delete_document(folder: str, id: str) -> str:  # noqa: A002 - wire name
        return "deleted"

    return server


@contextlib.asynccontextmanager
async def running_mcp(server: MCPServer) -> AsyncIterator[McpFixture]:
    """``server`` running in process over Streamable HTTP, with the headers it saw."""
    app = server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    seen: list[dict[str, str]] = []

    async def capture(scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            seen.append({k.decode(): v.decode() for k, v in scope["headers"]})
        await app(scope, receive, send)

    # The server's task group must be entered and left in the same task; the
    # fixture's setup and teardown run in different tasks, so the lifespan
    # lives in a helper task of its own.
    started, stop = asyncio.Event(), asyncio.Event()

    async def run_lifespan() -> None:
        async with app.router.lifespan_context(app):
            started.set()
            await stop.wait()

    runner = asyncio.create_task(run_lifespan())
    await started.wait()
    fixture = McpFixture(server, httpx2.ASGITransport(app=capture), seen, {})
    await fixture.compute_pins()
    try:
        yield fixture
    finally:
        stop.set()
        await runner


@pytest.fixture
async def mcp_fixture() -> AsyncIterator[McpFixture]:
    async with running_mcp(build_mcp_server()) as fixture:
        yield fixture


# ---------------------------------------------------------------------------
# Gateway harness
# ---------------------------------------------------------------------------


class ListSink:
    """Collects audit records."""

    def __init__(self) -> None:
        self.records: list[tuple[str, dict[str, Any]]] = []

    def emit(self, stream: str, record: Any) -> None:
        self.records.append((stream, dict(record)))

    def events(self, kind: str) -> list[dict[str, Any]]:
        return [r for s, r in self.records if s == "security" and r.get("event") == kind]

    def access(self) -> list[dict[str, Any]]:
        return [r for s, r in self.records if s == "access"]


@dataclass
class Harness:
    """Everything a test needs to drive the gateway."""

    gateway: Gateway
    client: httpx.AsyncClient
    control_plane: FakeControlPlane
    sessions: MemorySessionStore
    sink: ListSink
    keys: KeyRing
    tokens: TokenService
    mcp: McpFixture | None
    csrf: str = ""
    session_id: str = ""
    idp_token: str = ""

    async def login(
        self, identity: Identity | None = None, *, access_token: str | None = None
    ) -> Session:
        """Create a session directly (login itself is tested separately).

        The session's IdP access token is shaped like one of the core realm's
        (``azp`` = the gateway's client), so the kit's exchange client accepts it.
        """
        identity = identity or default_identity()
        session_id, csrf = new_token(), new_token()
        now = datetime.now(UTC)
        self.idp_token = access_token or person_token(identity.sub)
        tokens = TokenResponse(self.idp_token, "idp-id-token", "idp-refresh", None)
        session = Session(
            id_hash=token_digest(session_id),
            identity=identity,
            sealed_tokens=seal_tokens(self.gateway.sealed, tokens),
            csrf_hash=token_digest(csrf),
            created_at=now,
            last_seen=now,
            expires_at=now + timedelta(hours=8),
        )
        await self.sessions.create(session)
        self.client.cookies.set(SESSION_COOKIE, session_id, domain="tools.example.com")
        self.client.cookies.set(CSRF_COOKIE, csrf, domain="tools.example.com")
        self.csrf, self.session_id = csrf, session_id
        return session

    async def rpc(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        app_id: str = APP_ID,
        slug: str = SLUG,
        version: str = RELEASE_ID,
        csrf: str | None = None,
        frame: str | None = None,
        confirm: str | None = None,
    ) -> httpx.Response:
        body: dict[str, Any] = {
            "v": 1,
            "id": "r1",
            "app_id": app_id,
            "app_slug": slug,
            "version": version,
            "method": method,
            "params": params or {},
        }
        if frame is not None:
            body["frame"] = frame
        if confirm is not None:
            body["confirm"] = confirm
        return await self.client.post(
            "/gw/v1/rpc",
            json=body,
            headers={CSRF_HEADER: self.csrf if csrf is None else csrf, "Origin": PUBLIC_URL},
        )

    def reload_bundle(self) -> None:
        """Forget the cached policy bundle after a test changed the fake one."""
        self.gateway.state._bundles.clear()  # noqa: SLF001 - test hook

    def decisions(self) -> list[Any]:
        """Decision-log records written so far (memory log)."""
        return list(self.gateway.rpc.decisions.records)  # type: ignore[attr-defined]

    def implicit_key(
        self, sub: str = "u-alice", app_id: str = APP_ID, release_id: str = RELEASE_ID
    ) -> bytes:
        """Key of a user's implicit frame for one release."""
        pseudonym = self.gateway.access_log.pseudonym(TENANT, sub)
        return implicit_frame_key(TENANT, pseudonym, app_id, release_id)

    async def raise_label(
        self, data_class: DataClass, *, sub: str = "u-alice", readers: tuple[str, ...] = ()
    ) -> None:
        """Pretend the user's app instance has already seen data of ``data_class``."""
        key = self.implicit_key(sub)
        frame = Frame(
            key=key,
            tenant=TENANT,
            session_hash=None,
            app_id=APP_ID,
            release_id=RELEASE_ID,
            label=BOTTOM,
            explicit=False,
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
        await self.gateway.rpc.frames.raise_label(
            frame, Label.of_source(data_class, readers), frame.expires_at
        )

    async def label(self, sub: str = "u-alice") -> Label:
        """Current label of the user's implicit frame."""
        frame = await self.gateway.rpc.frames.get(self.implicit_key(sub))
        return BOTTOM if frame is None else frame.label

    async def open_frame(self, slug: str = SLUG, version: str = RELEASE_ID) -> httpx.Response:
        """``POST /gw/v1/frames`` as the shell does when it mounts an app."""
        return await self.client.post(
            "/gw/v1/frames",
            json={"app_slug": slug, "version": version},
            headers={CSRF_HEADER: self.csrf, "Origin": PUBLIC_URL},
        )


def default_identity(**overrides: Any) -> Identity:
    values: dict[str, Any] = {
        "sub": "u-alice",
        "tenant": TENANT,
        "display_name": "Alice Example",
        "locale": "de-DE",
        "groups": frozenset({"purchasing", "hr"}),
        "roles": frozenset({"employee", "platform_admin"}),
        "attributes": {"department": "north"},
    }
    values.update(overrides)
    return Identity(**values)


def build_harness(
    control_plane: FakeControlPlane,
    *,
    mcp: McpFixture | None = None,
    store: AppStore | None = None,
    storage_ledger: StorageLedger | None = None,
    user_bucket: BucketSpec | None = None,
    role_denylist: frozenset[str] = frozenset({"platform_admin", "iso_breakglass"}),
    environ: dict[str, str] | None = None,
    egress_enabled: bool = False,
    volume: VolumeSettings | None = None,
    ifc: IfcSettings | None = None,
    builder: BuilderSettings | None = None,
    builder_http: httpx.AsyncClient | None = None,
    mail: MailSettings | None = None,
    outbound_hosts: tuple[str, ...] = (),
    token_endpoints: tuple[str, ...] = ("https://idp.example.com/token",),
    views: ViewExecutor | None = None,
    knowledge_url: str | None = None,
    kiosk_acr_values: str | None = None,
    flow: FlowTasksConfig | None = None,
    own_hosts: tuple[str, ...] = ("tools.example.com",),
    app_origin: str | None = APP_ORIGIN,
    halt_dir: Path | None = None,
    platform_catalog: Catalog | None = None,
    console: ConsoleFrame | None = None,
    model_routes: ModelRoutes | None = None,
    speech: SpeechSettings | None = None,
) -> Harness:
    halt = HaltGuard(halt_dir)
    sealed = SealedBox(SESSION_KEY)
    keys = KeyRing(
        MemoryKeyStore(),
        rotation_period=timedelta(days=30),
        activation_delay=timedelta(seconds=0),
        retire_after=timedelta(hours=1),
    )
    keys.maintain()
    tokens = TokenService(
        keys,
        issuer=PUBLIC_URL,
        token_ttl=300,
        role_denylist=role_denylist,
        control_plane_audience="control-plane",
    )
    cp_http = httpx.AsyncClient(
        transport=httpx.MockTransport(control_plane.handler), base_url="http://cp.internal"
    )
    cp_client = ControlPlaneClient(cp_http, internal_secret="internal-secret")
    usage = UsageTracker()
    state = PolicyState(cp_client, poll_interval=0.05, max_staleness=5, release_ttl=30)
    sink = ListSink()
    access_log = AccessLog([sink], Pseudonymizer(PSEUDONYM_KEY, "k1"))
    security = SecurityEvents([sink], burst_threshold=5, burst_window=60)
    http = httpx.AsyncClient()
    secrets = SecretResolver(environ or {})
    outbound = OutboundHostPolicy(outbound_hosts)
    views = views or ViewExecutor(secrets, http, outbound=outbound)
    sessions = MemorySessionStore()
    downloads = MemoryDownloadStore()
    exchange_cache = TokenExchangeCache()
    event_sink = ControlPlaneEventSink()
    security.sinks.append(event_sink)
    rpc = RpcService(
        settings=RpcSettings(
            user_bucket=user_bucket or BucketSpec(1000, 1000),
            app_bucket=BucketSpec(1000, 1000),
            min_group_size=5,
            connector_timeout=10,
            export_max_rows=1000,
            export_ttl=300,
            # Most tests exercise the implicit frame; frame enforcement has its own tests.
            ifc=ifc or IfcSettings(require_frames=False),
            own_hosts=own_hosts,
            public_url=PUBLIC_URL,
            speech=speech or SpeechSettings(),
        ),
        state=state,
        control_plane=cp_client,
        tokens=tokens,
        sessions=sessions,
        sealed=sealed,
        access_log=access_log,
        security=security,
        rate_limiter=MemoryRateLimiter(),
        mcp=McpConnectorClient(mcp.factory) if mcp else McpConnectorClient(),
        exchange_cache=exchange_cache,
        http=http,
        secrets=secrets,
        views=views,
        llm=LlmProxy(http, secrets, MemoryBudgetLedger(), max_tokens=512, timeout=10),
        store=store,
        downloads=downloads,
        usage=usage,
        volume=VolumeGuard(MemoryVolumeStore(), volume or VolumeSettings()),
        egress=EgressGate(enabled=egress_enabled, http=http),
        flow_steps=FlowSteps(http, flow),
        token_endpoints=TokenEndpointAllowlist(token_endpoints),
        outbound=outbound,
        attachments=MemoryAttachmentStore(),
        offline=MemoryOfflineReceipts(),
        mailer=Mailer(mail or MailSettings()),
        egress_counters=MemoryEgressCounters(),
        audit_client="papaia-studio",
        halt=halt,
        model_routes=model_routes,
        storage_ledger=storage_ledger,
    )
    oauth_store = MemoryOAuthStore()
    oauth = OAuthServer(
        oauth_store,
        OAuthSettings(
            issuer=PUBLIC_URL,
            api_audience="papaia-studio-api",
            builder_resource=PUBLIC_URL + "/builder/mcp",
        ),
        oauth_clients(
            load_settings(
                {
                    "PAPAIA_STUDIO_PUBLIC_URL": PUBLIC_URL,
                    "PAPAIA_STUDIO_OIDC_ISSUER": ISSUER,
                    "PAPAIA_STUDIO_OIDC_CLIENT_ID": "papaia-studio",
                    "PAPAIA_STUDIO_CONTROL_PLANE_URL": "http://cp.internal",
                    "PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY": base64.b64encode(SESSION_KEY).decode(),
                    "PAPAIA_STUDIO_PSEUDONYM_KEY": base64.b64encode(PSEUDONYM_KEY).decode(),
                    "PAPAIA_STUDIO_BUILDER_MCP_CLIENT_SECRET": BUILDER_MCP_SECRET,
                }
            )
        ),
        builder_clients=state.builder_clients,
    )
    oidc = OidcClient(
        http,
        issuer=ISSUER,
        client_id="papaia-studio",
        client_secret="client-secret",
        redirect_uri=PUBLIC_URL + "/gw/v1/auth/callback",
        scopes=("openid", "profile"),
    )
    gateway = Gateway(
        config=GatewayConfig(
            public_url=PUBLIC_URL,
            session_ttl=28_800,
            session_idle_timeout=3_600,
            rpc_max_body_bytes=200_000,
            proxy_max_body_bytes=200_000,
            post_logout_redirect_url=PUBLIC_URL + "/",
            kiosk_acr_values=kiosk_acr_values,
            app_origin=app_origin,
        ),
        revocation=RevocationService(
            sessions=sessions,
            oauth=oauth_store,
            exchange_cache=exchange_cache,
            store=MemoryRevocationStore(),
            control_plane=cp_client,
            security=security,
            policy=state,
            oidc=oidc,
            tenant=TENANT,
        ),
        knowledge=KnowledgeHints(http, knowledge_url),
        my_tasks=MyTasks(
            http,
            catalog=lambda: platform_catalog,
            exchange=lambda: flow.exchange if flow is not None else None,
            resolves=lambda host: True,
        ),
        sealed=sealed,
        oidc=oidc,
        claims=ClaimMapping(department="department"),
        sessions=sessions,
        keys=keys,
        tokens=tokens,
        state=state,
        control_plane=cp_client,
        control_plane_http=cp_http,
        rpc=rpc,
        downloads=downloads,
        access_log=access_log,
        security=security,
        exchange_cache=exchange_cache,
        views=views,
        store=store,
        usage=usage,
        oauth=oauth,
        builder=BuilderService(
            builder_http or http, builder or BuilderSettings(url=None), secrets, model_routes
        ),
        event_sink=event_sink,
        halt=halt,
        console=console,
        start_background=False,
        closers=[http.aclose, cp_http.aclose],
    )
    gateway.state.add_listener(gateway.on_killswitch_change)
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(gateway)), base_url=PUBLIC_URL
    )
    return Harness(gateway, client, control_plane, sessions, sink, keys, tokens, mcp)


@pytest.fixture
def control_plane() -> FakeControlPlane:
    cp = FakeControlPlane()
    cp.add_release(release_doc())
    return cp


@pytest.fixture
async def harness(
    control_plane: FakeControlPlane, mcp_fixture: McpFixture
) -> AsyncIterator[Harness]:
    release = control_plane.releases[(TENANT, SLUG, RELEASE_ID)]
    release["tool_pins"] = {
        f"docs/{name}": pin for name, pin in mcp_fixture.pins.items() if name != "list_staff"
    } | {"hr/list_staff": mcp_fixture.pins["list_staff"]}
    h = build_harness(control_plane, mcp=mcp_fixture)
    await h.gateway.state.poll_once()
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


# ---------------------------------------------------------------------------
# Docker-backed services
# ---------------------------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _docker(*args: str, timeout: float, check: bool = False) -> subprocess.CompletedProcess[bytes]:
    """Run the docker CLI by absolute path with ``close_fds=False``.

    Why: with an absolute executable and inherited descriptors, CPython uses
    ``posix_spawn`` instead of ``fork``. On macOS a forked child of this test
    process (threads plus libpq/OpenSSL loaded) can segfault before ``exec``,
    which silently skipped the container teardown and leaked containers.
    """
    docker = shutil.which("docker")
    if docker is None:
        raise FileNotFoundError("docker")
    return subprocess.run(  # noqa: S603 - fixed docker CLI, arguments built in this module
        [docker, *args], capture_output=True, check=check, timeout=timeout, close_fds=False
    )


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    return _docker("info", "--format", "{{.ServerVersion}}", timeout=20).returncode == 0


@contextlib.contextmanager
def _container(image: str, port: int, inner: int, env: dict[str, str]) -> Iterator[str]:
    name = f"papaia-studio-gw-test-{uuid.uuid4().hex[:8]}"
    args = ["run", "-d", "--rm", "--name", name, "-p", f"127.0.0.1:{port}:{inner}"]
    for key, value in env.items():
        args += ["-e", f"{key}={value}"]
    _docker(*args, image, check=True, timeout=300)
    try:
        yield name
    finally:
        _docker("rm", "-f", name, timeout=60)


@pytest.fixture(scope="session")
def postgres_dsn() -> Iterator[str]:
    existing = os.environ.get("PAPAIA_STUDIO_TEST_DATABASE_URL")
    if existing:
        yield existing
        return
    if not _docker_available():
        pytest.skip("Docker is not available and PAPAIA_STUDIO_TEST_DATABASE_URL is not set")
    port = _free_port()
    password = base64.b16encode(os.urandom(8)).decode()
    with _container(
        "postgres:16-alpine",
        port,
        5432,
        {"POSTGRES_PASSWORD": password, "POSTGRES_DB": "papaia_studio"},
    ):
        dsn = f"postgresql://postgres:{password}@127.0.0.1:{port}/papaia_studio"
        deadline = time.monotonic() + 60
        while True:
            try:
                with psycopg.connect(dsn, connect_timeout=2) as conn:
                    conn.execute("SELECT 1")
                break
            except psycopg.OperationalError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.5)
        yield dsn


@pytest.fixture(scope="session")
def redis_url() -> Iterator[str]:
    if not _docker_available():
        pytest.skip("Docker is not available")
    port = _free_port()
    with _container("redis:7-alpine", port, 6379, {}):
        deadline = time.monotonic() + 30
        while True:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=1) as sock:
                    sock.sendall(b"PING\r\n")
                    if sock.recv(16).startswith(b"+PONG"):
                        break
            except OSError:
                pass
            if time.monotonic() > deadline:
                raise RuntimeError("redis did not start")
            time.sleep(0.3)
        yield f"redis://127.0.0.1:{port}/0"


def core_error(response: Any) -> dict[str, Any]:
    """The stable part of an RPC error (code, message key, retry hint).

    ``reason_codes`` and ``decision_id`` are additive fields checked by the
    information-flow tests; most tests only care about the core contract.
    """
    error = dict(response.json()["error"])
    error.pop("decision_id", None)
    error.pop("reason_codes", None)
    return error
