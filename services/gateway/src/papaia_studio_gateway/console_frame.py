"""Console documents in the kit frame (ADR-0084; S-24 Nr. 1, interface spec 3.4 and 3.7).

The gateway renders every document of the console with
``papaia_kit.ui.render_shell()`` after ``parse_shell_input()``: brand, module
switcher, navigation, footer and page header come from the kit, language and
appearance are in the first byte. The console bundle is the content of
``main#pk-main``: the stylesheets and the entry script that the console
build's Vite manifest names.

The manifest is copied into the gateway image by a build stage of the same
commit and read once at start (:func:`load_manifest`); without a valid one the
gateway does not start. Nothing here fetches anything from the console.

The frame is display only. It shows what the session's ID token (display
name, roles) and the platform catalog name; the switcher grants nothing, and
every request is checked on its own.
"""

from __future__ import annotations

import html
import json
import logging
import re
import secrets
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

from markupsafe import Markup
from papaia_kit import __version__ as KIT_VERSION  # noqa: N812 - a constant
from papaia_kit.catalog import Catalog, ServicesReader, resolve_from
from papaia_kit.ui import ShellInputError, parse_shell_input, render_shell
from papaia_kit.ui.glossary import load_glossary
from papaia_kit.ui.prefs import language_from_accept, parse_ui_cookie
from papaia_kit.ui.shell import INPUT_FORMAT

from papaia_studio_gateway import __version__
from papaia_studio_gateway.console_nav import manager_link, navigation
from papaia_studio_gateway.console_paths import takes_way_back
from papaia_studio_gateway.console_routes import Match, RouteTable

__all__ = [
    "KIT_VERSION",
    "DEFAULT_INSTALLATION",
    "DEFAULT_MANIFEST",
    "KIOSK_HOME",
    "PEOPLE_META",
    "PROFILE_META",
    "SIGNED_OUT_PATH",
    "WAY_BACK_META",
    "ConsoleAssets",
    "ConsoleFrame",
    "Display",
    "ManifestError",
    "PageHeader",
    "display",
    "is_document_path",
    "is_kiosk_page",
    "load_manifest",
    "parse_manifest",
    "return_path",
    "wants_html",
    "way_back",
]

_LOG = logging.getLogger("papaia_studio_gateway.console")

MODULE_ID: Final = "studio"
ICON: Final = "studio"
DEFAULT_MANIFEST: Final = "/usr/share/papaia-studio/console-manifest.json"
DEFAULT_INSTALLATION: Final = "papaia Studio"
#: ``branding.name`` of ``papaia.platform-services/1`` (and of the shell input).
MAX_INSTALLATION: Final = 60
MAX_MANIFEST_BYTES: Final = 4 * 1024 * 1024
#: The console's Vite entry (``apps/console/index.html``).
ENTRY_SOURCE: Final = "index.html"
SIDEBAR_COOKIE: Final = "pk_sidebar"
#: The kit's page after signing out (interface spec 2.3, UXA-P13).
SIGNED_OUT_PATH: Final = "/_kit/signed-out"
#: Tells the console whether it runs in the platform (``papaia``) or alone
#: (``standalone``): in the platform, name and logo are the frame's and the
#: console's own tenant branding is off (PLT-28, STU-30-A3).
PROFILE_META: Final = "papaia-studio-profile"
#: Present while the catalog names a manager with a user page: only then does the old address
#: of the page "Personen" lead somewhere, and the console links to it.
PEOPLE_META: Final = "papaia-studio-people"
#: The module the person came from, as JSON ``{"title", "url"}``: title and address are
#: the catalog's; the element is missing when there is no way back.
WAY_BACK_META: Final = "papaia-way-back"
SIDEBARS: Final = ("pinned", "collapsed")
MAX_LABEL: Final = 200
MAX_ROLE: Final = 128
MAX_ROLES: Final = 256
MAX_QUERY_FIELDS: Final = 50
#: Paths that are never a console document: gateway, API, provisioning,
#: well-known documents, the console's build output, kit files, builder MCP.
RESERVED_PREFIXES: Final = (
    "/gw/",
    "/api/",
    "/scim/",
    "/.well-known/",
    "/assets/",
    "/_kit/",
    "/builder/mcp",
)
#: Pages of a shared terminal before anybody signs in (S9): the start page names
#: the device, the enrolment page takes the one-time code of an administrator.
KIOSK_PUBLIC_PATHS: Final = frozenset({"/kiosk", "/kiosk/enrol"})
#: Where a terminal starts; every other page of a kiosk session leads there (S9).
KIOSK_HOME: Final = "/kiosk"
#: Runner pages of an app (``/a/{slug}``, ``/run/{app_id}``): what a kiosk session opens.
_KIOSK_APP_PREFIXES: Final = ("/a/", "/run/")
_ASSET = re.compile(r"assets/[A-Za-z0-9][A-Za-z0-9._-]{0,200}\.(?:js|css)")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")
# pchar of RFC 3986 without "%" (escaped by quote) and "/" (kept as separator).
_PATH_SAFE = "/!$&'()*+,;=:@~-._"
# Characters of the from grammar that stay readable in the query.
_QUERY_SAFE = ":~-"
# Single-line, without control characters (the kit's `Label` and role pattern).
_PLAIN = re.compile(r"[^\x00-\x1f\x7f]+")


class ManifestError(ValueError):
    """The console manifest is missing or does not describe a console build."""


@dataclass(frozen=True)
class ConsoleAssets:
    """Entry script and stylesheets of one console build, as absolute paths."""

    script: str
    styles: tuple[str, ...]


def _asset(value: object, suffix: str, where: str) -> str:
    if not isinstance(value, str) or not _ASSET.fullmatch(value) or not value.endswith(suffix):
        raise ManifestError(f"{where} is not a file below assets/ ending in {suffix}")
    return "/" + value


def parse_manifest(data: bytes) -> ConsoleAssets:
    """The entry of a Vite manifest (``dist/.vite/manifest.json``) of the console build.

    The stylesheets are the entry's own and those of every chunk it imports
    statically (the order Vite injects them in).
    """
    try:
        doc = json.loads(data)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ManifestError("the console manifest is not JSON") from exc
    if not isinstance(doc, dict):
        raise ManifestError("the console manifest is not an object")
    entry = doc.get(ENTRY_SOURCE)
    if not isinstance(entry, dict) or entry.get("isEntry") is not True:
        raise ManifestError(f"the console manifest has no entry {ENTRY_SOURCE!r}")
    script = _asset(entry.get("file"), ".js", "the entry file")
    styles: list[str] = []
    seen: set[str] = set()
    pending: list[str] = [ENTRY_SOURCE]
    while pending:
        key = pending.pop(0)
        if key in seen:
            continue
        seen.add(key)
        chunk = doc.get(key)
        if not isinstance(chunk, dict):
            raise ManifestError(f"the console manifest names a missing chunk {key[:80]!r}")
        css = chunk.get("css", [])
        imports = chunk.get("imports", [])
        if not isinstance(css, list) or not isinstance(imports, list):
            raise ManifestError(f"chunk {key[:80]!r} of the console manifest is malformed")
        for item in css:
            path = _asset(item, ".css", f"a stylesheet of {key[:80]!r}")
            if path not in styles:
                styles.append(path)
        pending.extend(i for i in imports if isinstance(i, str))
    return ConsoleAssets(script, tuple(styles))


def load_manifest(path: str | Path) -> ConsoleAssets:
    """Read the console manifest at ``path``; :class:`ManifestError` when unusable."""
    try:
        with Path(path).open("rb") as handle:
            data = handle.read(MAX_MANIFEST_BYTES + 1)
    except OSError as exc:
        raise ManifestError(
            f"console manifest {path} is not readable; the gateway image carries it "
            "from the console build of the same commit (PAPAIA_STUDIO_CONSOLE_MANIFEST)"
        ) from exc
    if len(data) > MAX_MANIFEST_BYTES:
        raise ManifestError(f"console manifest {path} is larger than {MAX_MANIFEST_BYTES} bytes")
    try:
        return parse_manifest(data)
    except ManifestError as exc:
        raise ManifestError(f"console manifest {path}: {exc}") from exc


# --- which requests are documents ---------------------------------------------------------


def is_document_path(path: str) -> bool:
    """Whether ``path`` may be a console page (not a reserved prefix)."""
    if not path.startswith("/") or path.startswith("//"):
        return False
    return not any(path == p.rstrip("/") or path.startswith(p) for p in RESERVED_PREFIXES)


def is_kiosk_public(path: str) -> bool:
    """Whether ``path`` is a terminal's start or enrolment page, open without a session."""
    return (path.rstrip("/") or "/") in KIOSK_PUBLIC_PATHS


def is_kiosk_page(path: str) -> bool:
    """Whether a kiosk session may open ``path``: the start page and the device's apps.

    A terminal has no catalog, search or administration (S9, the guide
    ``docs/guides/kiosk.md``); its people start apps from the tiles of the start page.
    """
    return is_kiosk_public(path) or any(
        path.startswith(prefix) and len(path) > len(prefix) for prefix in _KIOSK_APP_PREFIXES
    )


def wants_html(accept: str | None) -> bool:
    """Whether an ``Accept`` header asks for ``text/html`` with a weight above zero."""
    if not accept or len(accept) > 4096:  # noqa: PLR2004
        return False
    for item in accept.split(","):
        media, *params = (p.strip() for p in item.split(";"))
        if media.lower() != "text/html":
            continue
        refused = any(
            p.lower().replace(" ", "") in {"q=0", "q=0.0", "q=0.00", "q=0.000"} for p in params
        )
        if not refused:
            return True
    return False


def return_path(path: str, query: str, catalog: Catalog | None) -> str:
    """The same-origin address to come back to after sign-in.

    ``next`` is always dropped (the gateway never takes an address from a
    parameter); ``from`` stays only when the kit resolves it against the
    catalog (``contract/vectors/from.json``). Other parameters stay.
    """
    kept: list[tuple[str, str]] = []
    try:
        pairs = parse_qsl(query, keep_blank_values=True, max_num_fields=MAX_QUERY_FIELDS)
    except ValueError:
        pairs = []
    for name, value in pairs:
        if name == "next":
            continue
        if name == "from" and (catalog is None or resolve_from(catalog, value) is None):
            continue
        kept.append((name, value))
    target = quote(path, safe=_PATH_SAFE)
    if kept:
        target += "?" + urlencode(kept, safe=_QUERY_SAFE, quote_via=quote)
    return target


def way_back(path: str, query: str, catalog: Catalog | None, lang: str) -> Markup:
    """The element that names the module the person came from, or nothing.

    Only the parameter ``from`` decides, and only as a reference: the kit
    resolves ``<module>:<target>:<key>`` against the catalog
    (``contract/vectors/from.json``), and title and address are the catalog's.
    A missing, repeated, unknown, foreign or malformed value and a module that
    does not run give no element, no message and no redirect.
    """
    if catalog is None or not takes_way_back(path):
        return Markup("")
    try:
        pairs = parse_qsl(query, keep_blank_values=True, max_num_fields=MAX_QUERY_FIELDS)
    except ValueError:
        return Markup("")
    values = [value for name, value in pairs if name == "from"]
    if len(values) != 1:
        return Markup("")
    target = resolve_from(catalog, values[0])
    if target is None or not target.running:
        return Markup("")
    data = json.dumps({"title": target.label(lang), "url": target.url}, ensure_ascii=False)
    # html.escape writes the quotes as &quot;, as the console's contract names them.
    return Markup('<meta name="{}" content="{}">').format(
        WAY_BACK_META,
        Markup(html.escape(data, quote=True)),  # noqa: S704 - escaped in this line
    )


# --- display values -----------------------------------------------------------------------


@dataclass(frozen=True)
class Display:
    """Language, appearance and sidebar of one document."""

    lang: str
    language_setting: str
    theme: str
    sidebar: str


def display(cookie_header: str | None, accept_language: str | None, sidebar: str | None) -> Display:
    """Display values from the shared cookie ``pk_ui``, ``Accept-Language`` and ``pk_sidebar``.

    ``pk_ui`` is ``<appearance>.<locale>.<etag>`` (interface spec 3.3); an
    unreadable value counts as absent: system appearance, browser language.
    """
    shared = parse_ui_cookie(cookie_header)
    theme = shared.appearance if shared else "system"
    setting = shared.locale if shared else "browser"
    lang = setting if setting in ("de", "en") else language_from_accept(accept_language)
    return Display(lang, setting, theme, sidebar if sidebar in SIDEBARS else "pinned")


# --- the frame ----------------------------------------------------------------------------


def _label(value: object, fallback: str) -> str:
    cleaned = _CONTROL.sub(" ", str(value or "")).strip()[:MAX_LABEL].strip()
    return cleaned or fallback


def _roles(roles: Sequence[str]) -> list[str]:
    """The roles the frame may show: single-line, at most 128 characters, at most 256."""
    shown = sorted({r for r in roles if len(r) <= MAX_ROLE and _PLAIN.fullmatch(r)})
    return shown[:MAX_ROLES]


def _plain(value: Any) -> Any:
    """A catalog read by the kit (read-only mappings, tuples) as plain JSON data."""
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return value


def _own_rows(nav: Mapping[str, Any]) -> dict[str, Any]:
    """``nav`` without the rows that lead into another module."""
    groups = []
    for group in nav.get("groups", ()):
        items = [item for item in group["items"] if "module" not in item]
        if items:
            groups.append({**group, "items": items})
    return {"current": nav["current"], "groups": groups}


def own_module() -> dict[str, Any]:
    """Studio as the frame names it; the display name is the kit glossary's.

    ``version`` is Studio's own release for the last line of the sidebar (kit
    shell contract 13).
    """
    titles = load_glossary().fixed.modules[MODULE_ID]
    return {
        "id": MODULE_ID,
        "title": {"de": titles["de"], "en": titles["en"]},
        "icon": ICON,
        "version": __version__,
    }


@dataclass(frozen=True)
class PageHeader:
    """Title, breadcrumb and HTTP status of one console document (UXB-P11)."""

    title: str
    #: Pages above this one: label and own path.
    breadcrumb: tuple[tuple[str, str], ...] = ()
    status: int = 200


@dataclass(frozen=True)
class ConsoleFrame:
    """Renders console documents: the kit frame with the console bundle in ``main``."""

    assets: ConsoleAssets
    public_url: str
    #: Origin of the app host: the only source of frames (as the console's policy before).
    app_origin: str | None = None
    #: Origin of the identity provider: the frame's sign-out form ends there.
    issuer_origin: str | None = None
    installation: str = DEFAULT_INSTALLATION
    catalog: ServicesReader | None = None
    #: The console's route table (``routes.json`` of the same build); title and breadcrumb per page.
    routes: RouteTable | None = None
    #: Studio's own audit page exists (not in the papaia stack, where the manager reads audit).
    audit_page: bool = True

    def page_header(self, lang: str, match: Match | None, name: str | None = None) -> PageHeader:
        """The header of the page ``match`` names, in ``lang``.

        ``name`` is the name of the page's object, read with the person's
        rights; without it the generic title stays, and no name of an object
        the person may not read is ever shown.
        """
        generic = own_module()["title"][lang]
        if self.routes is None or match is None:
            return PageHeader(generic)
        route = match.route
        shown = _label(name, "") if name is not None else ""
        if shown and route.named_title_key is not None:
            title = self.routes.text(lang, route.named_title_key).replace("{name}", shown, 1)
        else:
            title = self.routes.text(lang, route.title_key)
        crumbs = tuple(
            (
                _label(shown if crumb.named and shown else self.routes.text(lang, crumb.key), "?"),
                match.href(crumb.href),
            )
            for crumb in route.crumbs
        )
        return PageHeader(_label(title, generic), crumbs, 404 if route.not_found else 200)

    def current_catalog(self) -> Catalog | None:
        """The catalog as last read validly; ``None`` standalone or before a valid one."""
        return self.catalog.get() if self.catalog is not None else None

    @property
    def profile(self) -> str:
        """``papaia`` with a platform catalog, else ``standalone``."""
        return "papaia" if self.catalog is not None else "standalone"

    def my_area(self) -> str | None:
        """``public_url`` of ``me`` in the catalog; ``None`` standalone or without ``me``."""
        catalog = self.current_catalog()
        me = catalog.surface("me") if catalog is not None else None
        return me.public_url if me is not None else None

    def _my_area_origin(self) -> str | None:
        parts = urlsplit(self.my_area() or "")
        if parts.scheme not in {"http", "https"} or not parts.netloc:
            return None
        return f"{parts.scheme}://{parts.netloc}"

    @property
    def platform_dir(self) -> Path | None:
        """The folder of the catalog (the logo lies next to it)."""
        return self.catalog.path.parent if self.catalog is not None else None

    def shell_input(  # noqa: PLR0913 - the parts of one page
        self,
        *,
        shown: Display,
        person: str,
        roles: Sequence[str],
        csrf: str,
        path: str,
        title: str,
        level: int = 0,
        breadcrumb: Sequence[tuple[str, str]] = (),
        nav_roles: Collection[str] | None = None,
    ) -> dict[str, Any]:
        """A ``papaia.shell-input/1`` document for one console page.

        The navigation lists the entries the person's roles (``nav_roles``
        when they differ from those shown) and qualification ``level`` pass
        (:mod:`papaia_studio_gateway.console_nav`).
        """
        catalog = self.current_catalog()
        doc: dict[str, Any] = {
            "format": INPUT_FORMAT,
            "module": own_module(),
            "catalog": _plain(catalog.data) if catalog is not None else None,
            "person": {"display_name": _label(person, "?"), "roles": _roles(roles)},
            "locale": shown.lang,
            "language_setting": shown.language_setting,
            "theme": shown.theme,
            "sidebar": shown.sidebar,
            "csrf_token": csrf,
            "page": {
                "title": title,
                **(
                    {"breadcrumb": [{"label": label, "href": href} for label, href in breadcrumb]}
                    if breadcrumb
                    else {}
                ),
            },
            # The kit adds "Übersicht" first.
            "nav": navigation(
                path=path,
                roles=roles if nav_roles is None else nav_roles,
                level=level,
                lang=shown.lang,
                catalog=catalog,
                audit_page=self.audit_page,
            ),
        }
        if catalog is None or catalog.branding is None:
            doc["branding"] = {"name": self.installation[:MAX_INSTALLATION]}
        return doc

    def content(self, nonce: str, back: Markup | None = None) -> Markup:
        """The console bundle as the content of ``main#pk-main``.

        ``back`` is the element of :func:`way_back`.
        """
        parts = [
            Markup('<link rel="stylesheet" href="{}" data-pk-console>').format(style)
            for style in self.assets.styles
        ]
        parts.append(Markup('<meta name="papaia-csp-nonce" content="{}">').format(nonce))
        parts.append(Markup('<meta name="{}" content="{}">').format(PROFILE_META, self.profile))
        if manager_link(self.current_catalog(), "users") is not None:
            parts.append(Markup('<meta name="{}" content="manager">').format(PEOPLE_META))
        if back:
            parts.append(back)
        parts.append(Markup('<script type="module" src="{}"></script>').format(self.assets.script))
        return Markup("").join(parts)

    def render(  # noqa: PLR0913 - the parts of one page
        self,
        *,
        shown: Display,
        person: str,
        roles: Sequence[str],
        csrf: str | None,
        path: str,
        nonce: str,
        title: str | None = None,
        breadcrumb: Sequence[tuple[str, str]] = (),
        content: Markup | None = None,
        level: int = 0,
        query: str = "",
        nav_roles: Collection[str] | None = None,
    ) -> str:
        """The HTML document of a console page.

        ``query`` is the request's query; only its ``from`` is read (:func:`way_back`).
        """
        page_title = title or own_module()["title"][shown.lang]
        doc = self.shell_input(
            shown=shown,
            person=person,
            roles=roles,
            # Without the session's token the frame's forms fail closed.
            csrf=csrf or secrets.token_urlsafe(32),
            path=path,
            title=page_title,
            level=level,
            breadcrumb=breadcrumb,
            nav_roles=nav_roles,
        )
        if content is None:
            back = way_back(path, query, self.current_catalog(), shown.lang)
            content = self.content(nonce, back)
        return self.render_input(doc, content)

    def render_input(self, doc: dict[str, Any], content: Markup) -> str:
        """A checked ``papaia.shell-input/1`` document rendered with ``content`` in ``main``."""
        try:
            checked = parse_shell_input(doc)
        except ShellInputError as exc:
            if doc.get("catalog") is None:
                raise
            # A catalog the frame refuses is left out, never half used.
            _LOG.warning("shell input refused with the catalog: %s", "; ".join(exc.problems[:5]))
            checked = parse_shell_input(
                {
                    **doc,
                    "catalog": None,
                    "branding": {"name": self.installation[:MAX_INSTALLATION]},
                    # Rows into other modules come from the catalog and leave with it.
                    "nav": _own_rows(doc["nav"]),
                }
            )
        return render_shell(checked, content)

    def render_public(self, *, lang: str, theme: str, nonce: str) -> str:
        """A console page of a shared terminal: the console bundle without the frame.

        The frame names a person and their areas, with the navigation into the
        whole console and the other modules. A shared terminal has nobody yet
        (:data:`KIOSK_PUBLIC_PATHS`), or a kiosk session that may open only the
        start page and the device's apps (:func:`is_kiosk_page`). The page draws
        its own heading.
        """
        appearance = Markup(' data-theme="{}"').format(theme) if theme != "system" else Markup("")
        return str(
            Markup(
                '<!doctype html>\n<html lang="{}"{}>\n<head>\n<meta charset="utf-8">\n'
                '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
                '<meta name="color-scheme" content="light dark">\n'
                '<meta name="papaia-kit" content="{}">\n'
                '<link rel="icon" type="image/svg+xml" href="/favicon.svg">\n'
                '<link rel="stylesheet" href="/_kit/{}/css/papaia-kit.css">\n'
                "<title>{}</title>\n</head>\n<body>\n"
                '<main id="pk-main" tabindex="-1">{}</main>\n</body>\n</html>\n'
            ).format(
                lang,
                appearance,
                KIT_VERSION,
                KIT_VERSION,
                self.installation[:MAX_INSTALLATION],
                self.content(nonce),
            )
        )

    def policy(self, nonce: str) -> str:
        """Content security policy of a console document.

        ``script-src`` names the entry script by path, the build's chunk
        folder (lazy routes, hashed names of the same build) and the kit's
        frame script; nothing inline.
        """
        base = self.public_url.rstrip("/")
        frames = self.app_origin or "'none'"
        # Signing out ends at the issuer; language and appearance end in My area, on
        # its own host. The browser checks the target of the redirect as well.
        targets = dict.fromkeys(filter(None, (self.issuer_origin, self._my_area_origin())))
        forms = " ".join(("'self'", *targets))
        scripts = " ".join(
            (base + self.assets.script, base + "/assets/", f"{base}/_kit/{KIT_VERSION}/js/shell.js")
        )
        return (
            f"default-src 'none'; script-src {scripts}; "
            f"style-src 'self' 'nonce-{nonce}'; img-src 'self' data:; font-src 'self'; "
            f"connect-src 'self'; frame-src {frames}; child-src {frames}; form-action {forms}; "
            "frame-ancestors 'none'; base-uri 'none'; object-src 'none'; worker-src 'self'; "
            "manifest-src 'self'"
        )
