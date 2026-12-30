"""MCP surface of the builder server (spec section 11).

Streamable HTTP, stateless (every request is authenticated on its own, which
also lets the server scale horizontally), protected by OAuth with the gateway
as authorization server. The protected-resource metadata (RFC 9728) tells
clients where to log in.

The tool functions here only resolve the caller's identity from the verified
token and delegate to :class:`~papaia_studio_builder_mcp.service.BuilderService`;
every expected failure becomes a :class:`ToolError` with a plain-language
message. Tool descriptions are written for the chat client's LLM: they state
the data ceiling and that publishing is a human step, which reduces pointless
attempts, while enforcement stays in the service.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Final, Literal
from urllib.parse import urlsplit

import httpx
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

from papaia_studio_builder_mcp import __version__
from papaia_studio_builder_mcp.auth import (
    AuthError,
    BuilderIdentity,
    GatewayAuth,
    identity_from_token,
)
from papaia_studio_builder_mcp.internal_name import InternalNameMetadata
from papaia_studio_builder_mcp.service import MY_LIST_MAX, BuilderError, BuilderService
from papaia_studio_builder_mcp.settings import BuilderSettings
from papaia_studio_cli.errors import ApiError, CliError, plain_message_for
from papaia_studio_core.backchannel import Backchannel
from papaia_studio_core.classes import DataClass
from papaia_studio_core.messages import message as core_message
from papaia_studio_core.metrics import CONTENT_TYPE as METRICS_CONTENT_TYPE
from papaia_studio_core.metrics import HttpMetrics, Registry, metrics_endpoint_allowed
from papaia_studio_core.observability import inject_trace_headers
from papaia_studio_core.serving import drain_state

__all__ = ["MCP_PATH", "build_server", "create_app", "current_identity", "outbound_client"]

logger = logging.getLogger(__name__)

MCP_PATH: Final = "/mcp"
#: Result metadata of the suite's modules: the class the caller handles the answer at.
DATA_CLASS_META: Final = "papaia/data_class"

INSTRUCTIONS: Final = """\
papaia Studio builder: create and edit drafts of internal papaia Studio apps.
- Work on drafts only. Publishing is always done by a person in the papaia Studio console;
  request_publish returns the link for that person.
- You only receive code, the manifest, prompts, schemas and synthetic fixtures up to the
  data class 'internal'. Real business data is never available here.
- Edit files with apply_patch (unified diff). Read files first, keep patches small, then
  call run_check and fix blocking findings.
- Read get_manifest_schema before changing papaia-studio.yaml. Every permission widens the
  review effort; prefer data views over raw tools.
- Call find_apps with the purpose before create_draft: an existing app may already fit.
- Call get_build_rules once and follow it: no network, no inline scripts, no innerHTML, only
  the vetted libraries it lists.
"""

Slug = Annotated[str, Field(description="App address (slug), e.g. 'purchase-requests'.")]
MyListLimit = Annotated[int, Field(ge=1, le=MY_LIST_MAX, description="Maximum number of items.")]
DraftId = Annotated[str, Field(description="Draft id returned by create_draft or the console.")]


class AccessResource(BaseModel):
    """One resource of check_access: an app by its address."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["app"] = Field(description="Resource type; the builder knows apps only.")
    id: str = Field(max_length=64, description="App address (slug).")


class MyApp(BaseModel):
    """An app of ``list_my_apps``."""

    title: str = Field(max_length=200)
    key: str = Field(pattern=r"^[A-Za-z0-9-]{1,64}$", description="App id.")
    link: str = Field(description="Address that opens the app.")


class MyApps(BaseModel):
    """Answer of ``list_my_apps``; an empty list when there is nothing yet."""

    items: list[MyApp] = Field(max_length=MY_LIST_MAX)


class MyTask(BaseModel):
    """A task of ``list_my_tasks``: its title and since when it waits."""

    title: str = Field(max_length=200)
    time: str | None = Field(default=None, description="RFC 3339; absent when unknown.")


class MyTasks(BaseModel):
    """Answer of ``list_my_tasks``."""

    count: int = Field(ge=0, description="All open tasks of the person in Studio.")
    items: list[MyTask] = Field(max_length=MY_LIST_MAX)


def _internal(payload: dict[str, Any]) -> CallToolResult:
    """A structured answer that names its data class (the builder's ceiling)."""
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))],
        structured_content=payload,
        _meta={DATA_CLASS_META: DataClass.INTERNAL.value},
    )


def current_identity(*, reads: bool = False) -> BuilderIdentity:
    """Identity of the authenticated caller of the current tool invocation.

    Refuses while the organisation has builder clients switched off; ``reads``
    marks the tools the workplace keeps then.
    """
    identity = identity_from_token(get_access_token())
    if identity is None:
        raise ToolError("You are not signed in to papaia Studio. Connect the builder again.")
    refusal = identity.refusal(reads=reads)
    if refusal is not None:
        raise ToolError(core_message(refusal, identity.locale))
    return identity


def _check_switch() -> None:
    """The same refusal for tools that need no identity (rules, templates, schema)."""
    if get_access_token() is not None:
        current_identity()


async def _guard[T](call: Callable[[], Awaitable[T]]) -> T:
    """Map expected failures to tool errors with plain-language messages."""
    try:
        return await call()
    except BuilderError as exc:
        raise ToolError(str(exc)) from None
    except ApiError as exc:
        raise ToolError(plain_message_for(exc)) from None
    except CliError as exc:
        raise ToolError(exc.message) from None
    except AuthError:
        logger.warning("builder authentication infrastructure failure")
        raise ToolError(
            "papaia Studio could not confirm your sign-in right now. Try again in a moment."
        ) from None


def build_server(
    service: BuilderService,
    *,
    token_verifier: Any | None,
    auth: AuthSettings | None,
) -> MCPServer:
    """MCP server bound to ``service``: the builder tools, the person's own lists for the
    workplace (``list_my_apps``, ``list_my_tasks``) and the two standard operations of the
    kit's exposes contract (``describe_access``, ``check_access``)."""
    server: MCPServer = MCPServer(
        name="papaia-studio-builder",
        title="papaia Studio builder",
        instructions=INSTRUCTIONS,
        version=__version__,
        token_verifier=token_verifier,
        auth=auth,
    )
    read_only = ToolAnnotations(read_only_hint=True, open_world_hint=False)

    @server.tool(annotations=read_only)
    def list_templates() -> list[dict[str, str]]:
        """List the starter templates (name and description) for create_draft."""
        _check_switch()
        return service.list_templates()

    @server.tool(annotations=read_only)
    def get_manifest_schema() -> dict[str, Any]:
        """Return the JSON Schema of the app manifest papaia-studio.yaml."""
        _check_switch()
        return service.get_manifest_schema()

    @server.tool(annotations=read_only)
    def get_build_rules(
        locale: Annotated[
            Literal["en", "de"], Field(description="Language of the rules: en or de.")
        ] = "en",
    ) -> dict[str, Any]:
        """Return the platform's build rules (Markdown) and the vetted libraries.

        Follow them when writing code: apps that break them are blocked by the checks.
        """
        _check_switch()
        return service.get_build_rules(locale)

    @server.tool(annotations=read_only)
    async def find_apps(
        purpose: Annotated[
            str,
            Field(
                min_length=3,
                max_length=500,
                description="What the planned app is for, in a sentence.",
            ),
        ],
        limit: Annotated[int, Field(ge=1, le=25, description="Maximum number of matches.")] = 10,
    ) -> dict[str, Any]:
        """Find existing apps with a similar purpose that you may open (name, team, link)."""
        identity = current_identity(reads=True)
        return await _guard(lambda: service.find_apps(identity, purpose=purpose, limit=limit))

    @server.tool(annotations=read_only)
    async def list_my_apps(
        which: Annotated[
            Literal["favourites", "recent"],
            Field(description="favourites: starred apps; recent: recently used apps."),
        ],
        limit: MyListLimit = MY_LIST_MAX,
    ) -> Annotated[CallToolResult, MyApps]:
        """List your favourite or recently used papaia Studio apps, newest first."""
        identity = current_identity(reads=True)
        return _internal(
            await _guard(lambda: service.list_my_apps(identity, which=which, limit=limit))
        )

    @server.tool(annotations=read_only)
    async def list_my_tasks(
        limit: MyListLimit = MY_LIST_MAX,
    ) -> Annotated[CallToolResult, MyTasks]:
        """Count your open tasks in papaia Studio and list the first titles.

        Tasks of other modules are not included.
        """
        identity = current_identity(reads=True)
        return _internal(await _guard(lambda: service.list_my_tasks(identity, limit=limit)))

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False))
    async def create_draft(
        template: Annotated[str, Field(description="Template name from list_templates.")],
        slug: Slug,
        name: Annotated[str | None, Field(description="Display name of the app.")] = None,
    ) -> dict[str, Any]:
        """Create a new app from a template and its first draft. Does not publish."""
        identity = current_identity()
        return await _guard(
            lambda: service.create_draft(identity, template=template, slug=slug, name=name)
        )

    @server.tool(annotations=read_only)
    async def read_file(
        app: Slug,
        draft_id: DraftId,
        path: Annotated[str, Field(description="Relative path inside the app, e.g. app.js.")],
    ) -> dict[str, Any]:
        """Read one file of a draft. Fixture entries above your data ceiling are withheld."""
        identity = current_identity()
        return await _guard(
            lambda: service.read_file(identity, app=app, draft_id=draft_id, path=path)
        )

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True))
    async def apply_patch(
        app: Slug,
        draft_id: DraftId,
        patch: Annotated[
            str, Field(description="Unified diff (---/+++ headers, @@ hunks), at most 256 KiB.")
        ],
        message: Annotated[str, Field(description="Short commit message describing the change.")],
    ) -> dict[str, Any]:
        """Apply a unified diff to the draft as a new commit and return check results."""
        identity = current_identity()
        return await _guard(
            lambda: service.apply_patch(
                identity, app=app, draft_id=draft_id, patch=patch, message_text=message
            )
        )

    @server.tool(annotations=read_only)
    async def run_check(app: Slug, draft_id: DraftId) -> dict[str, Any]:
        """Run the platform check pipeline on the draft (codes and locations only)."""
        identity = current_identity()
        return await _guard(lambda: service.run_check(identity, app=app, draft_id=draft_id))

    @server.tool(annotations=read_only)
    async def request_publish(app: Slug, draft_id: DraftId) -> dict[str, Any]:
        """Return the console link where a person reviews and requests publishing.

        This tool never publishes and never starts a review by itself.
        """
        identity = current_identity()
        return await _guard(lambda: service.request_publish(identity, app=app, draft_id=draft_id))

    @server.tool(annotations=read_only)
    async def describe_access() -> dict[str, Any]:
        """List the apps you may work on with these tools and your rights (addresses only)."""
        identity = current_identity()
        return await _guard(lambda: service.describe_access(identity))

    @server.tool(annotations=read_only)
    async def check_access(
        resources: Annotated[
            list[AccessResource],
            Field(max_length=100, description="Apps to check, at most 100."),
        ],
        right: Annotated[
            Literal["read", "write", "delete"], Field(description="The right to check.")
        ],
    ) -> dict[str, Any]:
        """Check one right on up to 100 apps: allowed or not for each, no content."""
        identity = current_identity()
        items = [{"type": item.type, "id": item.id} for item in resources]
        return await _guard(lambda: service.check_access(identity, resources=items, right=right))

    return server


async def healthz(_: Request) -> Response:
    """Liveness probe without authentication; reveals nothing but "ok"."""
    return JSONResponse({"status": "ok"})


async def readyz(_: Request) -> Response:
    """Readiness probe: ``503 draining`` once a stop signal arrived (ADR-0067).

    The server keeps no state of its own; every call authenticates at the
    gateway and reaches the control plane, whose own readiness the
    orchestrator checks. Not ready therefore only means "going away".
    """
    if drain_state().draining:
        return JSONResponse({"status": "draining"}, status_code=503)
    return JSONResponse({"status": "ready"})


class _GatewayTransport(httpx.AsyncBaseTransport):
    """Connects calls to the Studio URL to the gateway's internal origin (STU-13)."""

    def __init__(self, channel: Backchannel) -> None:
        self._channel = channel
        self._inner = httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        """Rewrite the connection target; headers (``Host`` included) stay as built."""
        target = self._channel.route(str(request.url))
        if target is not None:
            request.url = httpx.URL(target)
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        """Close the wrapped transport."""
        await self._inner.aclose()


def outbound_client(settings: BuilderSettings) -> httpx.AsyncClient:
    """Client for the gateway and the control-plane API behind it."""
    transport = None
    if settings.gateway_origin is not None:
        transport = _GatewayTransport(Backchannel.of(settings.public_url, settings.gateway_origin))
    return httpx.AsyncClient(
        timeout=httpx.Timeout(30.0, connect=10.0),
        event_hooks={"request": [inject_trace_headers]},
        transport=transport,
    )


def create_app(settings: BuilderSettings, http: httpx.AsyncClient | None = None) -> Starlette:
    """ASGI application for production (used by ``__main__`` and by integration tests)."""
    client = http or outbound_client(settings)
    gateway = GatewayAuth(settings, client)
    service = BuilderService(
        api_url=settings.api_url, public_url=settings.public_url, tokens=gateway, http=client
    )
    # Validated from strings so that the URLs keep their exact form (no added trailing
    # slash): RFC 8414 issuer and RFC 8707 resource comparisons are exact.
    auth = AuthSettings.model_validate(
        {
            "issuer_url": settings.public_url,
            "resource_server_url": settings.resource_url,
            "validate_token_resource": True,
        }
    )
    server = build_server(service, token_verifier=gateway, auth=auth)
    public_host = urlsplit(settings.resource_url).netloc
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        # The suite's modules call the server by its service name, which is also its
        # client id (ADR-0094); any other name is still refused as rebinding.
        allowed_hosts=[
            public_host,
            f"{settings.host}:{settings.port}",
            f"{settings.client_id}:{settings.port}",
        ],
        allowed_origins=[settings.public_url],
    )
    app = server.streamable_http_app(
        streamable_http_path=MCP_PATH,
        stateless_http=True,
        json_response=True,
        transport_security=security,
        host=settings.host,
    )
    app.router.routes.append(Route("/healthz", healthz, methods=["GET"]))
    app.router.routes.append(Route("/readyz", readyz, methods=["GET"]))
    registry = Registry()

    async def metrics(request: Request) -> Response:
        # The builder faces MCP clients on the internet: only with the token.
        if not metrics_endpoint_allowed(
            request.headers.get("authorization"), settings.metrics_token, public_facing=True
        ):
            return PlainTextResponse("not found", status_code=404)
        return PlainTextResponse(registry.render(), media_type=METRICS_CONTENT_TYPE)

    app.router.routes.append(Route("/metrics", metrics, methods=["GET"]))
    app.state.metrics = registry
    if settings.platform_issuer is not None:
        app.add_middleware(
            InternalNameMetadata,
            host=f"{settings.client_id}:{settings.port}",
            path=MCP_PATH,
            issuer=settings.platform_issuer,
        )
    app.add_middleware(HttpMetrics, registry=registry)
    return app
