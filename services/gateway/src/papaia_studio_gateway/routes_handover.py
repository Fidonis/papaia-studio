"""Handover from papaia Data: ``POST /api/v1/handover`` and the landing check (S-15).

Data hands one analysis version to Studio as a versioned reference without
data (``papaia.data-handover/1``, D-04). Two routes:

``POST /api/v1/handover`` (resource server of the audience ``papaia-studio``)
    Only a person's token is accepted: signature against the issuer's JWKS,
    ``iss``, exactly one audience equal to ``papaia-studio``, ``azp`` among
    the configured parties (Data's interface client ``papaia-data-ui``,
    RE-59), ``sub`` present, no ``client_id`` (a service identity is refused)
    and a lifetime of at most 300 seconds. The body is read strictly (64 KiB,
    no duplicate keys) and validated against the pinned schema copy; a
    foreign contract version or a data field answers ``422 invalid_input``
    with ``STUDIO-HANDOVER-001`` and nothing is stored. A valid object is
    stored by the control plane once per person and idempotency key; the
    answer is ``201 {draft_id, draft_url}`` and the same answer with ``200``
    for a repeat (STU-15-A2/A3/A5).

``POST /gw/v1/handovers/{id}:open`` (console session, CSRF)
    The landing page of ``draft_url``. Only the person the handover was made
    for gets an answer (404 for everyone else). The gateway asks Data, with
    the person's session token exchanged for ``papaia-data``, for exactly the
    handed-over analysis version (``GET /api/v1/analyses/{id}/versions/{v}``).
    Refused: ``403 STUDIO-DATA-003`` with the way back, no draft
    (STU-15-A4). Data not reachable: ``503 STUDIO-DATA-001``, nothing
    changes. Confirmed: the screens of the draft (one block per chart, bound
    by id and version) for the console to create it (STU-16-A1).

``POST /api/v1/build-requests`` (same audience and token rules)
    "Baurecht anfragen" from Data's interface for the person (RE-77): the
    control plane files one request per person and day, which every
    administrator sees as a task. The body is empty; the answer is ``202``.
    ``POST /gw/v1/build-requests`` is the same for the console's session
    (CSRF and origin checked); both share one limit of 30 per minute per person.

A person without build right is refused with ``403 STUDIO-BUILD-001`` before
anything is stored (S-15 Nr. 2): at the handover and at the landing page,
which then names the way back to Data from ``from=`` (S-27, UXA-S04).

No token, no handover content and no way-back address reach a log line or a
security event; refusals carry stable codes only.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final
from urllib.parse import quote

import httpx
import jwt
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from papaia_studio_core.handover import (
    ERROR_CODE,
    HandoverInvalidError,
    HandoverSchemaError,
    draft_screens,
    from_reference,
    validate_handover,
)
from papaia_studio_core.observability import REQUEST_ID_HEADER, current_request_id
from papaia_studio_gateway.assistant_auth import AssistantAuthError, JwksSource
from papaia_studio_gateway.claims import ClaimMapping, ClaimMappingError, Identity, map_claims
from papaia_studio_gateway.errors import ErrorCode, RpcError
from papaia_studio_gateway.ratelimit import BucketSpec
from papaia_studio_gateway.sessions import Session
from papaia_studio_gateway.token_exchange import TokenExchangeError
from papaia_studio_gateway.web import (
    BodyTooLargeError,
    StrictJsonError,
    parse_strict_json,
    read_body,
)

if TYPE_CHECKING:
    from papaia_studio_gateway.app import Gateway

__all__ = [
    "DataHandover",
    "HandoverAuth",
    "HandoverAuthError",
    "HandoverCaller",
    "register_handover_routes",
]

_LOG = logging.getLogger("papaia_studio.gateway.handover")

HANDOVER_PATH: Final = "/api/v1/handover"
BUILD_REQUESTS_PATH: Final = "/api/v1/build-requests"
#: A person without build right (S-27); the control plane's code, passed on as is.
BUILD_RIGHT_CODE: Final = "STUDIO-BUILD-001"
#: ``from=`` of a landing page: ``data:analysis:<id>~<version>`` (S-15 Nr. 2).
_FROM: Final = re.compile(r"^data:analysis:([A-Za-z0-9._-]{1,200})~([1-9][0-9]{0,8})$")
#: Largest body of a build request (it has no fields).
_MAX_REQUEST_BODY: Final = 1024
#: Longest lifetime of an exchanged token (same rule as every exchanged person token).
MAX_TOKEN_LIFETIME: Final = 300
MAX_BODY: Final = 64 * 1024
_LEEWAY: Final = 10
_TIMEOUT: Final = 10.0
_TOKEN_ALGORITHMS: Final = frozenset(
    {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512"}
)
_NO_STORE: Final = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
_STATES: Final = frozenset({"received", "checked", "refused", "drafted"})
#: Handovers one person may send per minute (a person clicks; a loop is a fault).
_RATE_PER_MINUTE: Final = 30
UNAVAILABLE: Final = "STUDIO-DATA-001"
REFUSED: Final = "STUDIO-DATA-003"


class HandoverAuthError(Exception):
    """A refused token; ``code`` is stable and safe to log, ``status`` the HTTP status."""

    def __init__(self, code: str, status: int = 401) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


@dataclass(frozen=True, slots=True)
class HandoverCaller:
    """The verified person behind one handover."""

    identity: Identity
    expires_at: datetime


def _audiences(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(a, str) for a in value):
        return list(value)
    return []


class HandoverAuth:
    """Verifies the person token Data's interface exchanged for Studio's audience."""

    def __init__(  # noqa: PLR0913 - the configured contract of the resource server
        self,
        *,
        issuer: str,
        audience: str,
        parties: frozenset[str],
        token_keys: JwksSource,
        claims: ClaimMapping,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._issuer = issuer.rstrip("/")
        self._audience = audience
        self._parties = parties
        self._keys = token_keys
        self._claims = claims
        self._clock = clock

    async def authenticate(self, authorization: str | None) -> HandoverCaller:
        """Verify the bearer; raises :class:`HandoverAuthError`."""
        if not authorization or not authorization.startswith("Bearer "):
            raise HandoverAuthError("token_missing")
        bearer = authorization.removeprefix("Bearer ").strip()
        if not bearer:
            raise HandoverAuthError("token_missing")
        claims = await self._verify(bearer, self._clock())
        try:
            identity = map_claims(self._claims, claims)
        except ClaimMappingError as exc:
            raise HandoverAuthError("token_claims", 403) from exc
        return HandoverCaller(
            identity=identity, expires_at=datetime.fromtimestamp(float(claims["exp"]), UTC)
        )

    async def _key(self, kid: Any) -> dict[str, Any]:
        try:
            return await self._keys.key(kid if isinstance(kid, str) else None)
        except AssistantAuthError as exc:
            raise HandoverAuthError(
                "keys_unavailable" if exc.status == 503 else "token_invalid",  # noqa: PLR2004
                exc.status,
            ) from exc

    async def _verify(self, bearer: str, now: float) -> dict[str, Any]:  # noqa: PLR0912 - one refusal per rule
        try:
            header = jwt.get_unverified_header(bearer)
        except jwt.InvalidTokenError as exc:
            raise HandoverAuthError("token_invalid") from exc
        alg = header.get("alg")
        if alg not in _TOKEN_ALGORITHMS:
            raise HandoverAuthError("token_invalid")
        jwk = await self._key(header.get("kid"))
        try:
            key = jwt.PyJWK.from_dict(jwk, algorithm=str(alg))
            claims: dict[str, Any] = jwt.decode(
                bearer,
                key.key,
                algorithms=[str(alg)],
                options={"verify_aud": False, "require": ["iss", "sub", "exp", "iat"]},
                leeway=_LEEWAY,
            )
        except jwt.ExpiredSignatureError as exc:
            raise HandoverAuthError("token_expired") from exc
        except (jwt.InvalidTokenError, jwt.PyJWKError) as exc:
            raise HandoverAuthError("token_invalid") from exc
        if str(claims.get("iss", "")).rstrip("/") != self._issuer:
            raise HandoverAuthError("token_issuer")
        if _audiences(claims.get("aud")) != [self._audience]:
            raise HandoverAuthError("token_audience")
        if claims.get("client_id") is not None:
            # A service account's token, also when it names a person (E-S01).
            raise HandoverAuthError("service_token", 403)
        if claims.get("azp") not in self._parties:
            raise HandoverAuthError("token_party", 403)
        exp, iat = claims.get("exp"), claims.get("iat")
        if (
            not isinstance(exp, int | float)
            or not isinstance(iat, int | float)
            or exp - iat > MAX_TOKEN_LIFETIME
            or exp - now > MAX_TOKEN_LIFETIME + _LEEWAY
        ):
            raise HandoverAuthError("token_lifetime")
        sub = claims.get("sub")
        if not isinstance(sub, str) or not sub:
            raise HandoverAuthError("token_invalid")
        return claims


@dataclass(slots=True)
class DataHandover:
    """Configured handover: who may send, where Data's API is, how to reach it as the person."""

    auth: HandoverAuth
    #: Base URL of Data's API (internal address).
    data_url: str
    #: Token exchange of the person's session token for ``papaia-data``.
    exchange: Any
    #: Client for the calls to Data; ``None`` uses a short-lived one.
    http: httpx.AsyncClient | None = None
    #: Data's console (``https:``) for the way back of a refusal without a handover.
    console_url: str | None = None


def _problem(status: int, title: str, **extra: Any) -> JSONResponse:
    headers = dict(_NO_STORE)
    if status == 401:  # noqa: PLR2004
        headers["WWW-Authenticate"] = 'Bearer error="invalid_token"'
    return JSONResponse(
        {"type": "about:blank", "title": title, "status": status, **extra},
        status_code=status,
        media_type="application/problem+json",
        headers=headers,
    )


def _invalid(reason: str) -> JSONResponse:
    return _problem(
        422,
        "The handover from Data could not be read; nothing was stored.",
        error="invalid_input",
        code=ERROR_CODE,
        reason=reason,
    )


def _build_refused(return_url: str | None = None) -> JSONResponse:
    extra = {} if return_url is None else {"return_url": return_url}
    return _problem(
        403,
        "You may not build apps in Studio yet; nothing was stored.",
        error="forbidden_or_not_found",
        code=BUILD_RIGHT_CODE,
        **extra,
    )


def _no_build_right(status: int, doc: dict[str, Any] | None) -> bool:
    return status == 403 and doc is not None and doc.get("code") == BUILD_RIGHT_CODE  # noqa: PLR2004


def way_back(console_url: str | None, reference: str | None) -> str | None:
    """Address of the analysis version in Data's console for ``from=``, if it is one."""
    if console_url is None or reference is None:
        return None
    match = _FROM.fullmatch(reference)
    if match is None:
        return None
    return f"{console_url}/analyses/{quote(match[1], safe='')}/versions/{int(match[2])}"


def _transient(gateway: Gateway, caller: HandoverCaller) -> Session:
    """A one-call identity for the principal assertion (never stored)."""
    now = gateway.clock()
    digest = hashlib.sha256(f"handover:{caller.identity.sub}:{now.isoformat()}".encode()).digest()
    return Session(
        id_hash=digest,
        identity=caller.identity,
        sealed_tokens=b"",
        csrf_hash=b"",
        created_at=now,
        last_seen=now,
        expires_at=min(caller.expires_at, now + timedelta(minutes=5)),
    )


def _assertion(gateway: Gateway, session: Session) -> str:
    identity = session.identity
    return gateway.tokens.mint_principal_assertion(
        identity.principal(session.created_at),
        display_name=identity.display_name,
        qualification_claims=identity.qualification_claims(),
        channel="shell",
    )


async def _control_plane(
    gateway: Gateway,
    method: str,
    path: str,
    *,
    tenant: str,
    assertion: str,
    body: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any] | None]:
    """One call to the control plane's internal handover routes; ``(status, document)``."""
    try:
        response = await gateway.control_plane.handover_call(
            method, path, tenant=tenant, assertion=assertion, body=body
        )
    except httpx.HTTPError:
        return 503, None
    try:
        document = response.json()
    except ValueError:
        return 503, None
    if not isinstance(document, dict):
        return 503, None
    return response.status_code, document


def _well_formed(doc: dict[str, Any] | None) -> bool:
    return (
        doc is not None
        and doc.get("state") in _STATES
        and isinstance(doc.get("id"), str)
        and isinstance(doc.get("draft_id"), str)
        and isinstance(doc.get("object"), dict)
    )


def _banner(obj: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": obj["title"],
        "dataset": obj["dataset"],
        "analysis": obj["analysis"],
        "metrics": len(obj["metrics"]),
        "return_url": obj["return_url"],
        "from": from_reference(obj["analysis"]),
    }


def register_handover_routes(app: FastAPI, gateway: Gateway) -> None:  # noqa: PLR0915 - two routes with their refusals
    """Register the handover routes; call before the ``/api/v1`` proxy route."""
    config = gateway.config

    @app.post(HANDOVER_PATH, include_in_schema=False)
    async def receive(request: Request) -> Response:  # noqa: PLR0911 - one exit per refusal
        current = gateway.data_handover
        if current is None:
            return _problem(404, "Not found")
        try:
            caller = await current.auth.authenticate(request.headers.get("authorization"))
        except HandoverAuthError as exc:
            gateway.security.emit("data_handover_refused", code=exc.code)
            title = {401: "Unauthorized", 403: "Forbidden"}.get(exc.status, "Unavailable")
            return _problem(exc.status, title, code=exc.code)
        identity = caller.identity
        pseudonym = gateway.access_log.pseudonym(identity.tenant, identity.sub)
        taken = await gateway.limiter.take(
            f"handover:{identity.tenant}:{pseudonym}",
            BucketSpec(rate=_RATE_PER_MINUTE / 60, burst=_RATE_PER_MINUTE),
        )
        if not taken.allowed:
            response = _problem(429, "Too many requests", code="rate_limited")
            response.headers["Retry-After"] = str(taken.retry_after)
            return response
        try:
            document = parse_strict_json(await read_body(request, MAX_BODY))
            accepted = validate_handover(document)
        except BodyTooLargeError:
            return _problem(413, "Payload too large", code="too_large")
        except (StrictJsonError, ValueError) as exc:
            reason = exc.reason if isinstance(exc, HandoverInvalidError) else "schema"
            gateway.security.emit(
                "data_handover_refused", tenant=identity.tenant, user=pseudonym, code=reason
            )
            return _invalid(reason)
        except HandoverSchemaError:
            _LOG.error("handover schema copy does not match its pin")
            return _problem(503, "Unavailable", code="handover_schema")
        status, doc = await _control_plane(
            gateway,
            "POST",
            "",
            tenant=identity.tenant,
            assertion=_assertion(gateway, _transient(gateway, caller)),
            body={"object": accepted},
        )
        if _no_build_right(status, doc):
            gateway.security.emit(
                "data_handover_refused", tenant=identity.tenant, user=pseudonym, code="build_right"
            )
            return _build_refused()
        if status in {401, 403}:
            return _problem(403, "Forbidden", code="forbidden_or_not_found")
        if status not in {200, 201} or not _well_formed(doc):
            return _problem(503, "Unavailable", code="upstream_unavailable")
        assert doc is not None  # noqa: S101 - checked by _well_formed
        draft_url = (
            f"{config.public_url}/handover/{doc['id']}"
            f"?from={quote(from_reference(accepted['analysis']), safe=':~')}"
        )
        gateway.security.emit(
            "data_handover_received",
            tenant=identity.tenant,
            user=pseudonym,
            created=status == 201,  # noqa: PLR2004
        )
        return JSONResponse(
            {"draft_id": doc["draft_id"], "draft_url": draft_url},
            status_code=status,
            headers=_NO_STORE,
        )

    async def ask_data(current: DataHandover, session: Session, obj: dict[str, Any]) -> int:
        """Status of Data's answer for the person, or 503 when Data cannot be asked."""
        analysis = obj["analysis"]
        url = (
            f"{current.data_url.rstrip('/')}/api/v1/analyses/"
            f"{quote(str(analysis['id']), safe='')}/versions/{int(analysis['version'])}"
        )
        try:
            bearer = await gateway.rpc.exchange_for_session(
                session, "data:handover", current.exchange
            )
        except RpcError as exc:
            return 401 if exc.code is ErrorCode.SESSION_EXPIRED else 503
        except TokenExchangeError as exc:
            _LOG.info("token exchange for the handover failed: %s", type(exc).__name__)
            return 503
        headers = {
            "Authorization": f"Bearer {bearer}",
            "Accept": "application/json",
            REQUEST_ID_HEADER: current_request_id(),
        }
        try:
            if current.http is not None:
                response = await current.http.get(
                    url, headers=headers, timeout=_TIMEOUT, follow_redirects=False
                )
            else:
                async with httpx.AsyncClient(follow_redirects=False) as client:
                    response = await client.get(url, headers=headers, timeout=_TIMEOUT)
        except httpx.HTTPError as exc:
            _LOG.info("data not reachable for the handover: %s", type(exc).__name__)
            return 503
        return response.status_code

    @app.post("/gw/v1/handovers/{handover_id}:open", include_in_schema=False)
    async def open_landing(  # noqa: PLR0911, PLR0912 - one exit per state
        handover_id: str, request: Request
    ) -> Response:
        session = await gateway.load_session(request)
        if session is None:
            return _problem(401, "Unauthorized")
        refusal = gateway.write_refusal(request, session, step_up=False)
        if refusal is not None:
            return refusal
        current = gateway.data_handover
        try:
            parsed = uuid.UUID(handover_id)
        except ValueError:
            return _problem(404, "Not found")
        if current is None:
            return _problem(404, "Not found")
        tenant = session.identity.tenant
        assertion = _assertion(gateway, session)
        path = f"/{parsed}"
        status, doc = await _control_plane(gateway, "GET", path, tenant=tenant, assertion=assertion)
        if _no_build_right(status, doc):
            return _build_refused(way_back(current.console_url, request.query_params.get("from")))
        if status == 404:  # noqa: PLR2004
            return _problem(404, "Not found")
        if status != 200 or not _well_formed(doc):  # noqa: PLR2004
            return _problem(503, "Unavailable", code=UNAVAILABLE, error="upstream_unavailable")
        assert doc is not None  # noqa: S101 - checked by _well_formed
        obj = doc["object"]
        try:
            valid = validate_handover(obj)
        except (HandoverInvalidError, HandoverSchemaError):
            return _problem(503, "Unavailable", code=UNAVAILABLE, error="upstream_unavailable")
        base = {"id": doc["id"], "draft_id": doc["draft_id"], "banner": _banner(valid)}
        if doc["state"] == "drafted":
            return JSONResponse({**base, "state": "drafted"}, headers=_NO_STORE)
        answer = await ask_data(current, session, valid)
        if answer == 401:  # noqa: PLR2004
            return _problem(401, "Unauthorized", code="session_expired")
        if answer in {403, 404}:
            await _control_plane(
                gateway,
                "POST",
                f"{path}:refused",
                tenant=tenant,
                assertion=assertion,
                body={"code": REFUSED},
            )
            gateway.security.emit("data_handover_data_refused", tenant=tenant, status=answer)
            return _problem(
                403,
                "Forbidden",
                code=REFUSED,
                error="forbidden_or_not_found",
                return_url=valid["return_url"],
                **{"from": from_reference(valid["analysis"])},
            )
        if answer != 200:  # noqa: PLR2004
            return _problem(
                503,
                "Unavailable",
                code=UNAVAILABLE,
                error="upstream_unavailable",
                return_url=valid["return_url"],
            )
        status, checked = await _control_plane(
            gateway, "POST", f"{path}:checked", tenant=tenant, assertion=assertion, body={}
        )
        if _no_build_right(status, checked):
            return _build_refused(way_back(current.console_url, request.query_params.get("from")))
        if status != 200 or not _well_formed(checked):  # noqa: PLR2004
            return _problem(503, "Unavailable", code=UNAVAILABLE, error="upstream_unavailable")
        assert checked is not None  # noqa: S101 - checked by _well_formed
        return JSONResponse(
            {**base, "state": checked["state"], "screens": draft_screens(valid)},
            headers=_NO_STORE,
        )

    async def refuse_request(request: Request, tenant: str, sub: str) -> Response | None:
        """Same limit and body rule for both ways of asking (one bucket per person)."""
        pseudonym = gateway.access_log.pseudonym(tenant, sub)
        taken = await gateway.limiter.take(
            f"build-request:{tenant}:{pseudonym}",
            BucketSpec(rate=_RATE_PER_MINUTE / 60, burst=_RATE_PER_MINUTE),
        )
        if not taken.allowed:
            response = _problem(429, "Too many requests", code="rate_limited")
            response.headers["Retry-After"] = str(taken.retry_after)
            return response
        try:
            raw = await read_body(request, _MAX_REQUEST_BODY)
            body = parse_strict_json(raw) if raw.strip() else {}
        except BodyTooLargeError:
            return _problem(413, "Payload too large", code="too_large")
        except (StrictJsonError, ValueError):
            return _problem(422, "Unprocessable content", code="invalid_input")
        if body != {}:
            # Who asks is the caller's person; nothing else is taken.
            return _problem(422, "Unprocessable content", code="invalid_input")
        return None

    async def file_request(tenant: str, assertion: str) -> Response:
        try:
            response = await gateway.control_plane.build_request_call(
                tenant=tenant, assertion=assertion
            )
            document = response.json()
        except (httpx.HTTPError, ValueError):
            return _problem(503, "Unavailable", code="upstream_unavailable")
        state = document.get("state") if isinstance(document, dict) else None
        if response.status_code in {401, 403}:
            return _problem(403, "Forbidden", code="forbidden_or_not_found")
        if response.status_code != 202 or state not in {"requested", "not_needed"}:  # noqa: PLR2004
            return _problem(503, "Unavailable", code="upstream_unavailable")
        return JSONResponse({"state": state}, status_code=202, headers=_NO_STORE)

    @app.post(BUILD_REQUESTS_PATH, include_in_schema=False)
    async def request_build_right(request: Request) -> Response:  # noqa: PLR0911 - one exit per refusal
        """Baurecht anfragen: from Data's interface with the person's token (RE-77)."""
        current = gateway.data_handover
        if current is None:
            return _problem(404, "Not found")
        try:
            caller = await current.auth.authenticate(request.headers.get("authorization"))
        except HandoverAuthError as exc:
            gateway.security.emit("build_request_refused", code=exc.code)
            title = {401: "Unauthorized", 403: "Forbidden"}.get(exc.status, "Unavailable")
            return _problem(exc.status, title, code=exc.code)
        identity = caller.identity
        refusal = await refuse_request(request, identity.tenant, identity.sub)
        if refusal is not None:
            return refusal
        return await file_request(identity.tenant, _assertion(gateway, _transient(gateway, caller)))

    @app.post("/gw/v1/build-requests", include_in_schema=False)
    async def request_build_right_in_console(request: Request) -> Response:
        """The same request from Studio's console with the person's session."""
        session = await gateway.load_session(request)
        if session is None:
            return _problem(401, "Unauthorized")
        refusal: Response | None = gateway.write_refusal(request, session, step_up=False)
        if refusal is None:
            refusal = await refuse_request(request, session.identity.tenant, session.identity.sub)
        if refusal is not None:
            return refusal
        return await file_request(session.identity.tenant, _assertion(gateway, session))
