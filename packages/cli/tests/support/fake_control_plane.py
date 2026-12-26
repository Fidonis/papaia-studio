"""An in-memory control plane behind ``respx`` that speaks the real API contract.

State: apps owned by the caller, named drafts with commit histories, releases,
and the catalog collections used by ``admin apply``. Every request is first
validated with :mod:`openapi_contract` (route, parameters, body) and every
response is validated against the response schema, so tests that pass against
this fake also pass the contract of ``services/control-plane/openapi.json``.

Requests are recorded in :attr:`FakeControlPlane.calls` as
``(method, template, body)`` so tests can assert what a command sent, and in
particular what it did not send (publishing routes).
"""

from __future__ import annotations

import base64
import hashlib
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
import respx
from openapi_contract import Operation, contract

__all__ = ["NOW", "FakeControlPlane"]

NOW = "2026-11-14T08:00:00Z"
_PAGE = 2


#: Routes the CLI and the builder MCP server use. Publishing, promoting,
#: rolling back and approving are deliberately absent (console only).
SERVED_ROUTES: frozenset[str] = frozenset(
    {
        "GET /api/v1/me",
        "GET /api/v1/apps",
        "POST /api/v1/apps",
        "GET /api/v1/apps/similar",
        "GET /api/v1/apps/{app_id}",
        "GET /api/v1/apps/{app_id}/drafts",
        "POST /api/v1/apps/{app_id}/drafts",
        "GET /api/v1/apps/{app_id}/drafts/{draft}/publish-preview",
        "GET /api/v1/apps/{app_id}/commits",
        "POST /api/v1/apps/{app_id}/commits",
        "GET /api/v1/apps/{app_id}/commits/{sha}/files",
        "GET /api/v1/apps/{app_id}/commits/{sha}/files/{path}",
        "GET /api/v1/apps/{app_id}/releases",
        "GET /api/v1/apps/{app_id}/releases/{release_id}",
        "GET /api/v1/connectors",
        "PUT /api/v1/connectors/{name}",
        "GET /api/v1/connectors/{name}/tools",
        "PUT /api/v1/connectors/{name}/tools",
        "GET /api/v1/views",
        "PUT /api/v1/views/{name}",
        "GET /api/v1/llm-models",
        "PUT /api/v1/llm-models/{alias}",
        "GET /api/v1/data-sources",
        "PUT /api/v1/data-sources/{name}",
        "GET /api/v1/presets",
        "POST /api/v1/policies",
        "GET /api/v1/config/{collection}",
        "PUT /api/v1/config/{collection}/{name}",
    }
)


def _sha(seed: str) -> str:
    return hashlib.sha1(seed.encode(), usedforsecurity=False).hexdigest()


def problem(status: int, code: str, **extra: Any) -> httpx.Response:
    """An RFC 9457 problem response like the control plane's."""
    body = {
        "type": f"urn:papaia-studio:problem:{code}",
        "title": "Error",
        "status": status,
        "code": code,
    }
    body.update(extra)
    return httpx.Response(status, json=body, headers={"Content-Type": "application/problem+json"})


@dataclass
class _Commit:
    sha: str
    parent: str | None
    draft: str
    message: str
    via: str
    files: dict[str, bytes]


@dataclass
class _App:
    id: str
    slug: str
    name: str
    team: str
    description: str = ""
    current_release_id: str | None = None
    drafts: dict[str, str] = field(default_factory=dict)
    commits: dict[str, _Commit] = field(default_factory=dict)
    order: list[str] = field(default_factory=list)
    releases: list[dict[str, Any]] = field(default_factory=list)

    def out(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "slug": self.slug,
            "name": self.name,
            "description": self.description,
            "team": self.team,
            "state": "draft" if self.current_release_id is None else "released",
            "tier": None,
            "data_class": None,
            "reach": "private",
            "criticality": "low",
            "emergency_contact": None,
            "seasonal": False,
            "forked_from_app_id": None,
            "current_release_id": self.current_release_id,
            "next_recert_due_at": None,
            "last_used_at": None,
            "created_at": NOW,
        }


class FakeControlPlane:
    """Stateful fake; install it on a respx router with :meth:`install`."""

    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/") + "/api/v1"
        self.apps: dict[str, _App] = {}
        self.foreign_apps: list[dict[str, Any]] = []
        #: Answer of ``GET /apps/similar`` (``SimilarAppOut`` items) and the
        #: number of matching legacy tools.
        self.similar: list[dict[str, Any]] = []
        self.similar_legacy = 0
        self.calls: list[tuple[str, str, Any]] = []
        #: Documents of ``/config/{collection}``; ``config_waits``: a second person must approve.
        self.config: dict[str, list[dict[str, Any]]] = {}
        self.config_waits = False
        self.collections: dict[str, list[dict[str, Any]]] = {
            "connectors": [],
            "views": [],
            "llm-models": [],
            "data-sources": [],
        }
        self.tools: dict[str, list[dict[str, Any]]] = {}
        self.active_preset: dict[str, Any] = {"name": "midsize"}
        self.policies: list[str] = []
        #: Tier and verdict of the server's publish preview.
        self.preview_tier = "T"
        self.preview_blocked = False
        self.overrides: dict[str, Callable[[httpx.Request], httpx.Response]] = {}
        self.router: respx.MockRouter | None = None
        self.me = {
            "sub": "user-1",
            "tenant": "default",
            "roles": ["platform_admin"],
            "groups": ["purchasing"],
            "deputy_max_days": 90,
            "qualification": {
                "level": "Q2",
                "maintenance_level": "Q2",
                "state": "valid",
                "valid_until": None,
                "grace_until": None,
                "reminder_days": None,
            },
        }

    # -- setup helpers -------------------------------------------------------
    def add_app(self, slug: str, files: dict[str, bytes], *, team: str = "purchasing") -> _App:
        """An existing app owned by the caller, with ``main`` at one commit."""
        app = _App(str(uuid.uuid4()), slug, slug.replace("-", " ").title(), team)
        self.apps[app.id] = app
        self._commit(app, "main", None, f"Create {slug}", "ui", dict(files))
        return app

    def add_release(
        self, app: _App, *, status: str = "approved", promoted: bool = True, live: bool = True
    ) -> dict[str, Any]:
        """A release of the current ``main`` head."""
        head = app.drafts["main"]
        number = len(app.releases) + 1
        manifest_raw = app.commits[head].files.get("papaia-studio.yaml", b"")
        import yaml  # noqa: PLC0415 - test helper

        release = {
            "id": str(uuid.uuid4()),
            "app_id": app.id,
            "number": number,
            "commit_sha": head,
            "digest": "sha256:" + _sha(f"{app.id}{number}"),
            "status": status,
            "tier": "G",
            "data_class": "internal",
            "reviewed": True,
            "sampled": False,
            "approved_scopes": [],
            "risk": {},
            "diff": [],
            "promoted_at": NOW if promoted else None,
            "created_at": NOW,
            "_manifest": yaml.safe_load(manifest_raw) if manifest_raw else {},
        }
        app.releases.append(release)
        if live:
            app.current_release_id = release["id"]
        return release

    def preview(self, commit_id: str) -> dict[str, Any]:
        """A server publish preview (tier from :attr:`preview_tier`)."""
        return {
            "commit_id": commit_id,
            "capability_diff": [],
            "tier": self.preview_tier,
            "approvers": ["reviewer"] if self.preview_tier != "G" else [],
            "sla_working_days": 2,
            "review_required": self.preview_tier != "G",
            "outcome": "blocked" if self.preview_blocked else "review",
            "data_sheet": {
                "purpose": None,
                "retention_days": None,
                "data_classes": ["internal"],
                "personal_data": False,
                "reach": "team",
                "audience_size": 0,
                "llm_with_data": False,
                "export_formats": [],
                "egress_targets": [],
                "sources": [],
            },
            "check_report": {
                "blocked": self.preview_blocked,
                "counts": {"info": 0, "warn": 0, "block": int(self.preview_blocked)},
                "findings": [],
            },
            "purpose_required": False,
            "retention_required": False,
            "forbidden_purpose": False,
            "works_council": "none",
            "owners": {
                "required": True,
                "accountable_missing": False,
                "deputy_missing": False,
                "deputy": "Erika Muster",
                "emergency_contact_missing": False,
                "may_choose_deputy": True,
            },
            "team_change": None,
            "authorization": {
                "allowed": True,
                "reason_code": "ok",
                "message_key": "ok",
                "required_level": None,
            },
            "triggers": [],
        }

    def head_files(self, app: _App, draft: str = "main") -> dict[str, bytes]:
        """Files at the head of a draft."""
        return dict(app.commits[app.drafts[draft]].files)

    def _commit(  # noqa: PLR0917 - mirrors the commit fields
        self,
        app: _App,
        draft: str,
        parent: str | None,
        message: str,
        via: str,
        files: dict[str, bytes],
    ) -> _Commit:
        sha = _sha(f"{app.id}{len(app.commits)}{message}")
        commit = _Commit(sha, parent, draft, message, via, files)
        app.commits[sha] = commit
        app.order.append(sha)
        app.drafts[draft] = sha
        return commit

    # -- respx wiring ------------------------------------------------------------
    def install(self, router: respx.MockRouter) -> None:
        """Route every ``/api/v1`` request through :meth:`handle`."""
        router.route(url__startswith=self.base).mock(side_effect=self.handle)

    @staticmethod
    def served_routes() -> frozenset[str]:
        """The routes this fake serves; any other route fails the test."""
        return SERVED_ROUTES

    def routes_called(self) -> set[str]:
        """``METHOD /template`` of every call so far."""
        return {f"{m} {t}" for m, t, _ in self.calls}

    def handle(self, request: httpx.Request) -> httpx.Response:
        """Validate, dispatch, validate the answer."""
        spec = contract()
        op = spec.check_request(request)
        body = json.loads(request.content) if request.content else None
        self.calls.append((op.method, op.template, body))
        assert op.key in SERVED_ROUTES, f"{op.key} is not a route the clients may call"
        override = self.overrides.get(op.key)
        response = override(request) if override else self._dispatch(op, request, body)
        spec.check_response(op, response)
        return response

    def _app_for(self, path: str) -> _App | None:
        parts = path.split("/")
        app_id = parts[4].split(":")[0] if len(parts) > 4 else ""  # noqa: PLR2004
        return self.apps.get(app_id)

    def _dispatch(  # noqa: PLR0911, PLR0912, PLR0915 - one branch per route
        self, op: Operation, request: httpx.Request, body: Any
    ) -> httpx.Response:
        key = op.key.removeprefix(op.method + " /api/v1")
        path = request.url.path
        app = self._app_for(path)
        method = op.method
        if key == "/me":
            return httpx.Response(200, json=self.me)
        catalog = self._catalog(key, method, path, body)
        if catalog is not None:
            return catalog
        if key == "/apps" and method == "GET":
            items = [a.out() for a in self.apps.values()]
            if request.url.params.get("mine") == "false":
                items += self.foreign_apps
            return self._page(items, request)
        if key == "/apps/similar":
            return httpx.Response(
                200, json={"items": self.similar[:5], "legacy_tools": self.similar_legacy}
            )
        if key == "/apps" and method == "POST":
            if any(a.slug == body["slug"] for a in self.apps.values()):
                return problem(409, "slug_taken")
            new = _App(
                str(uuid.uuid4()), body["slug"], body["name"], body["team"], body["description"]
            )
            self.apps[new.id] = new
            files = {
                f["path"]: base64.b64decode(f["content_base64"] or "")
                for f in body.get("files") or []
            }
            self._commit(new, "main", None, "Create app", body["via"], files)
            return httpx.Response(201, json=new.out())
        if app is None:
            return problem(404, "not_found")
        if key == "/apps/{app_id}":
            return httpx.Response(200, json=app.out())
        if key == "/apps/{app_id}/drafts" and method == "GET":
            return httpx.Response(
                200,
                json=[
                    {"name": n, "head_sha": s, "updated_at": NOW}
                    for n, s in sorted(app.drafts.items())
                ],
            )
        if key == "/apps/{app_id}/drafts" and method == "POST":
            if body["name"] in app.drafts:
                return problem(409, "draft_exists")
            base = body.get("from_commit") or app.drafts["main"]
            if base not in app.commits:
                return problem(404, "not_found")
            commit = self._commit(
                app,
                body["name"],
                base,
                f"Start draft {body['name']}",
                "api",
                dict(app.commits[base].files),
            )
            return httpx.Response(
                201, json={"name": body["name"], "head_sha": commit.sha, "updated_at": NOW}
            )
        if key == "/apps/{app_id}/drafts/{draft}/publish-preview":
            draft = path.split("/")[6]
            if draft not in app.drafts:
                return problem(404, "not_found")
            return httpx.Response(200, json=self.preview(app.drafts[draft]))
        if key == "/apps/{app_id}/commits" and method == "GET":
            draft = request.url.params.get("draft")
            items = [
                self._commit_out(app.commits[s])
                for s in app.order
                if not draft or app.commits[s].draft == draft
            ]
            return self._page(items, request)
        if key == "/apps/{app_id}/commits" and method == "POST":
            draft = body.get("draft", "main")
            if app.drafts.get(draft) != body["parent"]:
                return problem(
                    409, "draft_moved", detail="The draft changed in the meantime; reload it."
                )
            files = dict(app.commits[body["parent"]].files)
            for change in body["changes"]:
                if change["content_base64"] is None:
                    files.pop(change["path"], None)
                else:
                    files[change["path"]] = base64.b64decode(change["content_base64"])
            commit = self._commit(app, draft, body["parent"], body["message"], body["via"], files)
            return httpx.Response(201, json=self._commit_out(commit))
        if key == "/apps/{app_id}/commits/{sha}/files":
            sha = path.split("/")[6]
            if sha not in app.commits:
                return problem(404, "not_found")
            files = app.commits[sha].files
            return httpx.Response(
                200, json={"commit": sha, "files": {p: len(c) for p, c in files.items()}}
            )
        if key == "/apps/{app_id}/commits/{sha}/files/{path}":
            parts = path.split("/")
            sha, file_path = parts[6], "/".join(parts[8:])
            content = app.commits.get(sha, _Commit("", None, "", "", "", {})).files.get(file_path)
            if content is None:
                return problem(404, "not_found")
            return httpx.Response(
                200, json={"path": file_path, "content_base64": base64.b64encode(content).decode()}
            )
        if key == "/apps/{app_id}/releases" and method == "GET":
            return self._page([self._release_out(r) for r in app.releases], request)
        if key == "/apps/{app_id}/releases/{release_id}":
            release_id = path.split("/")[6]
            for release in app.releases:
                if release["id"] == release_id:
                    detail = self._release_out(release)
                    detail.update(
                        {"manifest": release["_manifest"], "check_report": {}, "sbom": {}}
                    )
                    return httpx.Response(200, json=detail)
            return problem(404, "not_found")
        return problem(501, "not_implemented_in_fake")

    def _catalog(  # noqa: PLR0911 - one branch per route
        self, key: str, method: str, path: str, body: Any
    ) -> httpx.Response | None:
        parts = path.split("/")
        collection = parts[3]
        if key == "/presets":
            return httpx.Response(
                200,
                json={
                    "builtin": ["strict", "midsize", "small"],
                    "active_name": self.active_preset.get("name", "midsize"),
                    "active_version": None,
                    "active": self.active_preset,
                },
            )
        if key == "/policies" and method == "POST":
            self.policies.append(body["content"])
            return httpx.Response(
                201,
                json={
                    "id": str(uuid.uuid4()),
                    "kind": "preset",
                    "version": len(self.policies),
                    "name": "proposal",
                    "content_hash": _sha(body["content"]),
                    "status": "pending",
                    "decided_at": None,
                    "created_at": NOW,
                },
            )
        if key == "/connectors/{name}/tools":
            name = parts[4]
            if method == "PUT":
                self.tools[name] = [self._tool_out(t) for t in body["tools"]]
            return httpx.Response(200, json=self.tools.get(name, []))
        if collection == "config" and method == "GET":
            return httpx.Response(200, json=self.config.get(parts[4], []))
        if collection == "config" and method == "PUT":
            stored = {
                "collection": parts[4],
                "name": parts[5],
                "spec": body["spec"],
                "version": 1,
                "content_hash": "0" * 64,
                "updated_at": None,
            }
            if not self.config_waits:
                self.config[parts[4]] = [stored]
            return httpx.Response(
                202 if self.config_waits else 200,
                json={
                    "collection": parts[4],
                    "name": parts[5],
                    "status": "pending_confirmation" if self.config_waits else "applied",
                    "changed": True,
                    "diff": "",
                    "change_id": str(uuid.uuid4()) if self.config_waits else None,
                },
            )
        if collection in self.collections and len(parts) == 4 and method == "GET":  # noqa: PLR2004
            return httpx.Response(200, json=self.collections[collection])
        if collection in self.collections and len(parts) == 5 and method == "PUT":  # noqa: PLR2004
            entry = self._entry_out(collection, body)
            key_field = "alias" if collection == "llm-models" else "name"
            items = [i for i in self.collections[collection] if i[key_field] != parts[4]]
            self.collections[collection] = [*items, entry]
            return httpx.Response(200, json=entry)
        return None

    @staticmethod
    def _tool_out(pin: dict[str, Any]) -> dict[str, Any]:
        return {
            "name": pin["name"],
            "access": pin.get("access", "read"),
            "data_class": pin["data_class"],
            "required_groups": pin.get("required_groups", []),
            "schema_hash": "h",
            "pinned_at": NOW,
            "observed_schema_hash": None,
            "observed_at": None,
            "drift": False,
            "missing": False,
            "pending_change": None,
        }

    @staticmethod
    def _entry_out(collection: str, body: dict[str, Any]) -> dict[str, Any]:
        common = {"id": str(uuid.uuid4()), "created_at": NOW, "enabled": body.get("enabled", True)}
        if collection == "connectors":
            config = {
                k: body[k] for k in ("token_exchange", "timeout_seconds") if body.get(k) is not None
            }
            plain = {
                k: v for k, v in body.items() if k not in {"token_exchange", "timeout_seconds"}
            }
            defaults = {
                "transport": "streamable_http",
                "location": "local",
                "processor_agreement": False,
            }
            return {**defaults, **plain, **common, "config": config}
        if collection == "views":
            return {
                **common,
                "name": body["name"],
                "definition": {
                    k: body.get(k, d)
                    for k, d in (
                        ("source", None),
                        ("query", None),
                        ("columns", []),
                        ("k_column", "n"),
                        ("max_rows", 1000),
                    )
                },
                "params": body.get("params", {}),
                "data_class": body["data_class"],
                "owner_sub": body["owner"],
                "purpose": body["purpose"],
                "aggregating": body.get("aggregating", False),
                "k_min": body.get("k_min"),
                "required_groups": body.get("required_groups", []),
            }
        if collection == "llm-models":
            backends = body["backends"]
            return {
                **common,
                "alias": body["alias"],
                "backends": backends,
                "location": backends[0]["location"],
                "max_class": backends[0]["max_class"],
                "required_groups": body.get("required_groups", []),
            }
        return {
            **{k: body.get(k) for k in ("name", "kind", "dsn_ref", "base_url", "credential_ref")},
            "pool_max_size": body.get("pool_max_size", 4),
            "statement_timeout_ms": body.get("statement_timeout_ms", 15000),
            **common,
        }

    @staticmethod
    def _commit_out(commit: _Commit) -> dict[str, Any]:
        return {
            "sha": commit.sha,
            "parent_sha": commit.parent,
            "draft": commit.draft,
            "message": commit.message,
            "via": commit.via,
            "created_at": NOW,
        }

    @staticmethod
    def _release_out(release: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in release.items() if not k.startswith("_")}

    @staticmethod
    def _page(items: list[dict[str, Any]], request: httpx.Request) -> httpx.Response:
        """Small pages, so every list exercises page tokens."""
        start = int(request.url.params.get("page_token") or 0)
        chunk = items[start : start + _PAGE]
        token = str(start + _PAGE) if start + _PAGE < len(items) else None
        return httpx.Response(200, json={"items": chunk, "next_page_token": token})
