"""Typed client for the parts of the control-plane API used by the CLI and the builder.

The wire contract is the control plane's committed OpenAPI document
(``services/control-plane/openapi.json``); ADR-0018 makes the services the
owners of their contracts, and ``tests/test_contract.py`` compares every call
of this client with that document (method, path template, query parameters
and request body schema). Conventions (spec section 8, ADR-0015):

* JSON under ``/api/v1``, RFC 9457 problem details for errors;
* opaque page tokens (``page_token`` / ``next_page_token``);
* an ``Idempotency-Key`` on every POST and PUT, derived from the request
  content, so a retried push is recognisable as the same request.

Drafts are named branches of the app's internal repository (``main`` is
created with the app); commits carry ``via`` (``cli`` or ``builder``) for the
provenance label (BLD-06), while the author is always the signed-in person.

There is deliberately no method that promotes, approves, rolls back or
requests a release: making a version live is a human click in the console
(spec principle 8), a release request can auto-promote when the capability
diff is empty, and the gateway refuses these routes for command-line and
builder tokens anyway (ADR-0022). The contract test asserts that this client
never calls them.

The client is asynchronous because the builder MCP server shares it and must
not block its event loop; the CLI drives it with :func:`asyncio.run`.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
from collections.abc import AsyncIterator, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Final, Self
from urllib.parse import quote

import httpx

from papaia_studio_cli.errors import ApiError, CliError
from papaia_studio_core.checks.bundle import normalize_bundle_path

__all__ = [
    "API_PREFIX",
    "DEFAULT_DRAFT",
    "ApiClient",
    "AppRef",
    "Commit",
    "Draft",
    "FileChange",
    "Release",
    "ReleaseDetail",
    "idempotency_key",
]

API_PREFIX: Final = "/api/v1"
DEFAULT_DRAFT: Final = "main"
_DEFAULT_TIMEOUT: Final = httpx.Timeout(30.0, connect=10.0)
_MAX_PAGES: Final = 1000
_PAGE_SIZE: Final = "100"
_HTTP_ERROR_FLOOR: Final = 400
_HTTP_NO_CONTENT: Final = 204
_PARALLEL_READS: Final = 8


def idempotency_key(*parts: Any) -> str:
    """Stable key derived from the request content (same content, same key)."""
    canonical = json.dumps(parts, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(text: Any) -> bytes:
    if not isinstance(text, str):
        raise ValueError("content is not base64 text")
    return base64.b64decode(text, validate=True)


def _str(data: Mapping[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str):
        raise ValueError(f"field {key!r} missing")
    return value


def _opt_str(data: Mapping[str, Any], key: str) -> str | None:
    value = data.get(key)
    return value if isinstance(value, str) else None


@dataclass(frozen=True, slots=True)
class AppRef:
    """An app as seen by its author (subset of ``AppOut``)."""

    id: str
    slug: str
    name: str
    team: str | None = None
    state: str | None = None
    current_release_id: str | None = None

    @classmethod
    def parse(cls, data: Mapping[str, Any]) -> Self:
        """Build from an ``AppOut`` object."""
        return cls(
            _str(data, "id"),
            _str(data, "slug"),
            _str(data, "name"),
            _opt_str(data, "team"),
            _opt_str(data, "state"),
            _opt_str(data, "current_release_id"),
        )


@dataclass(frozen=True, slots=True)
class Draft:
    """A named draft and its head commit (``DraftOut``)."""

    name: str
    head_sha: str
    updated_at: str | None = None

    @classmethod
    def parse(cls, data: Mapping[str, Any]) -> Self:
        """Build from a ``DraftOut`` object."""
        return cls(_str(data, "name"), _str(data, "head_sha"), _opt_str(data, "updated_at"))


@dataclass(frozen=True, slots=True)
class Commit:
    """One commit of the app's history (``CommitOut``)."""

    sha: str
    parent_sha: str | None
    draft: str
    message: str
    via: str
    created_at: str

    @classmethod
    def parse(cls, data: Mapping[str, Any]) -> Self:
        """Build from a ``CommitOut`` object."""
        return cls(
            _str(data, "sha"),
            _opt_str(data, "parent_sha"),
            _str(data, "draft"),
            _str(data, "message"),
            _str(data, "via"),
            _str(data, "created_at"),
        )


@dataclass(frozen=True, slots=True)
class FileChange:
    """One change in a commit: ``content`` ``None`` deletes the file."""

    path: str
    content: bytes | None

    def to_wire(self) -> dict[str, Any]:
        """Wire form (``FileIn``): ``content_base64`` ``null`` deletes."""
        return {
            "path": self.path,
            "content_base64": None if self.content is None else _b64(self.content),
        }

    @property
    def digest(self) -> str | None:
        """Content hash used in idempotency keys (``None`` for a deletion)."""
        return None if self.content is None else hashlib.sha256(self.content).hexdigest()


@dataclass(frozen=True, slots=True)
class Release:
    """One immutable release of an app (``ReleaseOut``)."""

    id: str
    number: int
    commit_sha: str
    status: str
    tier: str
    data_class: str
    reviewed: bool
    digest: str
    created_at: str
    promoted_at: str | None
    current: bool = False

    @property
    def version(self) -> str:
        """Human-facing version label (the release number)."""
        return str(self.number)

    @classmethod
    def parse(cls, data: Mapping[str, Any]) -> Self:
        """Build from a ``ReleaseOut`` object."""
        number = data.get("number")
        if not isinstance(number, int) or isinstance(number, bool):
            raise ValueError("field 'number' missing")
        return cls(
            id=_str(data, "id"),
            number=number,
            commit_sha=_str(data, "commit_sha"),
            status=_str(data, "status"),
            tier=_str(data, "tier"),
            data_class=_str(data, "data_class"),
            reviewed=data.get("reviewed") is True,
            digest=_str(data, "digest"),
            created_at=_str(data, "created_at"),
            promoted_at=_opt_str(data, "promoted_at"),
        )

    def to_dict(self) -> dict[str, Any]:
        """JSON form for ``--json`` output."""
        return {
            "id": self.id,
            "version": self.number,
            "commit": self.commit_sha,
            "status": self.status,
            "tier": self.tier,
            "data_class": self.data_class,
            "reviewed": self.reviewed,
            "digest": self.digest,
            "created_at": self.created_at,
            "promoted_at": self.promoted_at,
            "current": self.current,
        }


@dataclass(frozen=True, slots=True)
class ReleaseDetail:
    """A release with its manifest (``ReleaseDetailOut``)."""

    release: Release
    manifest: Mapping[str, Any] = field(default_factory=dict)


class ApiClient:
    """Thin, typed wrapper around the control-plane REST API.

    ``http`` is an :class:`httpx.AsyncClient` owned by the caller (tests pass
    one with a mock transport); the client only adds the base URL, the bearer
    token and error mapping. Redirects are never followed: a redirect could
    carry the bearer token to another host.
    """

    def __init__(self, server: str, token: str, http: httpx.AsyncClient) -> None:
        self._base = server.rstrip("/") + API_PREFIX
        self._server = server.rstrip("/")
        self._token = token
        self._http = http

    @staticmethod
    def new_http_client() -> httpx.AsyncClient:
        """HTTP client with conservative defaults (no redirects, bounded timeouts)."""
        return httpx.AsyncClient(
            timeout=_DEFAULT_TIMEOUT,
            follow_redirects=False,
        )

    # -- transport ---------------------------------------------------------
    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        body: Any = None,
        idempotency: str | None = None,
    ) -> httpx.Response:
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/json, application/problem+json",
        }
        if idempotency is not None:
            headers["Idempotency-Key"] = idempotency
        try:
            response = await self._http.request(
                method,
                self._base + path,
                params=params,
                json=body,
                headers=headers,
            )
        except httpx.HTTPError as exc:
            raise CliError(
                f"Cannot reach the papaia Studio server at {self._server}. Check the address and "
                "your network connection.",
                code="unreachable",
            ) from exc
        if response.status_code >= _HTTP_ERROR_FLOOR:
            raise problem_from(response)
        return response

    async def _json_any(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        body: Any = None,
        idempotency: str | None = None,
    ) -> Any:
        response = await self._request(
            method, path, params=params, body=body, idempotency=idempotency
        )
        if response.status_code == _HTTP_NO_CONTENT or not response.content:
            return {}
        try:
            return response.json()
        except ValueError as exc:
            raise _unreadable() from exc

    async def _json(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        body: Any = None,
        idempotency: str | None = None,
    ) -> dict[str, Any]:
        data = await self._json_any(method, path, params=params, body=body, idempotency=idempotency)
        if not isinstance(data, dict):
            raise _unreadable()
        return data

    async def _list(self, path: str) -> list[dict[str, Any]]:
        """A collection returned as a bare JSON array."""
        data = await self._json_any("GET", path)
        if not isinstance(data, list):
            raise _unreadable()
        return [item for item in data if isinstance(item, dict)]

    async def _pages(
        self, path: str, params: Mapping[str, str] | None = None
    ) -> AsyncIterator[dict[str, Any]]:
        query = {"limit": _PAGE_SIZE, **(params or {})}
        for _ in range(_MAX_PAGES):
            data = await self._json("GET", path, params=query)
            items = data.get("items")
            if not isinstance(items, list):
                raise _unreadable()
            for item in items:
                if isinstance(item, dict):
                    yield item
            token = data.get("next_page_token")
            if not isinstance(token, str) or not token:
                return
            query["page_token"] = token
        raise CliError("The server returned too many pages. Narrow the request and try again.")

    # -- caller ------------------------------------------------------------
    async def me(self) -> dict[str, Any]:
        """The caller as the control plane sees them (``MeOut``)."""
        return await self._json("GET", "/me")

    # -- apps --------------------------------------------------------------
    async def list_apps(self, *, mine: bool = True) -> list[AppRef]:
        """Apps the caller owns (or, for readers and admins with ``mine=False``, all)."""
        params = {"mine": "true" if mine else "false"}
        return [_parse(AppRef.parse, item) async for item in self._pages("/apps", params)]

    async def find_app(self, slug: str) -> AppRef | None:
        """The caller's app with ``slug``, if any.

        The control plane lists apps without a slug filter, so the client
        pages through the caller's own apps; authors own few apps, and a
        non-owner cannot push to an app anyway.
        """
        async for item in self._pages("/apps", {"mine": "true"}):
            app = _parse(AppRef.parse, item)
            if app.slug == slug:
                return app
        return None

    async def get_app(self, app_id: str) -> AppRef:
        """One app by id."""
        return _parse(AppRef.parse, await self._json("GET", f"/apps/{_seg(app_id)}"))

    async def create_app(
        self,
        *,
        slug: str,
        name: str,
        team: str,
        description: str = "",
        files: Mapping[str, bytes] | None = None,
        via: str,
    ) -> AppRef:
        """Register a new app with a ``main`` draft holding ``files`` (caller becomes owner)."""
        body: dict[str, Any] = {
            "slug": slug,
            "name": name,
            "team": team,
            "description": description,
            "via": via,
        }
        digests: list[tuple[str, str | None]] = []
        if files is not None:
            changes = [FileChange(path, content) for path, content in sorted(files.items())]
            body["files"] = [change.to_wire() for change in changes]
            digests = [(c.path, c.digest) for c in changes]
        key = idempotency_key("create_app", slug, name, team, description, via, digests)
        data = await self._json("POST", "/apps", body=body, idempotency=key)
        return _parse(AppRef.parse, data)

    # -- drafts and commits ------------------------------------------------
    async def list_drafts(self, app_id: str) -> list[Draft]:
        """Drafts of an app (owners only)."""
        return [_parse(Draft.parse, d) for d in await self._list(f"/apps/{_seg(app_id)}/drafts")]

    async def get_draft(self, app_id: str, name: str) -> Draft:
        """One draft by name or a plain-language error."""
        for draft in await self.list_drafts(app_id):
            if draft.name == name:
                return draft
        raise CliError(
            "This draft does not exist. Run 'papaia-studio drafts' to see the drafts of the app.",
            1,
            code="draft_not_found",
        )

    async def publish_preview(self, app_id: str, draft: str) -> dict[str, Any]:
        """The server's review preview of a draft (tier, approvers, check report).

        Computed with the tenant's catalog and preset, so it is authoritative;
        a local computation cannot know the classes of connector tools and views.
        """
        return await self._json("GET", f"/apps/{_seg(app_id)}/drafts/{_seg(draft)}/publish-preview")

    async def create_draft(self, app_id: str, name: str, from_commit: str | None = None) -> Draft:
        """Start a new draft from a commit (default: head of ``main``)."""
        body = {"name": name, "from_commit": from_commit}
        data = await self._json(
            "POST",
            f"/apps/{_seg(app_id)}/drafts",
            body=body,
            idempotency=idempotency_key("create_draft", app_id, name, from_commit),
        )
        return _parse(Draft.parse, data)

    async def list_commits(self, app_id: str, draft: str | None = None) -> list[Commit]:
        """Commit history, optionally of one draft."""
        params = {"draft": draft} if draft else None
        return [
            _parse(Commit.parse, item)
            async for item in self._pages(f"/apps/{_seg(app_id)}/commits", params)
        ]

    async def commit(
        self,
        app_id: str,
        *,
        draft: str,
        parent: str,
        message: str,
        changes: Sequence[FileChange],
        via: str,
    ) -> Commit:
        """Add a commit on top of ``parent``; a stale parent is a conflict (409)."""
        body = {
            "draft": draft,
            "parent": parent,
            "message": message,
            "via": via,
            "changes": [change.to_wire() for change in changes],
        }
        key = idempotency_key(
            "commit", app_id, draft, parent, message, [(c.path, c.digest) for c in changes]
        )
        data = await self._json("POST", f"/apps/{_seg(app_id)}/commits", body=body, idempotency=key)
        return _parse(Commit.parse, data)

    async def list_files(self, app_id: str, sha: str) -> dict[str, int]:
        """Paths and sizes of the files of a commit."""
        data = await self._json("GET", f"/apps/{_seg(app_id)}/commits/{_seg(sha)}/files")

        def parse(d: Mapping[str, Any]) -> dict[str, int]:
            files = d["files"]
            if not isinstance(files, dict):
                raise TypeError("files")
            return {str(path): int(size) for path, size in files.items()}

        return _parse(parse, data)

    async def read_file(self, app_id: str, sha: str, path: str) -> bytes:
        """Content of one file of a commit."""
        safe_path = normalize_bundle_path(path)
        if safe_path is None:
            raise CliError("The file path is not valid inside an app.", 1, code="invalid_path")
        data = await self._json(
            "GET",
            f"/apps/{_seg(app_id)}/commits/{_seg(sha)}/files/{quote(safe_path, safe='/')}",
        )
        return _parse(lambda d: _unb64(d.get("content_base64")), data)

    async def read_files(self, app_id: str, sha: str, paths: Iterable[str]) -> dict[str, bytes]:
        """Several files of a commit, read with bounded parallelism."""
        limit = asyncio.Semaphore(_PARALLEL_READS)

        async def one(path: str) -> tuple[str, bytes]:
            async with limit:
                return path, await self.read_file(app_id, sha, path)

        pairs = await asyncio.gather(*(one(p) for p in sorted(set(paths))))
        return dict(pairs)

    async def snapshot(self, app_id: str, sha: str) -> dict[str, bytes]:
        """All files of a commit."""
        return await self.read_files(app_id, sha, await self.list_files(app_id, sha))

    # -- releases ----------------------------------------------------------
    async def list_releases(self, app_id: str, current_id: str | None = None) -> list[Release]:
        """All releases of an app, newest first; ``current_id`` marks the live one."""
        releases = [
            _parse(Release.parse, item)
            async for item in self._pages(f"/apps/{_seg(app_id)}/releases")
        ]
        marked = [replace(r, current=r.id == current_id) for r in releases]
        return sorted(marked, key=lambda r: r.number, reverse=True)

    async def get_release(self, app_id: str, release_id: str) -> ReleaseDetail:
        """A release with its manifest."""
        data = await self._json("GET", f"/apps/{_seg(app_id)}/releases/{_seg(release_id)}")

        def parse(d: Mapping[str, Any]) -> ReleaseDetail:
            manifest = d.get("manifest")
            return ReleaseDetail(Release.parse(d), manifest if isinstance(manifest, dict) else {})

        return _parse(parse, data)

    # -- configuration as code --------------------------------------------
    async def list_collection(self, collection: str) -> list[dict[str, Any]]:
        """All entries of a catalog collection (bare JSON array)."""
        return await self._list(f"/{_seg(collection)}")

    async def list_tools(self, connector: str) -> list[dict[str, Any]]:
        """Pinned tools of a connector."""
        return await self._list(f"/connectors/{_seg(connector)}/tools")

    async def put_document(
        self, collection: str, name: str, body: Mapping[str, Any]
    ) -> dict[str, Any]:
        """Create or replace one catalog entry."""
        return await self._json(
            "PUT",
            f"/{_seg(collection)}/{_seg(name)}",
            body=dict(body),
            idempotency=idempotency_key("put", collection, name, body),
        )

    async def config_documents(self, collection: str) -> list[dict[str, Any]]:
        """Documents of a collection without a table of its own (``name``, ``spec``)."""
        return await self._list(f"/config/{_seg(collection)}")

    async def put_config(
        self, collection: str, name: str, spec: Mapping[str, Any]
    ) -> dict[str, Any]:
        """Store such a document; ``status`` says whether it waits for an approval."""
        body = {"spec": dict(spec)}
        return await self._json(
            "PUT",
            f"/config/{_seg(collection)}/{_seg(name)}",
            body=body,
            idempotency=idempotency_key("config", collection, name, body),
        )

    async def put_tools(self, connector: str, tools: Sequence[Mapping[str, Any]]) -> list[Any]:
        """Pin (or re-pin) tools of a connector; weakening waits for a data owner."""
        body = {"tools": [dict(t) for t in tools]}
        data = await self._json_any(
            "PUT",
            f"/connectors/{_seg(connector)}/tools",
            body=body,
            idempotency=idempotency_key("pin", connector, body),
        )
        return data if isinstance(data, list) else []

    async def similar_apps(self, purpose: str) -> dict[str, Any]:
        """Apps the caller may open whose purpose looks like ``purpose`` (KM-2).

        The control plane compares only apps visible to the token's owner, so
        the answer never reveals that an app the person cannot see exists.
        """
        return await self._json("GET", "/apps/similar", params={"purpose": purpose})

    async def presets(self) -> dict[str, Any]:
        """Built-in presets and the tenant's active preset."""
        return await self._json("GET", "/presets")

    async def propose_policy(self, content: str) -> dict[str, Any]:
        """Propose a preset version (YAML); it takes effect after four-eyes approval."""
        body = {"content": content}
        return await self._json(
            "POST", "/policies", body=body, idempotency=idempotency_key("policy", content)
        )


def _seg(value: str) -> str:
    """One URL path segment; slashes and dots cannot change the route."""
    if value in {"", ".", ".."}:
        raise CliError("An identifier is empty or invalid.", 1, code="invalid_identifier")
    return quote(value, safe="")


def _unreadable() -> CliError:
    return CliError(
        "The server sent an unreadable answer. Please try again.", code="unreadable_response"
    )


def _parse[T](parser: Callable[[Any], T], data: Any) -> T:
    try:
        result = parser(data)
    except (KeyError, TypeError, ValueError) as exc:
        raise CliError(
            "The server sent an unexpected answer. Please try again.", code="unexpected_response"
        ) from exc
    return result


def problem_from(response: httpx.Response) -> ApiError:
    """Map an error response (problem+json or bare) to :class:`ApiError`."""
    try:
        data = response.json()
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    retry: int | None = None
    raw_retry = response.headers.get("Retry-After")
    if raw_retry is not None and raw_retry.isdigit():
        retry = int(raw_retry)
    fields: list[str] = []
    errors = data.get("errors")
    for item in errors if isinstance(errors, list) else []:
        loc = item.get("loc") if isinstance(item, dict) else None
        if isinstance(loc, list) and loc:
            fields.append(".".join(str(part) for part in loc))
    findings = data.get("findings")
    return ApiError(
        status=response.status_code,
        code=_opt_str(data, "code"),
        title=_opt_str(data, "title"),
        detail=_opt_str(data, "detail"),
        retry_after=retry,
        reason_code=_opt_str(data, "reason_code"),
        fields=fields,
        findings=[f for f in findings if isinstance(f, dict)] if isinstance(findings, list) else (),
    )
