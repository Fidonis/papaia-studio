"""Console documents, kit files and the frame's sign-out (ADR-0084).

- ``GET``/``HEAD`` of a console path with ``Accept: text/html``: the kit frame
  with the console bundle for a signed-in person; a signed-out browser goes
  through ``/gw/v1/auth/login`` and comes back to the same path, except on a
  terminal's start and enrolment page (``/kiosk``, ``/kiosk/enrol``), which are
  served without frame and without data. ``h1``,
  ``<title>`` and breadcrumb come from the console's route table (UXB-P11);
  the name of an app in a title is read with the person's rights, else the
  generic title stays. A path only the catch-all page matches answers 404.
- ``/_kit/<kit version>/{css,js,icons,fonts}/<file>``: files of the vendored
  kit wheel only (fixed folders and suffixes, immutable caching).
- ``/_kit/specimen``: the kit's reference content in the console's frame.
- ``/_kit/brand/logo``: the logo next to the catalog, only while its SHA-256
  equals ``branding.logo_sha256`` and it is PNG, JPEG or WebP of at most 1 MiB.
- ``POST /_kit/sidebar``: the browser's ``pk_sidebar`` cookie as the kit writes it
  (``sidebar_set_cookie``), for Studio's own host, with one
  ``papaia.audit/1`` row that names the setting, not the value.
- ``POST /_kit/appearance``, ``/_kit/language``: no write. Language and
  appearance live in the platform's ``prefs``, and Studio has no token for
  ``papaia-prefs`` (Flow ADR 0148); the forms lead to My area (standalone:
  the overview). The next document reads the shared cookie ``pk_ui``.
- ``POST /auth/logout``: the frame's sign-out form with ``pk_csrf``; it ends at
  the identity provider and comes back to ``/_kit/signed-out``.
- ``GET /_kit/signed-out``: the kit's page after signing out (no frame, no data).

Every frame form needs the session, its ``pk_csrf``, the own origin and exactly
one allowed value; a refused form changes nothing (401 goes through sign-in,
403, 400).

- ``/help``: Studio's terms with the glossary's definitions, the version and
  the contact point in the frame (:mod:`papaia_studio_gateway.console_help`).

The old paths of the console answer ``308`` to the new ones with the query
kept (S-25, :mod:`papaia_studio_gateway.console_paths`), before the sign-in,
so a saved address keeps working. A console page whose navigation rule the
person does not pass answers ``403`` with the kit's state "Nicht gefunden oder
nicht erlaubt" in the frame; so does the address of an object (app, draft,
handover, Flow task) that its owner does not confirm for the person. The old
addresses of "Personen" answer ``308`` to the manager's user page, ``404``
without a manager (:mod:`papaia_studio_gateway.console_nav`).

Registered last: every other route of the gateway wins over the document route.
"""

from __future__ import annotations

import contextlib
import hashlib
import secrets
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final
from urllib.parse import parse_qsl, quote, urlsplit

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, RedirectResponse, Response
from papaia_kit import ui_dist_dir
from papaia_kit.exchange import ExchangeError
from papaia_kit.ui.admin_map import load_admin_map
from papaia_kit.ui.edge import MAX_LOGO_BYTES as MAX_EDGE_LOGO_BYTES
from papaia_kit.ui.edge import EdgePageError, csp_style_source, fill_edge_page
from papaia_kit.ui.prefs import return_target, sidebar_set_cookie
from papaia_kit.ui.specimen import TEXTS as SPECIMEN_TEXTS
from papaia_kit.ui.specimen import specimen_body

from papaia_studio_core.observability import REQUEST_ID_HEADER, current_request_id
from papaia_studio_gateway.console_frame import (
    DEFAULT_INSTALLATION,
    KIOSK_HOME,
    KIT_VERSION,
    SIDEBAR_COOKIE,
    SIDEBARS,
    SIGNED_OUT_PATH,
    ConsoleFrame,
    display,
    is_document_path,
    is_kiosk_page,
    is_kiosk_public,
    return_path,
    wants_html,
)
from papaia_studio_gateway.console_help import help_content
from papaia_studio_gateway.console_nav import (
    MODULE_ID,
    REVIEWER,
    is_removed_page,
    page_allowed,
    refused_page,
    removed_page_target,
)
from papaia_studio_gateway.console_paths import ObjectRef, moved_to, object_of
from papaia_studio_gateway.correlation import current_correlation_id
from papaia_studio_gateway.crypto import CryptoError, constant_time_equals, token_digest
from papaia_studio_gateway.errors import ErrorCode, RpcError
from papaia_studio_gateway.oidc import OidcError
from papaia_studio_gateway.platform_audit import frame_event, record_quietly
from papaia_studio_gateway.web import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    clear_cookie,
    forget_on_device,
    is_cross_site,
)

if TYPE_CHECKING:
    from markupsafe import Markup
    from papaia_kit.catalog import Catalog

    from papaia_studio_gateway.app import Gateway
    from papaia_studio_gateway.console_routes import Match
    from papaia_studio_gateway.sessions import Session

__all__ = ["register_console_routes"]

SIGN_IN_PATH: Final = "/gw/v1/auth/login"
#: Folders of the kit's dist directory a page loads, and the file types in each.
KIT_FOLDERS: Final = {"css": {".css"}, "js": {".js"}, "icons": {".svg"}, "fonts": {".woff2"}}
KIT_TYPES: Final = {
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
}
#: The core's limit for ``platform/brand-logo``.
MAX_LOGO_BYTES: Final = 1024 * 1024
MAX_FORM_BYTES: Final = 2048
MAX_FIELD: Final = 256
#: The values each frame form accepts (kit shell contract 7, ``papaia_kit.ui.prefs``).
APPEARANCES: Final = ("light", "dark")
LANGUAGES: Final = ("browser", "de", "en")
_NO_STORE: Final = {"Cache-Control": "no-store"}
#: An object's name must not hold up the first byte of a page for long.
NAME_TIMEOUT: Final = 2.0
_NOT_FOUND: Final = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
_LOGO_POLICY: Final = "default-src 'none'; style-src 'unsafe-inline'"
_IMMUTABLE: Final = {
    "Cache-Control": "public, max-age=31536000, immutable",
    "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Resource-Policy": "same-origin",
}
_DOCUMENT_HEADERS: Final = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    # same-origin: the frame forms return to the page they were sent from.
    "Referrer-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    # camera and microphone=(self): the shell's own photo and recording dialogs
    # (contract S6, ADR-0090); no frame may.
    "Permissions-Policy": (
        "accelerometer=(), camera=(self), display-capture=(), geolocation=(), gyroscope=(), "
        "magnetometer=(), microphone=(self), midi=(), payment=(), usb=(), serial=(), hid=(), "
        "bluetooth=(), clipboard-read=()"
    ),
    "Vary": "Cookie, Accept, Accept-Language",
}


#: The same for pages nobody is signed in on: neither camera nor microphone.
_NO_DEVICES: Final = _DOCUMENT_HEADERS["Permissions-Policy"].replace("=(self)", "=()")


def _not_found() -> Response:
    return PlainTextResponse("not found", status_code=404, headers=_NOT_FOUND)


def kit_file(version: str, folder: str, name: str) -> Response:
    """A file of the vendored kit's dist folder, or 404."""
    suffixes = KIT_FOLDERS.get(folder)
    if version != KIT_VERSION or suffixes is None:
        return _not_found()
    suffix = "." + name.rsplit(".", 1)[-1] if "." in name else ""
    if (
        not name
        or len(name) > 128  # noqa: PLR2004
        or "/" in name
        or "\\" in name
        or name.startswith(".")
        or suffix not in suffixes
    ):
        return _not_found()
    path = ui_dist_dir() / folder / name
    if not path.is_file():
        return _not_found()
    # The path names the kit version: the bytes never change under it.
    return Response(path.read_bytes(), media_type=KIT_TYPES[suffix], headers=_IMMUTABLE)


def logo_type(data: bytes) -> str | None:
    """Media type of a logo by its first bytes, as the core accepts it; ``None`` otherwise.

    Raster formats only: an SVG could carry script.
    """
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def installation_logo(frame: ConsoleFrame) -> tuple[bytes, str] | None:
    """The logo next to the catalog and its media type, while it is the catalog's; else ``None``."""
    catalog = frame.current_catalog()
    branding = catalog.branding if catalog is not None else None
    digest = str((branding or {}).get("logo_sha256") or "").removeprefix("sha256:")
    folder = frame.platform_dir
    if not digest or folder is None:
        return None
    try:
        with (folder / "brand-logo").open("rb") as handle:
            data = handle.read(MAX_LOGO_BYTES + 1)
    except OSError:
        return None
    media = logo_type(data)
    if len(data) > MAX_LOGO_BYTES or media is None or hashlib.sha256(data).hexdigest() != digest:
        return None
    return data, media


def logo(frame: ConsoleFrame) -> Response:
    """The installation's logo next to the catalog, or 404."""
    found = installation_logo(frame)
    if found is None:
        return _not_found()
    data, media = found
    # A logo is shown, never run: the policy allows nothing beyond the image.
    return Response(
        data,
        media_type=media,
        headers={
            "Content-Security-Policy": _LOGO_POLICY,
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-cache",
        },
    )


def signed_out_page(frame: ConsoleFrame, lang: str) -> str:
    """The kit's page after signing out, with the installation's name and logo.

    The page shows no data and loads nothing: the logo is embedded (PNG only,
    the edge page's limit), the name is the catalog's or the installation's.
    """
    page = (ui_dist_dir() / f"signed-out.{lang}.html").read_text(encoding="utf-8")
    catalog = frame.current_catalog()
    branding = catalog.branding if catalog is not None else None
    name = str((branding or {}).get("name") or frame.installation)
    found = installation_logo(frame)
    embedded = (
        found[0]
        if found is not None and found[1] == "image/png" and len(found[0]) <= MAX_EDGE_LOGO_BYTES
        else None
    )
    try:
        return fill_edge_page(page, name=name, logo=embedded)
    except EdgePageError:
        return fill_edge_page(page, name=DEFAULT_INSTALLATION)


def _session_csrf(request: Request, session: Session) -> str | None:
    """The session's CSRF token from its cookie, only when it belongs to the session."""
    cookie = request.cookies.get(CSRF_COOKIE, "")
    if not cookie or len(cookie) > 256:  # noqa: PLR2004
        return None
    if not constant_time_equals(token_digest(cookie).hex(), session.csrf_hash.hex()):
        return None
    return cookie


def _sign_in(request: Request, frame: ConsoleFrame) -> Response:
    target = return_path(request.url.path, request.url.query, frame.current_catalog())
    return RedirectResponse(
        f"{SIGN_IN_PATH}?return_to={quote(target, safe='')}",
        status_code=303,
        headers={"Cache-Control": "no-store", "Vary": "Cookie, Accept"},
    )


#: Codes of the gateway's Flow refusals: the task is not the person's (or not there).
_TASK_REFUSED: Final = frozenset(
    {ErrorCode.USER_FORBIDDEN, ErrorCode.NOT_FOUND, ErrorCode.INVALID_PARAMS}
)
_BUILD_RIGHT_CODE: Final = "STUDIO-BUILD-001"


def _moved(location: str) -> Response:
    return RedirectResponse(location, status_code=308, headers=_NOT_FOUND)


def _with_query(path: str, query: str) -> str:
    return f"{path}?{query}" if query else path


def _assertion(gateway: Gateway, session: Session) -> str:
    identity = session.identity
    return gateway.tokens.mint_principal_assertion(
        identity.principal(session.created_at),
        display_name=identity.display_name,
        qualification_claims=identity.qualification_claims(),
        channel="shell",
    )


async def _api_get(
    gateway: Gateway, session: Session, path: str, *, wait: float | None = None
) -> httpx.Response | None:
    """A ``GET`` of the control plane's API as the person; ``None`` if unreachable.

    ``wait`` bounds the read in seconds (else the client's own limit).
    """
    client = gateway.api_http or gateway.control_plane_http
    headers = {
        "X-Papaia-Studio-Principal": _assertion(gateway, session),
        REQUEST_ID_HEADER: current_request_id(),
    }
    try:
        if wait is None:
            return await client.get(path, headers=headers)
        return await client.get(path, headers=headers, timeout=wait)
    except httpx.HTTPError:
        return None


async def person_level(gateway: Gateway, session: Session) -> int:
    """The person's level for navigation and page rules, base level and training included.

    A kiosk session opens the device's apps and nothing else, so its level is not looked up.
    """
    if session.is_kiosk:
        return 0 if session.identity.qualification is None else int(session.identity.qualification)
    return await gateway.levels.of(
        session.identity, lambda path: _api_get(gateway, session, path, wait=NAME_TIMEOUT)
    )


async def page_roles(gateway: Gateway, session: Session) -> frozenset[str]:
    """The person's roles for navigation and page rules.

    A person who may approve without a review role (as a colleague) gets the
    page "Reviews" like a holder of the legacy role ``reviewer``. No right
    follows from it: the control plane decides every call by itself.
    """
    roles = frozenset(session.identity.roles)
    if session.is_kiosk:
        return roles
    reviews = await gateway.levels.reviews(
        session.identity, lambda path: _api_get(gateway, session, path, wait=NAME_TIMEOUT)
    )
    return roles | {REVIEWER} if reviews else roles


async def _api_status(gateway: Gateway, session: Session, path: str) -> int | None:
    """Status of a ``GET`` of the control plane's API as the person; ``None`` if unreachable."""
    response = await _api_get(gateway, session, path)
    return response.status_code if response is not None else None


def _app_name(response: httpx.Response | None) -> str | None:
    """The ``name`` of an app the control plane showed the person (200), else ``None``."""
    if response is None or response.status_code != 200:  # noqa: PLR2004
        return None
    try:
        body: Any = response.json()
    except ValueError:
        return None
    name = body.get("name") if isinstance(body, dict) else None
    return name if isinstance(name, str) and name.strip() else None


async def object_name(gateway: Gateway, session: Session, app_id: str) -> str | None:
    """The name of app ``app_id`` as the control plane shows it to this person, else ``None``.

    The read goes through the control plane's own rights check with the
    session's principal on the shell channel, as the console's API calls do:
    an app the person may not read (403, 404) or any failure leaves the title
    generic and names nothing.
    """
    path = f"/api/v1/apps/{quote(app_id, safe='')}"
    return _app_name(await _api_get(gateway, session, path, wait=NAME_TIMEOUT))


def _seen(status: int | None, *, more: frozenset[int] = frozenset()) -> bool | None:
    if status == 200 or status in more:  # noqa: PLR2004
        return True
    if status in {403, 404}:  # noqa: PLR2004
        return False
    return None


@dataclass(frozen=True)
class Seen:
    """Whether a page's object exists for the person, and an app's name when it was read."""

    visible: bool | None
    app_id: str | None = None
    name: str | None = None


async def object_seen(gateway: Gateway, session: Session, ref: ObjectRef) -> Seen:
    """:func:`object_visible`; for an app the same read also yields its name."""
    if ref.check == "app" and ref.value is not None:
        response = await _api_get(gateway, session, f"/api/v1/apps/{ref.value}")
        status = response.status_code if response is not None else None
        return Seen(_seen(status), ref.value, _app_name(response))
    return Seen(await object_visible(gateway, session, ref))


async def _page_object_name(
    gateway: Gateway, session: Session, match: Match | None, ref: ObjectRef | None, seen: Seen
) -> str | None:
    """The name of the app the page names, read with the person's rights, else ``None``."""
    app_id = match.object_id() if match is not None else None
    if app_id is None or session.is_kiosk:
        # A kiosk session sees only the device's apps; its pages keep the generic title.
        return None
    if ref is not None and seen.app_id == app_id:
        return seen.name
    if seen.visible is False:
        return None
    return await object_name(gateway, session, app_id)


async def object_visible(  # noqa: PLR0911 - one exit per owner and answer
    gateway: Gateway, session: Session, ref: ObjectRef
) -> bool | None:
    """Whether the object exists for the person: ``True``, ``False``, or ``None`` if unknown.

    Each owner answers with the person's rights: the control plane for apps,
    drafts and handovers, Flow for a task. Only reads; nothing changes. An
    unreachable owner leaves the page to its own error state.
    """
    if ref.value is None:
        return False
    if ref.check == "app":
        return _seen(await _api_status(gateway, session, f"/api/v1/apps/{ref.value}"))
    if ref.check == "draft":
        return _seen(await _api_status(gateway, session, f"/api/v1/apps/{ref.value}/drafts"))
    if ref.check == "handover":
        return await _handover_visible(gateway, session, ref.value)
    try:
        task = await gateway.rpc.open_task(session, ref.value)
    except RpcError as exc:
        if exc.code in _TASK_REFUSED:
            return False
        # A task already done is still the person's: the page says so.
        return True if exc.code is ErrorCode.CONFLICT else None
    except ExchangeError:
        return None
    return task.app is not None


async def _handover_visible(gateway: Gateway, session: Session, handover_id: str) -> bool | None:
    if gateway.data_handover is None:
        return False
    try:
        response = await gateway.control_plane.handover_call(
            "GET",
            f"/{handover_id}",
            tenant=session.identity.tenant,
            assertion=_assertion(gateway, session),
        )
    except httpx.HTTPError:
        return None
    if response.status_code == 403:  # noqa: PLR2004
        try:
            code = response.json().get("code")
        except (ValueError, AttributeError):
            code = None
        # Without build right the landing offers to ask for it (UXA-S04).
        return True if code == _BUILD_RIGHT_CODE else False  # noqa: SIM210
    return _seen(response.status_code)


def _manager_move(path: str, catalog: Catalog | None) -> Response | None:
    """An old path the kit's admin map leads into the manager (``/admin/audit``)."""
    admin = load_admin_map()
    found = admin.redirects.get(path.lower())
    if found is None or found[0] is not None:
        return None
    if catalog is None:
        return _not_found()
    target = admin.redirect(catalog, MODULE_ID, path.lower())
    return _not_found() if target is None else _moved(target)


def register_console_routes(app: FastAPI, gateway: Gateway) -> None:  # noqa: PLR0915 - route table
    """Add the console's document routes; call after every other route."""
    frame = gateway.console
    if frame is None:
        return
    public = urlsplit(gateway.config.public_url)
    origin = f"{public.scheme}://{public.netloc}"

    def public_document(request: Request, *, signed_in: bool = False) -> Response:
        """A page of a shared terminal without the frame (S9).

        Signed out: the start or enrolment page, without camera and microphone.
        A kiosk session: the start page or one of the device's apps, whose
        recording dialog may use the microphone (ADR-0115).
        """
        nonce = secrets.token_urlsafe(16)
        shown = display(request.headers.get("cookie"), request.headers.get("accept-language"), None)
        body = frame.render_public(lang=shown.lang, theme=shown.theme, nonce=nonce).encode("utf-8")
        return Response(
            b"" if request.method == "HEAD" else body,
            media_type="text/html; charset=utf-8",
            headers={
                **_DOCUMENT_HEADERS,
                **({} if signed_in else {"Permissions-Policy": _NO_DEVICES}),
                "Content-Security-Policy": frame.policy(nonce),
                "Content-Length": str(len(body)),
            },
        )

    async def document(  # noqa: PLR0911 - one exit per kind of page
        request: Request, *, title: str | None = None, content: Markup | None = None
    ) -> Response:
        path = request.url.path
        new = moved_to(path)
        if new is not None:
            # S-25: a saved address keeps working, with its query (``from`` too).
            return _moved(_with_query(new, request.url.query))
        session = await gateway.load_session(request)
        if session is None:
            # A shared terminal has nobody yet; every other page needs a person.
            return public_document(request) if is_kiosk_public(path) else _sign_in(request, frame)
        if session.is_kiosk:
            # A terminal shows its start page and the device's apps, full screen:
            # no navigation into the console, the catalog or other modules (S9).
            if not is_kiosk_page(path):
                return RedirectResponse(KIOSK_HOME, status_code=303, headers=_NOT_FOUND)
            return public_document(request, signed_in=True)
        identity = session.identity
        if is_removed_page(path):
            # "Personen" is the manager's (PLT-77): its user page, or nothing.
            target = removed_page_target(path, frame.current_catalog())
            if target is None:
                return _not_found()
            return _moved(target)
        manager = _manager_move(path, frame.current_catalog())
        if manager is not None:
            return manager
        nonce = secrets.token_urlsafe(16)
        shown = display(
            request.headers.get("cookie"),
            request.headers.get("accept-language"),
            request.cookies.get(SIDEBAR_COOKIE),
        )
        level = await person_level(gateway, session)
        roles = await page_roles(gateway, session)
        status = 200
        breadcrumb: tuple[tuple[str, str], ...] = ()
        # The same rule that hides the entry refuses its address (S-24 Nr. 3).
        refused = not page_allowed(path, roles, level)
        ref = None if refused or content is not None else object_of(path)
        seen = await object_seen(gateway, session, ref) if ref is not None else Seen(None)
        if seen.visible is False:
            # Another's object and a missing one look alike (forbidden_or_not_found).
            refused = True
        if refused:
            status = 403
            title, content = refused_page(shown.lang, current_correlation_id())
        elif title is None:
            match = frame.routes.match(path) if frame.routes is not None else None
            name = await _page_object_name(gateway, session, match, ref, seen)
            header = frame.page_header(shown.lang, match, name)
            title, breadcrumb, status = header.title, header.breadcrumb, header.status
        html = frame.render(
            shown=shown,
            person=identity.display_name or identity.sub,
            roles=sorted(identity.roles),
            nav_roles=roles,
            csrf=_session_csrf(request, session),
            path=path,
            nonce=nonce,
            title=title,
            breadcrumb=breadcrumb,
            content=content,
            level=level,
            query=request.url.query,
        )
        headers = {**_DOCUMENT_HEADERS, "Content-Security-Policy": frame.policy(nonce)}
        body = b"" if request.method == "HEAD" else html.encode("utf-8")
        return Response(
            body,
            status_code=status,
            media_type="text/html; charset=utf-8",
            headers={**headers, "Content-Length": str(len(html.encode("utf-8")))},
        )

    @app.get("/_kit/brand/logo", include_in_schema=False)
    async def brand_logo() -> Response:
        return logo(frame)

    @app.get("/_kit/specimen", include_in_schema=False)
    async def specimen(request: Request) -> Response:
        if not wants_html(request.headers.get("accept")):
            return _not_found()
        lang = display(
            request.headers.get("cookie"), request.headers.get("accept-language"), None
        ).lang
        return await document(
            request, title=SPECIMEN_TEXTS[lang]["title"], content=specimen_body(lang)
        )

    @app.get("/help", include_in_schema=False)
    async def help_page(request: Request) -> Response:
        if not wants_html(request.headers.get("accept")):
            return _not_found()
        lang = display(
            request.headers.get("cookie"), request.headers.get("accept-language"), None
        ).lang
        title, content = help_content(lang, frame.current_catalog())
        return await document(request, title=title, content=content)

    @app.get("/_kit/{version}/{folder}/{name}", include_in_schema=False)
    async def kit_asset(version: str, folder: str, name: str) -> Response:
        return kit_file(version, folder, name)

    def back(request: Request) -> str:
        """The page a form was sent from: a ``Referer`` of the own origin, else ``/``."""
        try:
            return return_target(request.headers.get("referer"), origin=origin)
        except ValueError:  # a public address without https (development)
            return "/"

    async def frame_form(
        request: Request, name: str, allowed: tuple[str, ...]
    ) -> tuple[Session, str] | Response:
        """The session and the one allowed value of a frame form, or the refusal.

        Order: foreign origin (403), no session (sign-in, then back to the
        page), a body that is not one small form with known, unrepeated
        fields (400), ``pk_csrf`` of the session (403), the value (400).
        """
        path = request.url.path[:80]
        if is_cross_site(request, origin):
            gateway.security.emit("csrf_failure", tenant=None, path=path)
            return PlainTextResponse("forbidden", status_code=403, headers=_NOT_FOUND)
        session = await gateway.load_session(request)
        if session is None:
            return RedirectResponse(
                f"{SIGN_IN_PATH}?return_to={quote(back(request), safe='')}",
                status_code=303,
                headers=_NO_STORE,
            )
        pairs = await _form_pairs(request)
        names = [key for key, _ in pairs] if pairs is not None else []
        if pairs is None or len(set(names)) != len(names) or not set(names) <= {"pk_csrf", name}:
            return PlainTextResponse("bad request", status_code=400, headers=_NOT_FOUND)
        fields = dict(pairs)
        expected = _session_csrf(request, session)
        token = fields.get("pk_csrf", "")
        if not token or expected is None or not constant_time_equals(token, expected):
            gateway.security.emit("csrf_failure", tenant=session.identity.tenant, path=path)
            return PlainTextResponse("forbidden", status_code=403, headers=_NOT_FOUND)
        value = fields.get(name)
        if value not in allowed:
            return PlainTextResponse("bad request", status_code=400, headers=_NOT_FOUND)
        return session, value

    @app.post("/_kit/sidebar", include_in_schema=False)
    async def sidebar(request: Request) -> Response:
        checked = await frame_form(request, "sidebar", SIDEBARS)
        if isinstance(checked, Response):
            return checked
        session, value = checked
        await record_quietly(
            gateway.rpc.audit,
            frame_event(
                operation="set_sidebar",
                setting="sidebar",
                correlation_id=current_correlation_id(),
                sub=session.identity.sub,
                azp=gateway.rpc.audit_client,
                now=gateway.clock(),
            ),
        )
        response = RedirectResponse(back(request), status_code=303, headers=_NO_STORE)
        # Studio knows no platform domain of ``pk_ui``, so the cookie stays host-only.
        response.headers.append("set-cookie", sidebar_set_cookie(value, domain=None))
        return response

    async def to_my_area(request: Request, name: str, allowed: tuple[str, ...]) -> Response:
        # Written only in My area with the person's prefs token; Studio writes nothing.
        checked = await frame_form(request, name, allowed)
        if isinstance(checked, Response):
            return checked
        return RedirectResponse(frame.my_area() or "/", status_code=303, headers=_NO_STORE)

    @app.post("/_kit/appearance", include_in_schema=False)
    async def appearance(request: Request) -> Response:
        return await to_my_area(request, "appearance", APPEARANCES)

    @app.post("/_kit/language", include_in_schema=False)
    async def language(request: Request) -> Response:
        return await to_my_area(request, "language", LANGUAGES)

    @app.get(SIGNED_OUT_PATH, include_in_schema=False)
    async def signed_out(request: Request) -> Response:
        lang = display(
            request.headers.get("cookie"), request.headers.get("accept-language"), None
        ).lang
        page = signed_out_page(frame, lang)
        return Response(
            page,
            media_type="text/html; charset=utf-8",
            headers={
                **_DOCUMENT_HEADERS,
                "Permissions-Policy": _NO_DEVICES,
                "Content-Security-Policy": (
                    f"default-src 'none'; style-src {csp_style_source(page)}; img-src data:; "
                    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
                ),
            },
        )

    @app.post("/auth/logout", include_in_schema=False)
    async def frame_logout(request: Request) -> Response:
        """The frame's sign-out form: ``pk_csrf`` of the session, then the IdP's end.

        The identity provider sends the browser back to the kit's signed-out
        page unless the operator named another address.
        """
        config = gateway.config
        session = await gateway.load_session(request)
        if session is None:
            response: Response = RedirectResponse(
                SIGNED_OUT_PATH, status_code=303, headers=_NOT_FOUND
            )
        else:
            pairs = await _form_pairs(request)
            tokens = [v for k, v in pairs or [] if k == "pk_csrf"]
            expected = _session_csrf(request, session)
            if (
                is_cross_site(request, origin)
                or len(tokens) != 1
                or expected is None
                or not constant_time_equals(tokens[0], expected)
            ):
                gateway.security.emit(
                    "csrf_failure", tenant=session.identity.tenant, path="auth/logout"
                )
                return PlainTextResponse("forbidden", status_code=403, headers=_NOT_FOUND)
            id_token = None
            with contextlib.suppress(CryptoError, ValueError, KeyError):
                id_token = session.tokens(gateway.sealed).id_token
            await gateway.end_session(session.id_hash)
            target = config.post_logout_redirect_url or origin + SIGNED_OUT_PATH
            url = None
            with contextlib.suppress(OidcError):
                url = await gateway.oidc.logout_url(id_token=id_token, post_logout_redirect=target)
            response = RedirectResponse(url or SIGNED_OUT_PATH, status_code=303, headers=_NOT_FOUND)
        clear_cookie(response, SESSION_COOKIE)
        clear_cookie(response, CSRF_COOKIE, http_only=False)
        forget_on_device(response)
        return response

    @app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def console_document(path: str, request: Request) -> Response:  # noqa: ARG001
        if not is_document_path(request.url.path) or not wants_html(request.headers.get("accept")):
            return _not_found()
        return await document(request)


async def _form_pairs(request: Request) -> list[tuple[str, str]] | None:
    """The fields of a small url-encoded form in order, or ``None`` for any other body."""
    media = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if media != "application/x-www-form-urlencoded":
        return None
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_FORM_BYTES:
            return None
    try:
        pairs = parse_qsl(
            body.decode("ascii"), keep_blank_values=True, strict_parsing=True, max_num_fields=8
        )
    except (UnicodeDecodeError, ValueError):
        return None
    if any(len(key) > MAX_FIELD or len(value) > MAX_FIELD for key, value in pairs):
        return None
    return pairs


def issuer_origin(issuer: str) -> str | None:
    """Scheme and authority of the issuer, for the policy's ``form-action``."""
    parts = urlsplit(issuer)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc}"
