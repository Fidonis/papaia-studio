"""The builder tools (spec section 11) as plain, testable async methods.

:class:`BuilderService` implements ``list_templates``, ``create_draft``,
``read_file``, ``apply_patch``, ``get_manifest_schema``, ``run_check`` and
``request_publish``, the person's own lists ``list_my_apps`` and
``list_my_tasks`` (what the workplace shows on its start page, ADR-0094), and
the standard operations ``describe_access`` and
``check_access`` of the kit's exposes contract (the add-on declares the server
as the `exposes` entry ``studio.builder``). The MCP layer in
:mod:`papaia_studio_builder_mcp.server` only authenticates and forwards.

Invariants (each has a test):

* **Never publishes.** No method calls a promote, release or review endpoint.
  ``request_publish`` reads the draft (to confirm it exists and is visible to
  the caller) and returns a console link; the human publishes there
  (spec principle 8, threat model TB9).
* **Data ceiling.** File content leaves only through
  :func:`papaia_studio_builder_mcp.ceiling.release_file`; check results carry codes
  and locations, never finding details or SBOM data (ADR-0008).
* **The human is the author.** Every write is a commit made with a token
  exchanged for the calling person; the server records ``via: builder``
  for the provenance label (BLD-06). Qualification and ownership are checked
  by the control plane on every write (QUA-03).

Drafts are the control plane's named drafts (``main`` is created with the
app); the ``draft_id`` of the tools is that name. File contents are read per
commit (``/apps/{id}/commits/{sha}/files``), never from a release, so the
builder only ever sees what the person could edit in the console builder.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from typing import Any, Final, Literal, Protocol
from urllib.parse import quote

import httpx

from papaia_studio_builder_mcp.auth import BuilderIdentity
from papaia_studio_builder_mcp.ceiling import manifest_or_none, release_file
from papaia_studio_builder_mcp.patching import PatchError, apply_patch
from papaia_studio_cli.admin import documents_from_server
from papaia_studio_cli.api import DEFAULT_DRAFT, ApiClient, AppRef, Draft, FileChange
from papaia_studio_cli.configdocs import ConfigKind, catalog_from_documents
from papaia_studio_cli.errors import ApiError, CliError
from papaia_studio_cli.templates import (
    TemplateError,
    list_templates,
    load_template,
    personalize_manifest,
)
from papaia_studio_cli.workflows import console_link
from papaia_studio_core.catalog import CatalogView
from papaia_studio_core.checks import Bundle, CheckConfig, CheckReport, run_checks
from papaia_studio_core.checks.bundle import normalize_bundle_path
from papaia_studio_core.manifest import (
    MANIFEST_FILENAME,
    ManifestError,
    load_manifest,
    manifest_json_schema,
)
from papaia_studio_core.messages import message
from papaia_studio_core.promptpack import prompt_pack

__all__ = ["SOURCE_BUILDER", "BuilderError", "BuilderService", "TokenSource", "sanitize_report"]

logger = logging.getLogger(__name__)

SOURCE_BUILDER: Final = "builder"
_MAX_MESSAGE_CHARS: Final = 500
#: ``find_apps`` limits (KM-2). The control plane returns at most five matches
#: today; the tool accepts up to 25 so that a later server change needs no
#: client change.
FIND_APPS_MAX: Final = 25
# Shared find contract of the suite (purpose 3-500 characters, limit 1-25, item core
# name/purpose/team/link/score); changes to the core raise the version.
FIND_FORMAT: Final = "papaia.find/1"
#: The named target of the surface ``studio`` that opens an item by its ``id``.
FIND_TARGET: Final = "app_run"
_SIMILAR_HINT_COUNT: Final = 3
_SIMILAR_HINT_SCORE: Final = 0.5
_FIND_APPS_NOTE: Final = (
    "Only apps you may open are compared. If one fits, ask its team before building a new "
    "app; a link opens it in papaia Studio."
)
_CATALOG_KINDS: Final = (ConfigKind.CONNECTOR, ConfigKind.VIEW, ConfigKind.LLM_MODEL)
#: The standard operations of a person-serving MCP entry (kit exposes v1): the only
#: resource type here is an app by its address. On an app the caller owns the builder
#: reads drafts and commits to them (the control plane still checks qualification and
#: ownership on every write, QUA-03); it never deletes.
APP_RESOURCE: Final = "app"
ACCESS_RIGHTS: Final = ("read", "write", "delete")
OWN_APP_RIGHTS: Final = ("read", "write")
CHECK_ACCESS_MAX: Final = 100
#: The person's own lists follow the shapes of a start-page widget (kit exposes v1,
#: Widgets): at most ten items, plain titles, keys that fit an address.
MY_LIST_MAX: Final = 10
_TITLE_MAX: Final = 200
_KEY: Final = re.compile(r"[A-Za-z0-9-]{1,64}")
_TIME: Final = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,9})?(Z|[+-]\d{2}:\d{2})")
# Control characters, line separators, lone surrogates, marks that reorder text and
# invisible ones. The joiners U+200C and U+200D belong to words and emoji and stay.
_HIDDEN: Final = re.compile(
    r"[\x00-\x1f\x7f-\x9f\u061c\u200b\u200e\u200f\u2028\u2029\u202a-\u202e\u2066-\u2069\ufeff"
    r"\ud800-\udfff]"
)


class BuilderError(Exception):
    """A tool failure with a plain-language message for the builder client."""


class TokenSource(Protocol):
    """Provides control-plane tokens for a builder identity (RFC 8693 in production)."""

    async def api_token(self, identity: BuilderIdentity) -> str:
        """Token for the control-plane API on behalf of ``identity``."""
        ...


class _PersonalApi(ApiClient):
    """The person's own lists, which only the builder channel reads (ADR-0094)."""

    async def my_apps(self) -> dict[str, Any]:
        """Favourites and recently used apps, only those the person can open now."""
        return await self._json("GET", "/me/apps")

    async def my_tasks(self) -> dict[str, Any]:
        """The person's open tasks in Studio (``papaia.task-item/1``), never Flow's."""
        return await self._json("GET", "/me/tasks")


def _plain_title(value: Any) -> str:
    """One line of plain text of at most 200 characters; empty when nothing is left."""
    if not isinstance(value, str):
        return ""
    return " ".join(_HIDDEN.sub(" ", value).split())[:_TITLE_MAX].rstrip()


def _task_title(item: dict[str, Any], locale: str) -> str:
    """The task's title in the person's language; German when the language is unknown."""
    title = item.get("title")
    if not isinstance(title, dict):
        return ""
    preferred = "en" if locale and not locale.lower().startswith("de") else "de"
    return _plain_title(title.get(preferred)) or _plain_title(title.get("de"))


def _dicts(value: Any) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def sanitize_report(report: CheckReport) -> dict[str, Any]:
    """Codes and locations only (ADR-0008): no finding details, no SBOM."""
    return {
        "blocked": report.blocked,
        "counts": report.to_dict()["counts"],
        "risk_tier": report.risk.tier.value if report.risk is not None else None,
        "review_required": report.diff.requires_review if report.diff is not None else None,
        "findings": [
            {
                "severity": f.severity.value,
                "code": f.code.value,
                "file": f.file,
                "line": f.line,
                "message": message(f.message_key),
            }
            for f in report.findings
        ],
    }


def _commit_message(text: str) -> str:
    cleaned = " ".join(text.split())
    if not cleaned:
        raise BuilderError("Describe the change in a short commit message.")
    return cleaned[:_MAX_MESSAGE_CHARS]


class BuilderService:
    """Implementation of the builder tools for one deployment."""

    def __init__(
        self,
        *,
        api_url: str,
        public_url: str,
        tokens: TokenSource,
        http: httpx.AsyncClient,
    ) -> None:
        self._api_url = api_url
        self._public_url = public_url
        self._tokens = tokens
        self._http = http

    async def _api(self, identity: BuilderIdentity) -> _PersonalApi:
        return _PersonalApi(self._api_url, await self._tokens.api_token(identity), self._http)

    def _run_link(self, app_id: str) -> str:
        """Where the app opens. The id keeps working when the address (slug) changes."""
        return f"{self._public_url.rstrip('/')}/run/{quote(app_id, safe='')}"

    async def _app(self, api: ApiClient, slug: str) -> AppRef:
        app = await api.find_app(slug)
        if app is None:
            raise BuilderError("This app does not exist, or you cannot see it.")
        return app

    async def _draft(self, api: ApiClient, app: AppRef, draft_id: str) -> Draft:
        try:
            return await api.get_draft(app.id, draft_id)
        except CliError as exc:
            raise BuilderError(
                "This draft does not exist. Use the draft name returned by create_draft "
                "(usually 'main')."
            ) from exc

    async def _catalog(self, api: ApiClient) -> CatalogView:
        """Catalog for class lookups; unavailable means empty, i.e. everything highest."""
        try:
            documents = await documents_from_server(api, _CATALOG_KINDS)
        except (ApiError, CliError):
            logger.info("catalog unavailable for builder; treating resources as highest class")
            return CatalogView()
        return catalog_from_documents(documents)

    def _similar_item(self, item: dict[str, Any]) -> dict[str, Any]:
        """Only what helps to decide and to open the app; no owners or data classes (KM-2)."""
        app_id = str(item.get("id", ""))
        score, features = item.get("score"), item.get("features")
        return {
            "id": app_id,
            "target": FIND_TARGET,
            "name": item.get("name"),
            "purpose": item.get("purpose"),
            "team": item.get("team"),
            "tier": item.get("tier"),
            "link": self._run_link(app_id),
            "score": round(float(score), 3) if isinstance(score, int | float) else 0.0,
            # "display" and "voice"; empty when the control plane names none.
            "features": [str(f) for f in features] if isinstance(features, list) else [],
        }

    async def _similar(self, api: ApiClient, purpose: str) -> tuple[list[dict[str, Any]], int]:
        data = await api.similar_apps(purpose)
        raw = data.get("items")
        items = (
            [self._similar_item(i) for i in raw if isinstance(i, dict)]
            if isinstance(raw, list)
            else []
        )
        legacy = data.get("legacy_tools")
        return items, legacy if isinstance(legacy, int) and not isinstance(legacy, bool) else 0

    async def _own_apps(self, api: ApiClient) -> list[str]:
        """Addresses of the apps the caller owns: the apps the other tools work on."""
        return sorted({app.slug for app in await api.list_apps(mine=True)})

    # -- standard operations (kit exposes v1, V-05) ---------------------------
    async def describe_access(self, identity: BuilderIdentity) -> dict[str, Any]:
        """Which apps the caller may work on here and with which rights; addresses only."""
        api = await self._api(identity)
        own = await self._own_apps(api)
        scopes = (
            [{"resource_type": APP_RESOURCE, "ids_or_pattern": own, "rights": list(OWN_APP_RIGHTS)}]
            if own
            else []
        )
        return {"scopes": scopes, "as_of": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}

    async def check_access(
        self, identity: BuilderIdentity, *, resources: list[dict[str, str]], right: str
    ) -> dict[str, Any]:
        """For each asked resource, in order, whether the caller holds ``right``; no content."""
        if right not in ACCESS_RIGHTS:
            raise BuilderError("The right must be read, write or delete.")
        if len(resources) > CHECK_ACCESS_MAX:
            raise BuilderError(f"Ask about at most {CHECK_ACCESS_MAX} apps at a time.")
        own: set[str] = set()
        if right in OWN_APP_RIGHTS and resources:
            own = set(await self._own_apps(await self._api(identity)))
        return {
            "results": [
                {
                    "type": item["type"],
                    "id": item["id"],
                    "allowed": item["type"] == APP_RESOURCE and item["id"] in own,
                }
                for item in resources
            ]
        }

    # -- tools -------------------------------------------------------------------
    def get_build_rules(self, locale: str | None) -> dict[str, Any]:
        """Build rules and vetted libraries (the same answer as the prompt-pack route)."""
        return prompt_pack(locale)

    async def find_apps(
        self, identity: BuilderIdentity, *, purpose: str, limit: int = 10
    ) -> dict[str, Any]:
        """Existing apps with a similar purpose, compared with the caller's own rights."""
        cleaned = " ".join(purpose.split())
        if not 3 <= len(cleaned) <= 500:  # noqa: PLR2004 - contract bounds
            raise BuilderError("Describe the purpose in 3 to 500 characters.")
        if not 1 <= limit <= FIND_APPS_MAX:
            raise BuilderError(f"The limit must be between 1 and {FIND_APPS_MAX}.")
        api = await self._api(identity)
        items, legacy = await self._similar(api, cleaned)
        return {
            "format": FIND_FORMAT,
            "items": items[:limit],
            "legacy_tools": legacy,
            "note": _FIND_APPS_NOTE,
        }

    async def list_my_apps(
        self,
        identity: BuilderIdentity,
        *,
        which: Literal["favourites", "recent"],
        limit: int = MY_LIST_MAX,
    ) -> dict[str, Any]:
        """The caller's favourite or recently used apps, newest first (possibly none)."""
        if which not in {"favourites", "recent"}:
            raise BuilderError("Choose favourites or recent.")
        self._check_limit(limit)
        data = await (await self._api(identity)).my_apps()
        items: list[dict[str, Any]] = []
        for app in _dicts(data.get(which)):
            app_id = str(app.get("id", ""))
            title = _plain_title(app.get("name")) or _plain_title(app.get("slug"))
            if title and _KEY.fullmatch(app_id):
                items.append({"title": title, "key": app_id, "link": self._run_link(app_id)})
        return {"items": items[:limit]}

    async def list_my_tasks(
        self, identity: BuilderIdentity, *, limit: int = MY_LIST_MAX
    ) -> dict[str, Any]:
        """The caller's open tasks in Studio: their number and the first titles.

        ``count`` counts Studio's tasks only; those of other modules reach the
        workplace from the modules themselves. Subject, folder and references
        stay out: a start page needs a title and since when it waits.
        """
        self._check_limit(limit)
        tasks = _dicts((await (await self._api(identity)).my_tasks()).get("tasks"))
        items: list[dict[str, Any]] = []
        for task in tasks[:limit]:
            item = {"title": _task_title(task, identity.locale) or "-"}
            since = task.get("created_at")
            if isinstance(since, str) and _TIME.fullmatch(since):
                item["time"] = since
            items.append(item)
        return {"count": len(tasks), "items": items}

    @staticmethod
    def _check_limit(limit: int) -> None:
        if not 1 <= limit <= MY_LIST_MAX:
            raise BuilderError(f"The limit must be between 1 and {MY_LIST_MAX}.")

    async def _similar_hint(self, api: ApiClient, purpose: str | None) -> list[dict[str, Any]]:
        """Top matches for ``create_draft``; a failure never blocks creating the draft."""
        if not purpose or len(purpose.strip()) < 3:  # noqa: PLR2004 - route minimum
            return []
        try:
            items, _ = await self._similar(api, purpose.strip()[:500])
        except (ApiError, CliError):
            logger.info("similar apps unavailable; create_draft continues without the hint")
            return []
        return [i for i in items if i["score"] >= _SIMILAR_HINT_SCORE][:_SIMILAR_HINT_COUNT]

    def list_templates(self) -> list[dict[str, str]]:
        """Starter templates with their descriptions."""
        return [{"name": t.name, "description": t.description} for t in list_templates()]

    def get_manifest_schema(self) -> dict[str, Any]:
        """JSON Schema of ``papaia-studio.yaml`` (public, versioned specification)."""
        return manifest_json_schema()

    async def create_draft(
        self,
        identity: BuilderIdentity,
        *,
        template: str,
        slug: str,
        name: str | None = None,
    ) -> dict[str, Any]:
        """New app from a template, with its first draft."""
        try:
            files = personalize_manifest(load_template(template), slug, name)
        except TemplateError as exc:
            raise BuilderError(str(exc)) from exc
        manifest = load_manifest(files[MANIFEST_FILENAME].decode("utf-8"))
        api = await self._api(identity)
        if await api.find_app(slug) is not None:
            raise BuilderError(
                "An app with this address already exists. Choose another slug, or work on an "
                "existing draft of that app."
            )
        meta = manifest.metadata
        app = await api.create_app(
            slug=slug,
            name=meta.name,
            team=meta.team,
            description=meta.description,
            files=files,
            via=SOURCE_BUILDER,
        )
        draft = await api.get_draft(app.id, DEFAULT_DRAFT)
        result: dict[str, Any] = {
            "app": app.slug,
            "draft_id": draft.name,
            "commit_id": draft.head_sha,
            "files": sorted(files),
        }
        # A hint only: the app exists already, the person decides what to do.
        similar = await self._similar_hint(api, meta.purpose or meta.name)
        if similar:
            result["similar_apps"] = similar
        return result

    async def read_file(
        self, identity: BuilderIdentity, *, app: str, draft_id: str, path: str
    ) -> dict[str, Any]:
        """One file of a draft, filtered by the caller's data ceiling."""
        safe_path = normalize_bundle_path(path)
        if safe_path is None:
            raise BuilderError("The file path is not valid inside an app.")
        api = await self._api(identity)
        found = await self._app(api, app)
        head = await self._draft(api, found, draft_id)
        listing = await api.list_files(found.id, head.head_sha)
        if safe_path not in listing:
            return {
                "path": safe_path,
                "content": None,
                "reason": "not_found",
                "files": sorted(listing),
            }
        wanted = {safe_path} | ({MANIFEST_FILENAME} & set(listing))
        files = await api.read_files(found.id, head.head_sha, wanted)
        released = release_file(
            safe_path,
            files[safe_path],
            manifest=manifest_or_none(files),
            catalog=await self._catalog(api),
            ceiling=identity.ceiling,
        )
        return released.to_dict() | {"commit_id": head.head_sha}

    async def apply_patch(
        self,
        identity: BuilderIdentity,
        *,
        app: str,
        draft_id: str,
        patch: str,
        message_text: str,
    ) -> dict[str, Any]:
        """Apply a unified diff to the draft head and commit it."""
        commit_message = _commit_message(message_text)
        api = await self._api(identity)
        found = await self._app(api, app)
        head = await self._draft(api, found, draft_id)
        files = await api.snapshot(found.id, head.head_sha)
        try:
            result = apply_patch(files, patch)
        except PatchError as exc:
            raise BuilderError(str(exc)) from exc
        if MANIFEST_FILENAME in result.written:
            try:
                load_manifest(result.files[MANIFEST_FILENAME].decode("utf-8"))
            except ManifestError as exc:
                issues = "; ".join(
                    f"line {i.line}: {i.message}" if i.line else i.message for i in exc.issues[:5]
                )
                raise BuilderError(f"The patched manifest is not valid: {issues}") from exc
        changes = [
            FileChange(p, result.files[p])
            for p in result.written
            if files.get(p) != result.files[p]
        ]
        changes.extend(FileChange(p, None) for p in result.deleted)
        if not changes:
            raise BuilderError("The patch does not change anything.")
        commit = await api.commit(
            found.id,
            draft=head.name,
            parent=head.head_sha,
            message=commit_message,
            changes=changes,
            via=SOURCE_BUILDER,
        )
        report = run_checks(
            Bundle.from_mapping(result.files), CheckConfig(catalog=await self._catalog(api))
        )
        return {
            "commit_id": commit.sha,
            "written": list(result.written),
            "deleted": list(result.deleted),
            "check": sanitize_report(report),
        }

    async def run_check(
        self, identity: BuilderIdentity, *, app: str, draft_id: str
    ) -> dict[str, Any]:
        """The server's check pipeline on the draft head, sanitised."""
        api = await self._api(identity)
        found = await self._app(api, app)
        head = await self._draft(api, found, draft_id)
        files = await api.snapshot(found.id, head.head_sha)
        report = run_checks(
            Bundle.from_mapping(files), CheckConfig(catalog=await self._catalog(api))
        )
        return sanitize_report(report) | {"commit_id": head.head_sha}

    async def request_publish(
        self, identity: BuilderIdentity, *, app: str, draft_id: str
    ) -> dict[str, Any]:
        """Console link where a human reviews and requests publishing. Never publishes."""
        api = await self._api(identity)
        found = await self._app(api, app)
        draft = await self._draft(api, found, draft_id)
        return {
            "console_url": console_link(self._public_url, found, draft.name),
            "commit_id": draft.head_sha,
            "published": False,
            "message": (
                "Publishing is a human decision. Open the link, review the capability changes "
                "and the data sheet, and request publishing there."
            ),
        }
