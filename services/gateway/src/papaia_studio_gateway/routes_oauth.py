"""HTTP routes of the device sign-in for CLI and builder (RFC 8628, 7662, 8693; ADR-0021).

=================================================  =========================================
``GET  /.well-known/oauth-authorization-server``   RFC 8414 metadata
``POST /gw/v1/oauth/device_authorization``         start a device sign-in (rate limited)
``POST /gw/v1/oauth/token``                        device code, refresh, token exchange
``POST /gw/v1/oauth/introspect``                   RFC 7662 (confidential clients only)
``POST /gw/v1/oauth/revoke``                       RFC 7009 (ends the whole grant)
``GET  /gw/v1/oauth/device``                       confirmation page (shell session)
``POST /gw/v1/oauth/device``                       approve or deny (session + form CSRF)
``GET  /gw/v1/oauth/grants``                       the person's own CLI/builder sign-ins
``DELETE /gw/v1/oauth/grants/{id}``                end one of them (session + CSRF)
=================================================  =========================================

Every token endpoint answers with ``Cache-Control: no-store`` and RFC 6749
error bodies whose descriptions are fixed texts (never input echoes).
Confirming a device code requires a shell session: the person signs in at
their own IdP in their own browser, so CLI and builder never see a password
or an IdP token.
"""

from __future__ import annotations

import base64
import binascii
import secrets
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qsl, quote, unquote

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from papaia_studio_core.channels import BuilderClients
from papaia_studio_gateway.crypto import constant_time_equals, token_digest
from papaia_studio_gateway.oauth import (
    DEVICE_GRANT,
    TOKEN_EXCHANGE_GRANT,
    Channel,
    OAuthClient,
    OAuthError,
    OAuthServer,
    format_user_code,
)
from papaia_studio_gateway.pages import DevicePage, render_device_page
from papaia_studio_gateway.platform_builder import PlatformTokenError
from papaia_studio_gateway.ratelimit import BucketSpec
from papaia_studio_gateway.web import CSRF_COOKIE, BodyTooLargeError, is_cross_site, read_body

if TYPE_CHECKING:
    from papaia_studio_gateway.app import Gateway
    from papaia_studio_gateway.claims import Identity

__all__ = ["register_oauth_routes"]

_NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache", "X-Content-Type-Options": "nosniff"}
#: Holds the platform's person token (at most 16 KiB) and the other parameters (ADR-0094).
_FORM_MAX_BYTES = 20 * 1024
#: Lookups of user codes per session and minute (19^8 codes: guessing is hopeless).
_LOOKUP_BUCKET = BucketSpec(rate=10 / 60, burst=10)


def _page_headers(nonce: str) -> dict[str, str]:
    return {
        **_NO_STORE,
        "Content-Security-Policy": (
            f"default-src 'none'; style-src 'nonce-{nonce}'; form-action 'self'; "
            "frame-ancestors 'none'; base-uri 'none'"
        ),
        "X-Frame-Options": "DENY",
        # same-origin, not no-referrer: with no-referrer browsers send
        # ``Origin: null`` on the confirmation form's POST, which the
        # cross-site check must refuse. Nothing leaves the origin either way.
        "Referrer-Policy": "same-origin",
        "Cross-Origin-Opener-Policy": "same-origin",
    }


def _oauth_error(exc: OAuthError) -> JSONResponse:
    headers = dict(_NO_STORE)
    if exc.status == 401:  # noqa: PLR2004
        headers["WWW-Authenticate"] = 'Basic realm="papaia-studio"'
    return JSONResponse(exc.body(), status_code=exc.status, headers=headers)


async def _form(request: Request) -> dict[str, str]:
    """``application/x-www-form-urlencoded`` body; duplicate parameters are refused."""
    if not request.headers.get("content-type", "").startswith("application/x-www-form-urlencoded"):
        raise OAuthError("invalid_request", "Use a form-encoded body.")
    try:
        body = await read_body(request, _FORM_MAX_BYTES)
    except BodyTooLargeError as exc:
        raise OAuthError("invalid_request", "Request too large.", 413) from exc
    pairs = parse_qsl(body.decode("utf-8", "replace"), keep_blank_values=True)
    form: dict[str, str] = {}
    for key, value in pairs:
        if key in form:  # RFC 6749 section 3.2: parameters must not repeat
            raise OAuthError("invalid_request", "Repeated parameter.")
        form[key] = value
    return form


def _basic_client(request: Request, server: OAuthServer) -> tuple[OAuthClient | None, bool]:
    """Client from HTTP Basic auth: ``(client, authenticated)``."""
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("basic "):
        return None, False
    try:
        raw = base64.b64decode(header[6:].strip(), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        return None, False
    client_id, _, secret = raw.partition(":")
    client = server.client(unquote(client_id))
    if client is None or not client.authenticate(unquote(secret)):
        return None, False
    return client, True


def register_oauth_routes(app: FastAPI, gateway: Gateway) -> None:  # noqa: PLR0915 - route table
    """Add the device sign-in routes (only when an :class:`OAuthServer` is configured)."""
    server = gateway.oauth
    if server is None:
        return

    def client_ip(request: Request) -> str:
        return request.client.host if request.client else "unknown"

    @app.get("/.well-known/oauth-authorization-server")
    async def oauth_metadata() -> Response:
        return JSONResponse(server.metadata(), headers={"Cache-Control": "public, max-age=300"})

    @app.post("/gw/v1/oauth/device_authorization")
    async def device_authorization(request: Request) -> Response:
        taken = await gateway.limiter.take(f"oauth-dev:{client_ip(request)}", gateway.device_bucket)
        if not taken.allowed:
            gateway.security.emit("oauth_device_rate_limited")
            return JSONResponse(
                {"error": "slow_down", "error_description": "Too many sign-in attempts."},
                status_code=429,
                headers={**_NO_STORE, "Retry-After": str(taken.retry_after)},
            )
        try:
            form = await _form(request)
            body = await server.device_authorization(
                client_id=form.get("client_id"),
                resource=form.get("resource"),
                scope=form.get("scope"),
                now=gateway.clock(),
            )
        except OAuthError as exc:
            return _oauth_error(exc)
        return JSONResponse(body, headers=_NO_STORE)

    @app.post("/gw/v1/oauth/token")
    async def token(request: Request) -> Response:
        now = gateway.clock()
        form: dict[str, str] = {}
        grant_type: str | None = None
        try:
            form = await _form(request)
            grant_type = form.get("grant_type")
            if grant_type == DEVICE_GRANT:
                body = await server.token_device(
                    client_id=form.get("client_id"), device_code=form.get("device_code"), now=now
                )
            elif grant_type == "refresh_token":
                body = await server.token_refresh(
                    client_id=form.get("client_id"),
                    refresh_token=form.get("refresh_token"),
                    now=now,
                )
            elif grant_type == TOKEN_EXCHANGE_GRANT:
                client, _ = _basic_client(request, server)
                body = await server.token_exchange(
                    client=client,
                    subject_token=form.get("subject_token"),
                    subject_token_type=form.get("subject_token_type"),
                    audience=form.get("audience"),
                    now=now,
                )
            else:
                raise OAuthError("unsupported_grant_type", "Grant type not supported.")
        except OAuthError as exc:
            if exc.event is not None:
                # An exchange names the builder server, not the program behind the token.
                program = exc.client_id or form.get("client_id", "")
                gateway.security.emit(exc.event, tenant=exc.tenant, client=program[:64])
            return _oauth_error(exc)
        if grant_type == DEVICE_GRANT:
            gateway.security.emit(
                "oauth_grant_issued",
                channel=body.get("ty_channel"),
                client=str(form.get("client_id", ""))[:64],
            )
        return JSONResponse(body, headers=_NO_STORE)

    @app.post("/gw/v1/oauth/introspect")
    async def introspect(request: Request) -> Response:
        client, ok = _basic_client(request, server)
        if not ok or client is None:
            return _oauth_error(OAuthError("invalid_client", "Client authentication failed.", 401))
        try:
            form = await _form(request)
        except OAuthError as exc:
            return _oauth_error(exc)
        try:
            found = await server.introspect_for(client, form.get("token", ""), gateway.clock())
        except PlatformTokenError as exc:
            gateway.security.emit("builder_platform_token_refused", code=exc.code)
            if exc.status == 503:  # noqa: PLR2004
                return _oauth_error(OAuthError("temporarily_unavailable", "Please try again.", 503))
            found = None
        return JSONResponse(await server.introspection_body(found), headers=_NO_STORE)

    @app.post("/gw/v1/oauth/revoke")
    async def revoke(request: Request) -> Response:
        try:
            form = await _form(request)
        except OAuthError as exc:
            return _oauth_error(exc)
        revoked = await server.revoke_token(form.get("token", ""), gateway.clock())
        if revoked is not None:
            gateway.security.emit(
                "oauth_grant_revoked", tenant=revoked.tenant, channel=revoked.channel.value
            )
        # RFC 7009 section 2.2: unknown tokens are not an error.
        return Response(status_code=200, headers=_NO_STORE)

    # ------------------------------------------------------- confirmation
    def html(page: DevicePage, status: int = 200) -> HTMLResponse:
        nonce = secrets.token_urlsafe(16)
        return HTMLResponse(
            render_device_page(page, nonce), status_code=status, headers=_page_headers(nonce)
        )

    async def builder_refusal(
        client: OAuthClient, identity: Identity, locale: str
    ) -> Response | None:
        """The page that says why a builder client cannot be connected, if it cannot."""
        if client.channel is not Channel.BUILDER:
            return None
        state = await server.client_access(identity.tenant, client.client_id)
        if state is BuilderClients.ON:
            return None
        gateway.security.emit(
            "builder_clients_refused", tenant=identity.tenant, client=client.client_id
        )
        page = DevicePage(
            "refused",
            locale,
            display_name=identity.display_name,
            message_key=state.message_key,
        )
        return html(page, 503 if state is BuilderClients.UNKNOWN else 403)

    def step_up_redirect(user_code: str) -> Response:
        """Through a fresh sign-in back to the confirmation page of ``user_code``."""
        target = "/gw/v1/oauth/device?user_code=" + quote(user_code[:16])
        return RedirectResponse(
            "/gw/v1/auth/login?step_up=1&return_to=" + quote(target, safe=""),
            status_code=303,
            headers=_NO_STORE,
        )

    def accept_locale(request: Request) -> str:
        return request.headers.get("accept-language", "en")[:2]

    @app.get("/gw/v1/oauth/device")
    async def device_page(  # noqa: PLR0911 - one exit per refusal
        request: Request, user_code: str | None = None
    ) -> Response:
        session = await gateway.load_session(request)
        if session is None:
            target = "/gw/v1/oauth/device"
            if user_code:
                target += "?user_code=" + quote(user_code[:16])
            return RedirectResponse(
                "/gw/v1/auth/login?return_to=" + quote(target, safe=""),
                status_code=302,
                headers=_NO_STORE,
            )
        identity = session.identity
        locale = identity.locale or accept_locale(request)
        if not user_code:
            return html(DevicePage("enter", locale, display_name=identity.display_name))
        taken = await gateway.limiter.take(f"oauth-lookup:{session.id_hash.hex()}", _LOOKUP_BUCKET)
        if not taken.allowed:
            return html(DevicePage("busy", locale, display_name=identity.display_name), 429)
        now = gateway.clock()
        pending = await server.pending(user_code, now)
        client = await server.client_for(identity.tenant, pending.client_id) if pending else None
        if pending is None or client is None:
            gateway.security.emit("oauth_device_code_unknown", tenant=identity.tenant)
            return html(DevicePage("invalid", locale, display_name=identity.display_name), 404)
        refused = await builder_refusal(client, identity, locale)
        if refused is not None:
            return refused
        if not gateway.step_up_fresh(session):
            # Approving hands a token to a device: like publishing, it needs a
            # recent sign-in (security review 2026-12-30, L2).
            return step_up_redirect(user_code)
        return html(
            DevicePage(
                "confirm",
                locale,
                csrf=request.cookies.get(CSRF_COOKIE, ""),
                user_code=format_user_code(pending.user_code),
                client_name=client.name,
                channel=client.channel.value,
                ceiling=min(client.ceiling, gateway.builder_ceiling).value,
                age_seconds=max(0, int((now - pending.created_at).total_seconds())),
                expires_minutes=max(1, int((pending.expires_at - now).total_seconds() // 60)),
                display_name=identity.display_name,
            )
        )

    @app.post("/gw/v1/oauth/device")
    async def device_decide(request: Request) -> Response:  # noqa: PLR0911 - one exit per failure
        session = await gateway.load_session(request)
        if session is None:
            return RedirectResponse("/gw/v1/oauth/device", status_code=303, headers=_NO_STORE)
        identity = session.identity
        locale = identity.locale or accept_locale(request)
        try:
            form = await _form(request)
        except OAuthError:
            return html(DevicePage("invalid", locale), 400)
        # A plain HTML form cannot set the CSRF header, so the token travels
        # in the body and is checked against cookie and session alike.
        csrf = form.get("csrf", "")
        cookie = request.cookies.get(CSRF_COOKIE, "")
        if (
            is_cross_site(request, gateway.config.public_url)
            or not csrf
            or not constant_time_equals(csrf, cookie)
            or not constant_time_equals(token_digest(csrf).hex(), session.csrf_hash.hex())
        ):
            gateway.security.emit("csrf_failure", tenant=identity.tenant, path="oauth_device")
            return html(DevicePage("invalid", locale), 403)
        now = gateway.clock()
        pending = await server.pending(form.get("user_code", ""), now)
        if pending is None:
            return html(DevicePage("invalid", locale, display_name=identity.display_name), 404)
        approve = form.get("decision") == "approve"
        if approve and not gateway.step_up_fresh(session):
            # Denying needs nothing; approving needs a recent sign-in (L2).
            gateway.security.emit("step_up_required", tenant=identity.tenant)
            return step_up_redirect(pending.user_code)
        client = await server.client_for(identity.tenant, pending.client_id)
        if approve and client is not None:
            refused = await builder_refusal(client, identity, locale)
            if refused is not None:
                return refused
        try:
            await server.decide(pending, identity=identity, approve=approve, now=now)
        except OAuthError:
            # Decided in another tab or request a moment ago: nothing changes.
            return html(DevicePage("invalid", locale, display_name=identity.display_name), 409)
        gateway.security.emit(
            "oauth_device_approved" if approve else "oauth_device_denied",
            tenant=identity.tenant,
            user=gateway.access_log.pseudonym(identity.tenant, identity.sub),
            client=pending.client_id,
        )
        state = "approved" if approve else "denied"
        return html(DevicePage(state, locale, display_name=identity.display_name))

    # ---------------------------------------------------------- own grants
    @app.get("/gw/v1/oauth/grants")
    async def my_grants(request: Request) -> Response:
        session = await gateway.load_session(request)
        if session is None:
            return JSONResponse({"error": "session_expired"}, status_code=401, headers=_NO_STORE)
        identity = session.identity
        now = gateway.clock()
        grants = await server.store.grants_of(identity.tenant, identity.sub)
        items: list[dict[str, Any]] = []
        for grant in sorted(grants, key=lambda g: g.created_at, reverse=True):
            if not grant.active(now):
                continue
            client = await server.client_for(identity.tenant, grant.client_id)
            items.append(
                {
                    "id": grant.id,
                    "client_id": grant.client_id,
                    "client_name": client.name if client else grant.client_id,
                    "channel": grant.channel.value,
                    "class_ceiling": (await server.in_force(grant)).ceiling.value,
                    "created_at": grant.created_at.isoformat(),
                    "expires_at": grant.expires_at.isoformat(),
                }
            )
        return JSONResponse({"items": items}, headers=_NO_STORE)

    @app.delete("/gw/v1/oauth/grants/{grant_id}")
    async def revoke_my_grant(grant_id: str, request: Request) -> Response:
        session = await gateway.load_session(request)
        if session is None:
            return JSONResponse({"error": "session_expired"}, status_code=401, headers=_NO_STORE)
        if is_cross_site(request, gateway.config.public_url) or not gateway.csrf_ok(
            request, session
        ):
            return JSONResponse({"error": "csrf_failed"}, status_code=403, headers=_NO_STORE)
        identity = session.identity
        ok = await server.revoke_grant(
            identity.tenant, identity.sub, grant_id[:64], gateway.clock()
        )
        if not ok:
            return JSONResponse({"error": "not_found"}, status_code=404, headers=_NO_STORE)
        gateway.security.emit("oauth_grant_revoked", tenant=identity.tenant, channel="self")
        return Response(status_code=204, headers=_NO_STORE)
