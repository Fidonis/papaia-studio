"""Routes of release 0.2: back-channel logout, kiosk enrolment, photos, knowledge hints.

=============================================  ==============================================
``POST /gw/v1/auth/backchannel-logout``        IdP logout token (no session, no CSRF), M6
``POST /gw/v1/kiosk/enrol``                    redeem an enrolment code (no session), S9
``POST /gw/v1/attachments``                    upload a JPEG photo (session, CSRF, frame), S6
``GET /gw/v1/attachments/{id}``                read a photo (session, frame), S6
``POST /gw/v1/files``                          upload a picked file (session, CSRF, frame), ADR-0117
``GET /gw/v1/files/{id}``                      read a picked file (session, frame), ADR-0117
``POST /gw/v1/speech``                         text of a recording (session, CSRF, frame), ADR-0090
``POST /gw/v1/builder/knowledge-hints``        where data for a purpose lives (session), KM-5
``GET /gw/v1/me/tasks``                        "Meine Aufgaben" of every module, PLT-81
``GET /gw/v1/tasks/{task_id}``                 which app serves a Flow task (session), S-18
=============================================  ==============================================

Photo, file and speech routes name the app and the frame in headers rather than in the URL
so frame tokens never appear in proxy access logs: ``X-Papaia-Studio-App``
(slug), ``X-Papaia-Studio-Version`` (release id) and ``X-Papaia-Studio-Frame``. A file's
name travels percent-encoded in ``X-Papaia-Studio-File-Name``; the type the browser
names is ignored, the gateway decides it from the content.
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Annotated
from urllib.parse import parse_qs, quote, unquote

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from papaia_kit.exchange import ExchangeError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from papaia_studio_core.metrics import Counter
from papaia_studio_core.observability import current_request_id
from papaia_studio_gateway.attachments import MAX_ATTACHMENT_BYTES, AttachmentRecord
from papaia_studio_gateway.controlplane import ControlPlaneError
from papaia_studio_gateway.correlation import current_correlation_id
from papaia_studio_gateway.errors import ErrorCode, RpcError, reason_error
from papaia_studio_gateway.flow_steps import TASK_ID_PATTERN
from papaia_studio_gateway.kiosk import (
    DEVICE_COOKIE,
    DEVICE_COOKIE_MAX_AGE,
    ENROL_CODE_PATTERN,
    device_cookie_value,
)
from papaia_studio_gateway.ratelimit import BucketSpec
from papaia_studio_gateway.revocation import LogoutRejectedError
from papaia_studio_gateway.rpc import browser_language
from papaia_studio_gateway.speech import AUDIO_TYPES, SPEECH_LANGUAGES
from papaia_studio_gateway.web import (
    BodyTooLargeError,
    StrictJsonError,
    is_cross_site,
    parse_strict_json,
    read_body,
    set_cookie,
)

if TYPE_CHECKING:
    from papaia_studio_gateway.app import Gateway

__all__ = ["file_headers", "register_device_routes", "rest_error"]

_LOG = logging.getLogger("papaia_studio.gateway.devices")
_NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
_ENROL_BUCKET = BucketSpec(rate=5 / 60, burst=5)
_DEVICE_BUCKET = BucketSpec(rate=30 / 60, burst=10)
#: "Meine Aufgaben" per person: the console asks every 30 s and on each visit.
_TASKS_BUCKET = BucketSpec(rate=30 / 60, burst=20)
_SLUG = re.compile(r"^[a-z0-9-]{3,40}$")
_VERSION = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_FRAME = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
_TASK_ID = re.compile(TASK_ID_PATTERN)
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class _Enrol(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    code: Annotated[str, Field(min_length=8, max_length=9)]


class _Purpose(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    purpose: Annotated[str, Field(min_length=3, max_length=500)]


_REST_STATUS = {
    ErrorCode.INVALID_PARAMS: 400,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.CONFLICT: 409,
}


def rest_error(error: RpcError) -> JSONResponse:
    """The protocol envelope with a REST status.

    These routes are plain HTTP for the console and the shell, not SDK calls,
    so a refusal is never a ``200``: parameter errors are 400, unknown ids 404
    and every policy denial 403 (the envelope still says which and why).
    """
    headers = dict(_NO_STORE)
    if error.retry_after is not None:
        headers["Retry-After"] = str(error.retry_after)
    status = error.http_status
    if status == 200:  # noqa: PLR2004
        status = _REST_STATUS.get(error.code, 403)
    return JSONResponse(error.envelope(), status_code=status, headers=headers)


#: Longest percent-encoded file name header (255 characters, each up to 12 encoded bytes).
_MAX_NAME_HEADER = 3_072


def file_headers(record: AttachmentRecord) -> dict[str, str]:
    """Headers of a served file (ADR-0117).

    The type is the one found in the content and the browser may not guess
    another (``nosniff``). A picture encoded again by the gateway may be shown
    in a page; everything else is a download. The sandbox CSP keeps even a
    file opened directly from running anything on this origin.
    """
    name = record.name or "file"
    ascii_name = name.encode("ascii", "replace").decode("ascii").replace('"', "_")
    disposition = "inline" if record.mime.startswith("image/") else "attachment"
    return {
        **_NO_STORE,
        "Content-Disposition": f'{disposition}; filename="{ascii_name}"; '
        f"filename*=UTF-8''{quote(name)}",
        "Content-Security-Policy": "sandbox; default-src 'none'",
        "Cross-Origin-Resource-Policy": "same-origin",
    }


def _bad_request() -> Response:
    return PlainTextResponse("", status_code=400, headers=_NO_STORE)


def register_device_routes(  # noqa: PLR0915 - route table
    app: FastAPI, gateway: Gateway, speech_requests: Counter
) -> None:
    """Register the release 0.2 device, logout and hint routes."""
    config = gateway.config

    # ------------------------------------------------- back-channel logout
    @app.post("/gw/v1/auth/backchannel-logout")
    async def backchannel_logout(request: Request) -> Response:
        """OIDC Back-Channel Logout 1.0; any failure is a bare 400 (section 2.8)."""
        if gateway.revocation is None:
            return _bad_request()
        if not request.headers.get("content-type", "").startswith(
            "application/x-www-form-urlencoded"
        ):
            return _bad_request()
        try:
            body = await read_body(request, 16 * 1024)
        except BodyTooLargeError:
            return _bad_request()
        form = parse_qs(body.decode("ascii", "replace"), max_num_fields=4)
        tokens = form.get("logout_token", [])
        if len(tokens) != 1 or not tokens[0]:
            return _bad_request()
        try:
            await gateway.revocation.backchannel_logout(tokens[0])
        except LogoutRejectedError:
            return _bad_request()
        return Response(status_code=200, headers={"Cache-Control": "no-store"})

    # ----------------------------------------------------------- kiosk enrol
    @app.post("/gw/v1/kiosk/enrol")
    async def kiosk_enrol(request: Request) -> Response:  # noqa: PLR0911 - one exit per failure
        """Redeem a one-time enrolment code and set the device cookie (S9)."""
        address = request.client.host if request.client else "unknown"
        taken = await gateway.limiter.take(f"kiosk-enrol:{address}", _ENROL_BUCKET)
        if not taken.allowed:
            return rest_error(
                RpcError.gateway(ErrorCode.RATE_LIMITED, retry_after=taken.retry_after)
            )
        if is_cross_site(request, config.public_url):
            return rest_error(RpcError.gateway(ErrorCode.CSRF_FAILED))
        try:
            spec = _Enrol.model_validate(parse_strict_json(await read_body(request, 1024)))
        except (BodyTooLargeError, StrictJsonError, ValueError, ValidationError):
            return rest_error(RpcError.gateway(ErrorCode.INVALID_PARAMS, "enrolment code"))
        code = spec.code.upper()
        if not ENROL_CODE_PATTERN.fullmatch(code):
            return rest_error(RpcError.gateway(ErrorCode.INVALID_PARAMS, "enrolment code"))
        # The control plane issues and hashes ``XXXX-XXXX``; people may type it without the dash.
        plain = code.replace("-", "")
        code = f"{plain[:4]}-{plain[4:]}"
        try:
            device = await gateway.control_plane.verify_kiosk(
                gateway.claims.default_tenant, enrolment_code=code
            )
        except ControlPlaneError:
            return rest_error(RpcError.gateway(ErrorCode.UNAVAILABLE, retry_after=10))
        if device is None or device.secret is None:
            gateway.security.emit("kiosk_enrolment_refused", tenant=gateway.claims.default_tenant)
            return rest_error(RpcError.gateway(ErrorCode.NOT_FOUND, "enrolment code"))
        gateway.security.emit(
            "kiosk_enrolled", tenant=gateway.claims.default_tenant, device=device.device_id
        )
        response = JSONResponse(
            {"device_name": device.name, "location": device.location},
            status_code=201,
            headers=_NO_STORE,
        )
        set_cookie(
            response,
            DEVICE_COOKIE,
            device_cookie_value(device.device_id, device.secret),
            max_age=DEVICE_COOKIE_MAX_AGE,
            same_site="strict",
        )
        return response

    # ------------------------------------------------- kiosk device (signed out)
    @app.get("/gw/v1/kiosk/device")
    async def kiosk_device_info(request: Request) -> Response:
        """Name and location of this browser's enrolled device, without a session (UI-12).

        The signed-out start page shows them so people know which terminal they
        stand at. Only the holder of the device cookie learns them; anything
        else gets a bare 404.
        """
        address = request.client.host if request.client else "unknown"
        taken = await gateway.limiter.take(f"kiosk-device:{address}", _DEVICE_BUCKET)
        if not taken.allowed:
            return rest_error(
                RpcError.gateway(ErrorCode.RATE_LIMITED, retry_after=taken.retry_after)
            )
        try:
            device = await gateway.kiosk_device(request)
        except ControlPlaneError:
            return rest_error(RpcError.gateway(ErrorCode.UNAVAILABLE, retry_after=10))
        if device is None:
            return rest_error(RpcError.gateway(ErrorCode.NOT_FOUND, "kiosk device"))
        return JSONResponse(
            {"device_name": device.name, "location": device.location}, headers=_NO_STORE
        )

    # ----------------------------------------------------------- attachments
    def _app_headers(request: Request) -> tuple[str, str, str | None] | None:
        slug = request.headers.get("x-papaia-studio-app", "")
        version = request.headers.get("x-papaia-studio-version", "")
        frame = request.headers.get("x-papaia-studio-frame")
        if not _SLUG.fullmatch(slug) or not _VERSION.fullmatch(version):
            return None
        if frame is not None and not _FRAME.fullmatch(frame):
            return None
        return slug, version, frame

    @app.post("/gw/v1/attachments")
    async def upload_attachment(request: Request) -> Response:  # noqa: PLR0911 - one exit per failure
        """Store a photo the shell captured (S6); metadata is stripped again here."""
        session = await gateway.load_session(request)
        if session is None:
            return rest_error(RpcError.gateway(ErrorCode.SESSION_EXPIRED))
        if is_cross_site(request, config.public_url) or not gateway.csrf_ok(request, session):
            gateway.security.emit(
                "csrf_failure", tenant=session.identity.tenant, path="attachments"
            )
            return rest_error(RpcError.gateway(ErrorCode.CSRF_FAILED))
        if request.headers.get("content-type", "").split(";")[0].strip() != "image/jpeg":
            return rest_error(RpcError.gateway(ErrorCode.INVALID_PARAMS, "content type"))
        target = _app_headers(request)
        if target is None:
            return rest_error(RpcError.gateway(ErrorCode.INVALID_PARAMS, "app headers"))
        try:
            data = await read_body(request, MAX_ATTACHMENT_BYTES)
        except BodyTooLargeError:
            return rest_error(RpcError.gateway(ErrorCode.PAYLOAD_TOO_LARGE))
        slug, version, frame = target
        try:
            record = await gateway.rpc.upload_attachment(
                session, slug=slug, version=version, frame=frame, data=data
            )
        except RpcError as exc:
            return rest_error(exc)
        return JSONResponse(
            {
                "id": record.id,
                "width": record.width,
                "height": record.height,
                "bytes": record.size_bytes,
            },
            status_code=201,
            headers=_NO_STORE,
        )

    @app.get("/gw/v1/attachments/{attachment_id}")
    async def read_attachment(attachment_id: str, request: Request) -> Response:
        """Stream one of the app's photos; the frame takes its label."""
        session = await gateway.load_session(request)
        if session is None:
            return rest_error(RpcError.gateway(ErrorCode.SESSION_EXPIRED))
        target = _app_headers(request)
        if target is None or not _UUID.fullmatch(attachment_id):
            return rest_error(RpcError.gateway(ErrorCode.INVALID_PARAMS, "attachment"))
        slug, version, frame = target
        try:
            record = await gateway.rpc.read_attachment(
                session, slug=slug, version=version, frame=frame, attachment_id=attachment_id
            )
        except RpcError as exc:
            return rest_error(exc)
        return Response(
            record.data,
            media_type=record.mime,
            headers={
                **_NO_STORE,
                "Content-Disposition": "inline",
                "Cross-Origin-Resource-Policy": "same-origin",
            },
        )

    # ----------------------------------------------------------------- files
    @app.post("/gw/v1/files")
    async def upload_file(request: Request) -> Response:  # noqa: PLR0911 - one exit per failure
        """Store a file the shell's file dialog picked (ADR-0117) after the content checks."""
        session = await gateway.load_session(request)
        if session is None:
            return rest_error(RpcError.gateway(ErrorCode.SESSION_EXPIRED))
        if is_cross_site(request, config.public_url) or not gateway.csrf_ok(request, session):
            gateway.security.emit("csrf_failure", tenant=session.identity.tenant, path="files")
            return rest_error(RpcError.gateway(ErrorCode.CSRF_FAILED))
        target = _app_headers(request)
        if target is None:
            return rest_error(RpcError.gateway(ErrorCode.INVALID_PARAMS, "app headers"))
        raw_name = request.headers.get("x-papaia-studio-file-name", "")
        try:
            name = unquote(raw_name, errors="strict") if len(raw_name) <= _MAX_NAME_HEADER else ""
        except UnicodeDecodeError:
            name = ""
        if not name:
            return rest_error(RpcError.gateway(ErrorCode.INVALID_PARAMS, "file name"))
        limit = gateway.rpc.settings.files.max_bytes
        try:
            data = await read_body(request, limit)
        except BodyTooLargeError:
            return rest_error(reason_error("file_too_large", ErrorCode.PAYLOAD_TOO_LARGE))
        slug, version, frame = target
        try:
            record = await gateway.rpc.upload_file(
                session, slug=slug, version=version, frame=frame, data=data, name=name
            )
        except RpcError as exc:
            return rest_error(exc)
        return JSONResponse(
            {
                "id": record.id,
                "name": record.name,
                "bytes": record.size_bytes,
                "mime": record.mime.split(";")[0],
                "status": record.status,
            },
            status_code=201,
            headers=_NO_STORE,
        )

    @app.get("/gw/v1/files/{attachment_id}")
    async def read_file(attachment_id: str, request: Request) -> Response:
        """Serve one of the app's files: a download, never a page of this origin."""
        session = await gateway.load_session(request)
        if session is None:
            return rest_error(RpcError.gateway(ErrorCode.SESSION_EXPIRED))
        target = _app_headers(request)
        if target is None or not _UUID.fullmatch(attachment_id):
            return rest_error(RpcError.gateway(ErrorCode.INVALID_PARAMS, "attachment"))
        slug, version, frame = target
        try:
            record = await gateway.rpc.read_file(
                session, slug=slug, version=version, frame=frame, attachment_id=attachment_id
            )
        except RpcError as exc:
            return rest_error(exc)
        return Response(record.data, media_type=record.mime, headers=file_headers(record))

    # ---------------------------------------------------------------- speech
    @app.post("/gw/v1/speech")
    async def speech(request: Request) -> Response:
        """Turn a recording of the shell's dialog into text (ADR-0090)."""
        try:
            response = await _speech(request)
        except RpcError as exc:
            failed = exc.code in {ErrorCode.UNAVAILABLE, ErrorCode.INTERNAL}
            speech_requests.inc(outcome="failed" if failed else "refused")
            return rest_error(exc)
        except Exception as exc:  # noqa: BLE001 - no traceback of a request with a recording
            _LOG.error("speech failed", extra={"error_type": type(exc).__name__})  # noqa: TRY400
            speech_requests.inc(outcome="failed")
            return rest_error(RpcError.gateway(ErrorCode.INTERNAL))
        speech_requests.inc(outcome="recognised")
        return response

    async def _speech(request: Request) -> Response:
        session = await gateway.load_session(request)
        if session is None:
            raise RpcError.gateway(ErrorCode.SESSION_EXPIRED)
        if is_cross_site(request, config.public_url) or not gateway.csrf_ok(request, session):
            gateway.security.emit("csrf_failure", tenant=session.identity.tenant, path="speech")
            raise RpcError.gateway(ErrorCode.CSRF_FAILED)
        content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if content_type not in AUDIO_TYPES:
            raise reason_error("speech_invalid", ErrorCode.INVALID_PARAMS, "content type")
        target = _app_headers(request)
        named = request.headers.get("x-papaia-studio-language")
        language = next((known for known in SPEECH_LANGUAGES if known == named), None)
        if target is None or (named is not None and language is None):
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "app headers")

        async def read() -> bytes:
            try:
                return await read_body(request, gateway.rpc.settings.speech.max_bytes)
            except BodyTooLargeError:
                raise reason_error("speech_too_long", ErrorCode.PAYLOAD_TOO_LARGE) from None

        slug, version, frame = target
        heard = await gateway.rpc.transcribe(
            session,
            slug=slug,
            version=version,
            frame=frame,
            read=read,
            content_type=content_type,
            language=language,
            browser=browser_language(request.headers.get("accept-language")),
        )
        return JSONResponse({"text": heard.text, "language": heard.language}, headers=_NO_STORE)

    # ------------------------------------------------------- "Meine Aufgaben"
    @app.get("/gw/v1/me/tasks")
    async def my_tasks(request: Request) -> Response:  # noqa: PLR0911 - one exit per refusal
        """The person's tasks of Studio, Flow and Data: one list, one count (PLT-81).

        Merged by the kit collector only; a source that does not answer is
        named in a hint line instead of failing the page.
        """
        session = await gateway.load_session(request)
        if session is None:
            return rest_error(RpcError.gateway(ErrorCode.SESSION_EXPIRED))
        if is_cross_site(request, config.public_url):
            return rest_error(RpcError.gateway(ErrorCode.CSRF_FAILED))
        if request.url.query:
            # The person comes from the session only; nothing selects another one.
            return rest_error(RpcError.gateway(ErrorCode.INVALID_PARAMS, "no parameters"))
        if session.is_kiosk:
            # A shared terminal has no personal task list.
            gateway.security.emit("kiosk_route_refused", tenant=session.identity.tenant)
            return rest_error(RpcError.gateway(ErrorCode.FORBIDDEN_OR_NOT_FOUND))
        tasks = gateway.my_tasks
        if tasks is None:
            return rest_error(RpcError.gateway(ErrorCode.NOT_FOUND, "my tasks"))
        identity = session.identity
        principal = identity.principal(session.created_at)
        pseudonym = gateway.access_log.pseudonym(identity.tenant, identity.sub)
        taken = await gateway.limiter.take(f"my-tasks:{identity.tenant}:{pseudonym}", _TASKS_BUCKET)
        if not taken.allowed:
            return rest_error(
                RpcError.gateway(ErrorCode.RATE_LIMITED, retry_after=taken.retry_after)
            )
        assertion = gateway.tokens.mint_principal_assertion(
            principal,
            display_name=identity.display_name,
            qualification_claims=identity.qualification_claims(),
            auth_time=int((session.auth_time or session.created_at).timestamp()),
        )
        client = gateway.api_http or gateway.control_plane_http
        correlation_id = current_correlation_id()
        try:
            answer = await tasks.collect(
                lambda: tasks.read_own(client, assertion, current_request_id()),
                subject_token=lambda: gateway.rpc.person_token(session),
                sub=principal.sub,
                exchange=lambda audience: gateway.rpc.exchange_for_session(
                    session, f"tasks:{audience}", tasks.exchange_config(audience)
                ),
                correlation_id=correlation_id,
            )
        except RpcError as exc:
            return rest_error(exc)
        except ExchangeError:
            # The issuer no longer accepts the person's sign-in: sign in again.
            return rest_error(RpcError.gateway(ErrorCode.SESSION_EXPIRED))
        return JSONResponse(answer, headers=_NO_STORE)

    @app.get("/gw/v1/tasks/{task_id}")
    async def flow_task(task_id: str, request: Request) -> Response:
        """Which Studio app serves a Flow task the person is assigned to (S-18).

        Flow checks the assignment with the person's token; a task of others
        is refused without any of its data. The answer names the app
        (``app_ref``, its id or slug; ``app_slug`` is null for an id) and the
        lowest release, never the step's input (the app reads that itself
        through ``task.context`` once its frame is bound to the task).
        """
        session = await gateway.load_session(request)
        if session is None:
            return rest_error(RpcError.gateway(ErrorCode.SESSION_EXPIRED))
        if is_cross_site(request, config.public_url):
            return rest_error(RpcError.gateway(ErrorCode.CSRF_FAILED))
        if not _TASK_ID.fullmatch(task_id):
            return rest_error(RpcError.gateway(ErrorCode.INVALID_PARAMS, "task"))
        try:
            task = await gateway.rpc.open_task(session, task_id)
        except RpcError as exc:
            return rest_error(exc)
        if task.app is None:
            return rest_error(RpcError.gateway(ErrorCode.NOT_FOUND, "not a Studio step"))
        answer = {
            "task_id": task.task_id,
            "kind": task.kind,
            "state": task.state,
            "app_ref": task.app.ref,
            "app_slug": task.app.slug,
            "min_release": task.app.min_release,
        }
        return JSONResponse(answer, headers=_NO_STORE)

    # ------------------------------------------------------- knowledge hints
    @app.post("/gw/v1/builder/knowledge-hints")
    async def knowledge_hints(request: Request) -> Response:
        """Where data for a stated purpose lives (KM-5); never fails loudly."""
        session = await gateway.load_session(request)
        if session is None:
            return rest_error(RpcError.gateway(ErrorCode.SESSION_EXPIRED))
        if is_cross_site(request, config.public_url) or not gateway.csrf_ok(request, session):
            gateway.security.emit("csrf_failure", tenant=session.identity.tenant, path="hints")
            return rest_error(RpcError.gateway(ErrorCode.CSRF_FAILED))
        try:
            spec = _Purpose.model_validate(parse_strict_json(await read_body(request, 4096)))
        except (BodyTooLargeError, StrictJsonError, ValueError, ValidationError):
            return rest_error(RpcError.gateway(ErrorCode.INVALID_PARAMS, "purpose"))
        unavailable = {"available": False, "hints": []}
        if gateway.knowledge is None or not gateway.knowledge.configured:
            return JSONResponse(unavailable, headers=_NO_STORE)
        try:
            bundle = await gateway.state.bundle(session.identity.tenant)
        except RpcError:
            return JSONResponse(unavailable, headers=_NO_STORE)
        answer = await gateway.knowledge.hints(
            spec.purpose,
            bundle=bundle,
            groups=session.identity.groups,
            token=lambda connector: gateway.rpc.exchange_for_session(
                session, f"connector:{connector.id}", connector.token_exchange
            ),
        )
        return JSONResponse(answer, headers=_NO_STORE)
