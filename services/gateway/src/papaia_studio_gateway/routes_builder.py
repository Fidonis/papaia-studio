"""Routes of the server-side builder (ADR-0021, ADR-0058).

=========================================  ===============================================
``POST /gw/v1/builder/chat``               one chat turn; may return a checked proposal
``POST /gw/v1/builder/proposals:apply``    commit a sealed proposal to the draft
``POST /gw/v1/builder/screens``            describe -> block app (``app.screens.json``)
``GET /gw/v1/builder/status``              whether the describe builder is set up
=========================================  ===============================================

All need a shell session and the CSRF header. The draft is read from the
control plane *as the author* (principal assertion with ``ty_channel=builder``
and the builder's class ceiling), so the builder can never see a draft the
author could not open. The proposal returned to the browser is sealed: the
browser cannot alter the changes between "proposed and checked" and
"applied", and a proposal is only valid for the same person, app, draft and
parent commit for 30 minutes.

Chat and screens share one rate limit per person and the same author ceiling.
Without a configured builder model both answer 503 with
``code: "builder_unavailable"`` so the console can fall back to its forms.
``status`` tells the console that up front (signed-in people only, no CSRF
header: it changes nothing), so the start page can offer its guided form
before anyone types a description the platform cannot read.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING, Annotated, Any
from urllib.parse import quote

import httpx
import yaml
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from papaia_studio_core.observability import REQUEST_ID_HEADER, current_request_id
from papaia_studio_core.screens import SCREENS_FILE, is_valid, validate_screens
from papaia_studio_gateway.builder import (
    MANIFEST,
    Backend,
    BuilderError,
    BuilderTruncatedError,
    FileChange,
    Proposal,
    beyond_ceiling,
    decode_bundle,
)
from papaia_studio_gateway.builder_grounding import Grounding, ground
from papaia_studio_gateway.builder_screens import (
    MAX_DESCRIPTION_CHARS,
    Approvals,
    ScreensInvalidError,
    build_screens,
)
from papaia_studio_gateway.crypto import CryptoError
from papaia_studio_gateway.halt import Effect
from papaia_studio_gateway.messages import message
from papaia_studio_gateway.ratelimit import BucketSpec
from papaia_studio_gateway.web import (
    BodyTooLargeError,
    StrictJsonError,
    parse_strict_json,
    read_body,
)
from papaia_studio_gateway.write_lock import stopped_problem

if TYPE_CHECKING:
    from papaia_studio_core.principal import Principal
    from papaia_studio_gateway.app import Gateway
    from papaia_studio_gateway.controlplane import PolicyBundle
    from papaia_studio_gateway.sessions import Session

__all__ = ["register_builder_routes"]

PROPOSAL_PURPOSE = "builder-proposal"
PROPOSAL_TTL = 1_800
_NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
_MAX_BODY = 512 * 1024
_ID = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
_OPTIONS_PATH = "/api/v1/builder/manifest-options"


class _Message(BaseModel):
    model_config = ConfigDict(extra="ignore")

    role: Annotated[str, Field(max_length=16)]
    content: Annotated[str, Field(max_length=200_000)]


class _Chat(BaseModel):
    model_config = ConfigDict(extra="ignore")

    app_id: Annotated[str, Field(pattern=_ID)]
    draft_id: Annotated[str, Field(pattern=_ID)] = "main"
    messages: Annotated[list[_Message], Field(min_length=1, max_length=200)]


class _Screens(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: Annotated[str, Field(min_length=1, max_length=MAX_DESCRIPTION_CHARS)]
    current: dict[str, Any] | None = None
    app_id: Annotated[str, Field(pattern=_ID)] | None = None
    draft_id: Annotated[str, Field(pattern=_ID)] | None = None


class _Apply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposal: Annotated[str, Field(min_length=10, max_length=4_000_000)]
    message: Annotated[str, Field(min_length=1, max_length=500)] | None = None


def _problem(status: int, title: str, **extra: Any) -> JSONResponse:
    return JSONResponse(
        {"type": "about:blank", "title": title, "status": status, **extra},
        status_code=status,
        media_type="application/problem+json",
        headers=_NO_STORE,
    )


def _unavailable(locale: str) -> JSONResponse:
    return _problem(
        503,
        "Builder unavailable",
        code="builder_unavailable",
        message_key="gateway.builder_unavailable",
        detail=message("gateway.builder_unavailable", locale),
    )


def _summary(proposal: Proposal, locale: str) -> str:  # noqa: PLR0912 - one line per outcome
    """Plain-language note appended to the reply (what the platform did with it)."""
    de = locale.lower().startswith("de")
    lines: list[str] = []
    if proposal.truncated:
        lines.append(message("gateway.builder_truncated", locale))
    if proposal.malformed:
        lines.append(
            "Die Antwort des Assistenten war unvollständig und wurde nicht übernommen."
            if de
            else "The assistant's answer was incomplete and was not used."
        )
    if proposal.denied_scopes:
        scopes = ", ".join(d["scope"] for d in proposal.denied_scopes)
        lines.append(
            f"Der Vorschlag wurde verworfen: Er fordert Zugriffe an, die Sie selbst nicht haben "
            f"({scopes})."
            if de
            else f"The proposal was rejected: it asks for access you do not have yourself "
            f"({scopes})."
        )
    elif proposal.changes:
        blocking = len(proposal.blocking)
        lines.append(
            f"Vorschlag mit {len(proposal.changes)} Dateiänderung(en); Prüfung: "
            f"{blocking} blockierende(r) Befund(e). Übernehmen Sie ihn erst nach Durchsicht."
            if de
            else f"Proposal with {len(proposal.changes)} file change(s); checks: "
            f"{blocking} blocking finding(s). Apply it only after reviewing it."
        )
        if any(c.derived for c in proposal.changes):
            lines.append(
                "Die Berechtigungen im Manifest wurden aus den Bausteinen abgeleitet."
                if de
                else "The manifest permissions were derived from the blocks."
            )
    if proposal.repair_rounds:
        lines.append(
            f"Der Assistent hat Prüfbefunde in {proposal.repair_rounds} Runde(n) nachgebessert."
            if de
            else f"The assistant fixed check findings in {proposal.repair_rounds} round(s)."
        )
    unseen = [d["path"] for d in proposal.dropped if d["reason"] == "not_seen"]
    if unseen:
        lines.append(
            f"Nicht geändert, weil der Assistent die Datei nicht gesehen hat: {', '.join(unseen)}. "
            "Öffnen Sie die Datei und fragen Sie erneut."
            if de
            else f"Not changed because the assistant did not see the file: {', '.join(unseen)}. "
            "Open the file and ask again."
        )
    other = [d for d in proposal.dropped if d["reason"] != "not_seen"]
    if other:
        lines.append(
            f"{len(other)} Änderung(en) wurden verworfen (Pfad, Größe oder passende Stelle "
            "nicht gefunden)."
            if de
            else f"{len(other)} change(s) were dropped (path, size or the text to replace "
            "was not found)."
        )
    return "\n\n".join(lines)


def _last_user_text(spec: _Chat) -> str:
    return next((m.content for m in reversed(spec.messages) if m.role == "user"), "")[:2_000]


def _yaml_mapping(raw: bytes | None) -> dict[str, Any] | None:
    if raw is None:
        return None
    try:
        value = yaml.safe_load(raw.decode("utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def register_builder_routes(app: FastAPI, gateway: Gateway) -> None:  # noqa: PLR0915 - routes
    """Add the builder routes."""
    builder = gateway.builder
    bucket = gateway.builder_bucket or BucketSpec(rate=12 / 60, burst=12)

    async def api(
        session: Session, method: str, path: str, *, json_body: Any = None
    ) -> httpx.Response:
        """Control-plane API call as the author, on the builder channel."""
        identity = session.identity
        assertion = gateway.tokens.mint_principal_assertion(
            identity.principal(session.created_at),
            display_name=identity.display_name,
            qualification_claims=identity.qualification_claims(),
            channel="builder",
            class_ceiling=gateway.builder_ceiling.value,
        )
        client = gateway.api_http or gateway.control_plane_http
        return await client.request(
            method,
            path,
            json=json_body,
            headers={
                "X-Papaia-Studio-Principal": assertion,
                REQUEST_ID_HEADER: current_request_id(),
            },
        )

    async def guarded(request: Request) -> Session | JSONResponse:
        session = await gateway.load_session(request)
        if session is None:
            return _problem(401, "Unauthorized")
        refusal = gateway.write_refusal(request, session, step_up=False)
        if refusal is not None:
            return refusal
        return session

    async def limited(session: Session) -> JSONResponse | None:
        identity = session.identity
        pseudonym = gateway.access_log.pseudonym(identity.tenant, identity.sub)
        taken = await gateway.limiter.take(f"builder:{identity.tenant}:{pseudonym}", bucket)
        if taken.allowed:
            return None
        return JSONResponse(
            {"type": "about:blank", "title": "Too many requests", "status": 429},
            status_code=429,
            media_type="application/problem+json",
            headers={**_NO_STORE, "Retry-After": str(taken.retry_after)},
        )

    async def draft(
        session: Session, app_id: str, draft_id: str
    ) -> tuple[str, dict[str, bytes]] | JSONResponse:
        path = f"/api/v1/apps/{quote(app_id, safe='')}/drafts/{quote(draft_id, safe='')}/bundle"
        try:
            upstream = await api(session, "GET", path)
        except httpx.HTTPError:
            return _problem(502, "Bad gateway")
        if upstream.status_code != 200:  # noqa: PLR2004
            # 403/404 from the control plane: the author cannot open this draft.
            status = upstream.status_code if upstream.status_code in {401, 403, 404} else 502
            return _problem(status, "Draft not available")
        try:
            return decode_bundle(upstream.json())
        except (BuilderError, ValueError):
            return _problem(502, "Bad gateway")

    async def manifest_options(session: Session) -> Mapping[str, Any] | None:
        """The author's manifest options (typed columns, tool schemas); best effort."""
        try:
            upstream = await api(session, "GET", _OPTIONS_PATH)
            body = upstream.json() if upstream.status_code == 200 else None  # noqa: PLR2004
        except (httpx.HTTPError, ValueError):
            return None
        return body if isinstance(body, dict) else None

    async def grounding(
        session: Session,
        bundle: PolicyBundle,
        author: Principal,
        request_text: str,
        files: Mapping[str, bytes],
    ) -> Grounding:
        catalog = bundle.catalog()
        context = bundle.parsed_preset().author_context(gateway.clock())
        return ground(
            bundle,
            author,
            request=request_text,
            ceiling=lambda scope: beyond_ceiling(scope, author, catalog, context),
            options=await manifest_options(session),
            files=files,
        )

    async def resolve_backend(bundle: PolicyBundle) -> Backend | None:
        """The builder's backend, or ``None`` when none is set up (STU-13-A2)."""
        assert builder is not None  # noqa: S101 - checked by the caller
        try:
            backend = builder.backend(bundle)
        except BuilderError:
            return None
        # The model gateway lists the aliases behind which a model is set up.
        if await builder.model_listed(backend) is False:
            return None
        return backend

    def backend_error(locale: str) -> JSONResponse:
        return _problem(
            502,
            "Builder unavailable",
            code="builder_backend_error",
            message_key="gateway.builder_backend_error",
            detail=message("gateway.builder_backend_error", locale),
        )

    @app.post("/gw/v1/builder/chat")
    async def chat(request: Request) -> Response:  # noqa: PLR0911 - one exit per failure
        session = await guarded(request)
        if isinstance(session, JSONResponse):
            return session
        identity = session.identity
        locale = identity.locale or "en"
        if builder is None or not builder.settings.enabled:
            return _unavailable(locale)
        # Only a model is asked: the halt stops it, an update does not.
        stopped = gateway.halt.stops(Effect.MODEL)
        if stopped is not None:
            return stopped_problem(stopped, locale)
        refused = await limited(session)
        if refused is not None:
            return refused
        pseudonym = gateway.access_log.pseudonym(identity.tenant, identity.sub)
        try:
            body = await read_body(request, _MAX_BODY)
            spec = _Chat.model_validate(parse_strict_json(body))
        except (BodyTooLargeError, StrictJsonError, ValidationError, ValueError):
            return _problem(400, "Invalid request")
        loaded = await draft(session, spec.app_id, spec.draft_id)
        if isinstance(loaded, JSONResponse):
            return loaded
        parent, files = loaded
        bundle = await gateway.state.bundle(identity.tenant)
        backend = await resolve_backend(bundle)
        if backend is None:
            return _unavailable(locale)
        author = identity.principal(session.created_at)
        turns, open_path = builder.conversation([m.model_dump() for m in spec.messages])
        if not turns:
            return _problem(400, "Invalid request")
        sources = await grounding(
            session, bundle, author, f"{_last_user_text(spec)} {open_path or ''}", files
        )
        built = builder.prompt(
            files=files, schema=sources.to_prompt(), turns=turns, open_path=open_path
        )
        try:
            proposal = await builder.propose(
                built,
                backend=backend,
                files=files,
                author=author,
                catalog=bundle.catalog(),
                preset=bundle.parsed_preset(),
                now=gateway.clock(),
            )
        except BuilderError as exc:
            gateway.security.emit("builder_backend_error", tenant=identity.tenant, error=str(exc))
            return backend_error(locale)
        if proposal.denied_scopes:
            gateway.security.emit(
                "builder_scope_beyond_ceiling",
                tenant=identity.tenant,
                user=pseudonym,
                app=spec.app_id,
                scopes=[d["scope"] for d in proposal.denied_scopes],
            )
        note = _summary(proposal, locale)
        content = "\n\n".join(part for part in (proposal.reply, note) if part)
        result: dict[str, Any] = {
            "message": {"role": "assistant", "content": content},
            "model": backend.label,
            "truncated": proposal.truncated,
            "repair_rounds": proposal.repair_rounds,
        }
        if proposal.changes or proposal.denied_scopes or proposal.dropped:
            item: dict[str, Any] = {
                "app_id": spec.app_id,
                "draft_id": spec.draft_id,
                "parent": parent,
                "changes": [
                    {
                        "path": c.path,
                        "op": c.op,
                        "size": len((c.content or "").encode("utf-8")),
                        "content": c.content,
                        "edited": c.edited,
                        "derived": c.derived,
                    }
                    for c in proposal.changes
                ],
                "findings": proposal.findings,
                "denied_scopes": proposal.denied_scopes,
                "dropped": proposal.dropped,
                "applicable": proposal.applicable,
            }
            if proposal.applicable:
                item["token"] = gateway.sealed.seal_json(
                    {
                        "tenant": identity.tenant,
                        "sub": identity.sub,
                        "app_id": spec.app_id,
                        "draft_id": spec.draft_id,
                        "parent": parent,
                        "exp": int(time.time()) + PROPOSAL_TTL,
                        "changes": [[c.path, c.op, c.content] for c in proposal.changes],
                    },
                    purpose=PROPOSAL_PURPOSE,
                )
            result["proposal"] = item
        return JSONResponse(result, headers=_NO_STORE)

    @app.get("/gw/v1/builder/status")
    async def status(request: Request) -> Response:
        session = await gateway.load_session(request)
        if session is None:
            return _problem(401, "Unauthorized")
        available = builder is not None and builder.settings.enabled
        if available:
            available = (
                await resolve_backend(await gateway.state.bundle(session.identity.tenant))
                is not None
            )
        return JSONResponse({"available": available}, headers=_NO_STORE)

    @app.post("/gw/v1/builder/screens")
    async def screens(request: Request) -> Response:  # noqa: PLR0911, PLR0912 - one exit per failure
        session = await guarded(request)
        if isinstance(session, JSONResponse):
            return session
        identity = session.identity
        locale = identity.locale or "en"
        if builder is None or not builder.settings.enabled:
            return _unavailable(locale)
        # Only a model is asked: the halt stops it, an update does not.
        stopped = gateway.halt.stops(Effect.MODEL)
        if stopped is not None:
            return stopped_problem(stopped, locale)
        refused = await limited(session)
        if refused is not None:
            return refused
        try:
            body = await read_body(request, _MAX_BODY)
            spec = _Screens.model_validate(parse_strict_json(body))
        except (BodyTooLargeError, StrictJsonError, ValidationError, ValueError):
            return _problem(400, "Invalid request")
        files: dict[str, bytes] = {}
        if spec.app_id is not None:
            loaded = await draft(session, spec.app_id, spec.draft_id or "main")
            if isinstance(loaded, JSONResponse):
                return loaded
            files = loaded[1]
        current = spec.current
        if current is None and SCREENS_FILE in files:
            try:
                parsed = json.loads(files[SCREENS_FILE].decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                parsed = None
            current = parsed if isinstance(parsed, dict) else None
        if current is not None:
            issues = validate_screens(current)
            if not is_valid(issues):
                return _problem(
                    400,
                    "Invalid current screens",
                    code="screens_invalid",
                    issues=[i.to_dict() for i in issues[:20]],
                )
        bundle = await gateway.state.bundle(identity.tenant)
        backend = await resolve_backend(bundle)
        if backend is None:
            return _unavailable(locale)
        author = identity.principal(session.created_at)
        sources = await grounding(session, bundle, author, spec.description, files)
        try:
            outcome = await build_screens(
                builder,
                backend=backend,
                description=spec.description,
                current=current,
                grounding=sources,
                manifest=_yaml_mapping(files.get(MANIFEST)),
                author=author,
                catalog=bundle.catalog(),
                preset=bundle.parsed_preset(),
                approvals=Approvals.of(bundle),
                now=gateway.clock(),
                locale=locale,
            )
        except BuilderTruncatedError:
            return _problem(
                502,
                "Builder answer incomplete",
                code="builder_truncated",
                message_key="gateway.builder_truncated",
                detail=message("gateway.builder_truncated", locale),
            )
        except ScreensInvalidError:
            return _problem(
                422,
                "Builder answer invalid",
                code="builder_invalid_output",
                message_key="gateway.builder_invalid_output",
                detail=message("gateway.builder_invalid_output", locale),
            )
        except BuilderError as exc:
            gateway.security.emit("builder_backend_error", tenant=identity.tenant, error=str(exc))
            return backend_error(locale)
        return JSONResponse(
            {
                "screens": outcome.screens,
                "summary": outcome.summary,
                "governance": outcome.governance,
                "manifest": outcome.manifest_spec,
                "notes": outcome.notes,
                "warnings": outcome.warnings,
                "repair_rounds": outcome.repair_rounds,
                "model": backend.label,
            },
            headers=_NO_STORE,
        )

    @app.post("/gw/v1/builder/proposals:apply")
    async def apply(request: Request) -> Response:  # noqa: PLR0911 - one exit per failure
        session = await guarded(request)
        if isinstance(session, JSONResponse):
            return session
        # Applying commits to the app's draft: a write that halt and update stop.
        stopped = gateway.halt.stops(Effect.WRITE)
        if stopped is not None:
            return stopped_problem(stopped, session.identity.locale or "de")
        try:
            body = await read_body(request, 5_000_000)
            spec = _Apply.model_validate(parse_strict_json(body))
            sealed = gateway.sealed.open_json(spec.proposal, purpose=PROPOSAL_PURPOSE)
        except (BodyTooLargeError, StrictJsonError, ValidationError, ValueError, CryptoError):
            return _problem(400, "Invalid proposal")
        identity = session.identity
        if (
            not isinstance(sealed, dict)
            or sealed.get("tenant") != identity.tenant
            or sealed.get("sub") != identity.sub
        ):
            gateway.security.emit("builder_proposal_foreign", tenant=identity.tenant)
            return _problem(403, "Forbidden")
        if int(sealed.get("exp", 0)) < int(time.time()):
            return _problem(410, "Proposal expired")
        changes = [FileChange(str(p), str(o), c) for p, o, c in sealed["changes"]]
        payload = {
            "parent": sealed["parent"],
            "message": spec.message or "Builder proposal",
            "source": "builder",
            "changes": [c.to_commit() for c in changes],
        }
        path = (
            f"/api/v1/apps/{quote(str(sealed['app_id']), safe='')}/drafts/"
            f"{quote(str(sealed['draft_id']), safe='')}/commits"
        )
        try:
            upstream = await api(session, "POST", path, json_body=payload)
        except httpx.HTTPError:
            return _problem(502, "Bad gateway")
        digest = hashlib.sha256(spec.proposal.encode("ascii", "ignore")).hexdigest()[:16]
        gateway.security.emit(
            "builder_proposal_applied" if upstream.status_code < 300 else "builder_apply_failed",  # noqa: PLR2004
            tenant=identity.tenant,
            app=str(sealed["app_id"]),
            proposal=digest,
            status=upstream.status_code,
        )
        content_type = upstream.headers.get("content-type", "application/json")
        return Response(
            upstream.content,
            status_code=upstream.status_code,
            media_type=content_type.split(";")[0],
            headers=_NO_STORE,
        )
