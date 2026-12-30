"""MCP connector calls with per-release tool schema pinning (spec section 9).

Every ``data.call`` opens a Streamable HTTP session to the connector with the
official MCP SDK, lists the tools, compares the *live* definition of the
requested tool with the hash pinned for the release, and only then calls it,
in the same session. A mismatch (or a tool missing from the listing, or a tool
the release never pinned) is ``schema_drift``: the call is denied until an
administrator re-pins the tool, and a drift report goes to the control plane.

Why the description is part of the hash: tool descriptions are read by LLMs
and by builders; a silently changed description is the classic tool-poisoning
vector, so it is treated like a schema change.

Results passed to apps: ``structuredContent`` when the tool returns it (the
supported path for structured UIs, ADR-0006), otherwise the text blocks. Other
content kinds (images, embedded resources) are dropped, because they bypass
size and class accounting. A ``max_rows`` obligation truncates top-level lists;
it fails closed for text results: each text block must be JSON (a list or an
object) so it can be truncated, otherwise the call is refused with
:class:`RowLimitError` (deny ``constraint``) rather than passing an unbounded
result set to the app. A result that lost rows carries ``truncated: true``, so
that an app does not present a total of the remaining rows as the whole.

Which certificates are trusted depends on where the connector came from
(ADR-0070): one connected from the platform catalog may sit behind the suite's
internal PKI, so its calls trust the platform CA besides the usual roots. A
connector registered by hand keeps the usual roots only, so the platform CA
never vouches for a server outside the platform. Certificate names are always
checked.

Every call has its own HTTP client, but not its own copy of the trusted roots:
reading them takes about 12 ms of CPU, during which every other request waits.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import ssl
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import httpx2
import mcp.types as mcp_types
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from papaia_studio_core.platform_services import parse_origin

__all__ = [
    "DownstreamDeniedError",
    "HttpClientFactory",
    "McpCallResult",
    "McpConnectorClient",
    "McpError",
    "RowLimitError",
    "SchemaDriftError",
    "platform_http",
    "tool_schema_hash",
    "truncate_rows",
]

HttpClientFactory = Callable[[dict[str, str], float], httpx2.AsyncClient]
_MAX_TOOL_PAGES = 50
_LOG = logging.getLogger(__name__)

# The SDK models name their pagination fields after the protocol; they are
# derived here instead of being spelled out so the code reads as "the field the
# paginated request/result adds", whatever the protocol calls it.
_REQUEST_PAGE_FIELD = next(
    iter(
        set(mcp_types.PaginatedRequestParams.model_fields)
        - set(mcp_types.RequestParams.model_fields)
    )
)
_RESULT_PAGE_FIELD = next(
    iter(set(mcp_types.PaginatedResult.model_fields) - set(mcp_types.Result.model_fields))
)


class McpError(RuntimeError):
    """The connector failed (unreachable, protocol error, tool error)."""


class RowLimitError(McpError):
    """A ``max_rows`` obligation cannot be enforced on the tool's result."""


class DownstreamDeniedError(McpError):
    """The source refused the call for this person (M2, ``downstream_denied``).

    Raised for HTTP 401/403 from the MCP server and for tool errors whose text
    starts with ``denied``, ``forbidden`` or ``access``. Keeping it apart from
    other failures proves *who* refused: the gateway allowed the call, the
    source applied the person's own rights.
    """


_DENIAL_PREFIXES = ("denied", "forbidden", "access")
#: HTTP answers of a source that mean "not for this person" (M2, ADR-0051 item 4).
_REFUSED = frozenset({401, 403})
_MAX_CHAIN = 32


def _http_status(exc: BaseException) -> int | None:
    """HTTP status of a failed transport call anywhere in the exception tree.

    The SDK wraps transport failures in exception groups; the status of an
    ``HTTPStatusError`` may sit several levels below.
    """
    pending: list[BaseException] = [exc]
    seen = 0
    while pending and seen < _MAX_CHAIN:
        current = pending.pop()
        seen += 1
        response = getattr(current, "response", None)
        status = getattr(response, "status_code", None)
        if isinstance(status, int):
            return status
        if isinstance(current, BaseExceptionGroup):
            pending.extend(current.exceptions)
        for linked in (current.__cause__, current.__context__):
            if linked is not None:
                pending.append(linked)
    return None


#: The MCP Python SDK wraps a tool's exception as ``Error executing tool <name>: <message>``;
#: the contract's "text starts with" applies to the tool's own message.
_SDK_ERROR_PREFIX = re.compile(r"^error executing tool [^:]{1,200}:\s*")


def _is_denial(result: mcp_types.CallToolResult) -> bool:
    for block in result.content:
        if isinstance(block, mcp_types.TextContent):
            text = _SDK_ERROR_PREFIX.sub("", block.text.strip().lower(), count=1)
            return text.startswith(_DENIAL_PREFIXES)
    return False


class SchemaDriftError(RuntimeError):
    """The live tool definition does not match the pinned hash."""

    def __init__(
        self, observed_hash: str | None, observed_definition: dict[str, Any] | None = None
    ) -> None:
        super().__init__("tool schema drifted from its pin")
        self.observed_hash = observed_hash
        #: The live ``description``/``inputSchema``/``outputSchema``, reported
        #: with the drift so an administrator can accept it with ``:pin``
        #: (ADR-0023); without it the control plane refuses that action.
        self.observed_definition = observed_definition


def tool_schema_hash(tool: Mapping[str, Any]) -> str:
    """Pin hash of one tool definition: ``sha256:<hex>``.

    Input: the wire form of the tool (``name``, ``description``,
    ``inputSchema``, ``outputSchema``; other members such as icons or
    annotations do not change behaviour and are ignored). Serialisation is
    JSON with sorted keys, no whitespace and literal UTF-8. The control plane
    must pin with this exact function (see ADR-0016).
    """
    material = {
        "name": tool.get("name"),
        "description": tool.get("description"),
        "inputSchema": tool.get("inputSchema"),
        "outputSchema": tool.get("outputSchema"),
    }
    encoded = json.dumps(material, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def observed_definition(tool: Mapping[str, Any]) -> dict[str, Any]:
    """The hashed members of a live tool except its name (what ``:pin`` takes over)."""
    return {
        "description": tool.get("description"),
        "inputSchema": tool.get("inputSchema"),
        "outputSchema": tool.get("outputSchema"),
    }


def truncate_rows(value: Any, max_rows: int) -> Any:
    """Apply a ``max_rows`` obligation to a structured result.

    An object that lost rows says so with ``truncated: true``. A bare list has no
    place for that; :meth:`McpConnectorClient.call` marks the answer around it.
    """
    if isinstance(value, list):
        return value[:max_rows]
    if isinstance(value, dict):
        kept = {k: (v[:max_rows] if isinstance(v, list) else v) for k, v in value.items()}
        return {**kept, "truncated": True} if _exceeds(value, max_rows) else kept
    return value


def _exceeds(value: Any, max_rows: int) -> bool:
    """Whether :func:`truncate_rows` removes rows from ``value``."""
    lists = value.values() if isinstance(value, dict) else (value,)
    return any(isinstance(item, list) and len(item) > max_rows for item in lists)


def _truncate_text(text: str, max_rows: int) -> tuple[str, bool]:
    """Apply ``max_rows`` to a JSON text block or raise :class:`RowLimitError`.

    Returns the text and whether rows were removed.
    """
    try:
        value = json.loads(text)
    except ValueError as exc:
        raise RowLimitError("row limit cannot be applied to a non-JSON result") from exc
    if not isinstance(value, list | dict):
        raise RowLimitError("row limit cannot be applied to a scalar result")
    kept = json.dumps(truncate_rows(value, max_rows), separators=(",", ":"), ensure_ascii=False)
    return kept, _exceeds(value, max_rows)


@dataclass(frozen=True, slots=True)
class McpCallResult:
    """A tool result as delivered to the app, with its serialized size."""

    payload: Any
    size: int


#: Seconds the usual roots are kept before they are read again, so that an
#: updated trust store counts without a restart.
_ROOTS_TTL = 60.0


class _UsualRoots:
    """The TLS settings every HTTP client has by default, read once per ``ttl`` seconds."""

    def __init__(
        self, ttl: float = _ROOTS_TTL, monotonic: Callable[[], float] = time.monotonic
    ) -> None:
        self._ttl = ttl
        self._now = monotonic
        self._held: tuple[float, ssl.SSLContext] | None = None

    def context(self) -> ssl.SSLContext:
        now = self._now()
        if self._held is None or now - self._held[0] >= self._ttl:
            self._held = (now, httpx2.create_ssl_context())
        return self._held[1]


_USUAL_ROOTS = _UsualRoots()


def _default_http(headers: dict[str, str], timeout: float) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(
        headers=headers, timeout=timeout, follow_redirects=False, verify=_USUAL_ROOTS.context()
    )


def platform_http(ca_file: str | None) -> HttpClientFactory | None:
    """Clients that trust the platform CA in ``ca_file`` in addition to the default roots.

    ``None`` without a file name. A file that is missing or unreadable adds
    nothing: the clients then trust what every other client trusts. The file is
    read again when it changed, so a renewed CA needs no restart.
    """
    if not ca_file:
        return None
    path = Path(ca_file)
    held: tuple[tuple[int, int, int], ssl.SSLContext] | None = None

    def context() -> ssl.SSLContext | None:
        nonlocal held
        try:
            stat = path.stat()
            mark = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
            if held is None or held[0] != mark:
                trust = httpx2.create_ssl_context()
                trust.load_verify_locations(cafile=str(path))
                held = (mark, trust)
        except (OSError, ssl.SSLError):
            # The CA is optional; the file name says nothing secret, its content is not logged.
            _LOG.warning("platform CA not readable; platform connectors use the default trust")
            return None
        return held[1]

    def factory(headers: dict[str, str], timeout: float) -> httpx2.AsyncClient:
        trust = context()
        if trust is None:
            return _default_http(headers, timeout)
        return httpx2.AsyncClient(
            headers=headers, timeout=timeout, follow_redirects=False, verify=trust
        )

    return factory


class McpConnectorClient:
    """Calls one tool on one connector, verifying the pin first."""

    def __init__(
        self,
        http_factory: HttpClientFactory = _default_http,
        platform_http_factory: HttpClientFactory | None = None,
    ) -> None:
        self._http_factory = http_factory
        self._platform_http_factory = platform_http_factory

    def _factory(self, origin: str | None) -> HttpClientFactory:
        """The platform's trust only for a connector the platform catalog offered."""
        if self._platform_http_factory is not None and parse_origin(origin) is not None:
            return self._platform_http_factory
        return self._http_factory

    @staticmethod
    def _with_hook(
        http: httpx2.AsyncClient, hook: Callable[[httpx2.Response], Awaitable[None]]
    ) -> httpx2.AsyncClient:
        hooks = http.event_hooks
        http.event_hooks = {**hooks, "response": [*hooks.get("response", []), hook]}
        return http

    async def _list_tool(self, client: Client, name: str) -> dict[str, Any] | None:
        page: str | None = None
        for _ in range(_MAX_TOOL_PAGES):
            params = mcp_types.PaginatedRequestParams.model_validate({_REQUEST_PAGE_FIELD: page})
            listing = await client.session.list_tools(params=params)
            for tool in listing.tools:
                if tool.name == name:
                    wire: dict[str, Any] = tool.model_dump(by_alias=True, mode="json")
                    return wire
            page = getattr(listing, _RESULT_PAGE_FIELD)
            if not page:
                return None
        return None

    async def call(  # noqa: PLR0912 - one branch per failure class of the SDK
        self,
        *,
        url: str,
        headers: dict[str, str],
        timeout_seconds: float,
        tool: str,
        arguments: dict[str, Any],
        pinned_hash: str | None,
        max_rows: int | None,
        meta: Mapping[str, str] | None = None,
        origin: str | None = None,
    ) -> McpCallResult:
        """List, verify the pin, call. Raises :class:`SchemaDriftError` or :class:`McpError`.

        ``meta`` goes into ``_meta`` of the ``tools/call`` request (the correlation id).
        ``origin`` is the connector's origin; a platform origin adds the platform CA.
        """
        if pinned_hash is None:
            raise SchemaDriftError(None)
        # Raising inside the client context would be wrapped in an exception
        # group by the SDK's task group, so drift is only recorded there and
        # raised after the session is closed.
        drift: SchemaDriftError | None = None
        result: mcp_types.CallToolResult | None = None
        # The SDK turns an HTTP error answer into a JSON-RPC error without the
        # status (SDK 2.x: "Server returned an error response"), so a source
        # that refuses the person with 401/403 would read as "unavailable".
        # The statuses are recorded on the way in instead.
        refused: list[int] = []

        async def _record(response: httpx2.Response) -> None:
            if response.status_code in _REFUSED:
                refused.append(response.status_code)

        try:
            async with (
                self._with_hook(self._factory(origin)(headers, timeout_seconds), _record) as http,
                Client(
                    streamable_http_client(url, http_client=http),
                    cache=None,
                    read_timeout_seconds=timeout_seconds,
                ) as client,
            ):
                definition = await self._list_tool(client, tool)
                observed = None if definition is None else tool_schema_hash(definition)
                if observed != pinned_hash:
                    drift = SchemaDriftError(
                        observed, None if definition is None else observed_definition(definition)
                    )
                else:
                    result = await client.call_tool(
                        tool, arguments, meta=cast("Any", dict(meta)) if meta else None
                    )
        except Exception as exc:
            # Transport failures arrive as SDK errors, HTTP errors or exception
            # groups; none of them may surface as a 500 with internals.
            if _http_status(exc) in _REFUSED or refused:
                raise DownstreamDeniedError("the source refused the person's token") from exc
            raise McpError(f"connector call failed: {type(exc).__name__}") from exc
        if drift is not None:
            raise drift
        if result is None:  # pragma: no cover - either drift or a result is set
            raise McpError("connector returned no result")
        if result.is_error:
            if _is_denial(result):
                raise DownstreamDeniedError("the source refused the call")
            raise McpError("tool reported an error")
        if result.structured_content is not None:
            payload: Any = result.structured_content
            if max_rows is not None:
                payload = truncate_rows(payload, max_rows)
        else:
            texts = [b.text for b in result.content if isinstance(b, mcp_types.TextContent)]
            truncated = False
            if max_rows is not None:
                limited = [_truncate_text(text, max_rows) for text in texts]
                texts = [text for text, _ in limited]
                truncated = any(cut for _, cut in limited)
            payload = {"content": [{"type": "text", "text": text} for text in texts]}
            if truncated:
                payload["truncated"] = True
        size = len(json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8"))
        return McpCallResult(payload, size)
