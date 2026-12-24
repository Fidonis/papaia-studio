"""``papaia-studio-doctor``: the add-on action ``doctor`` of papaia Studio.

``papaia-ctl addon run papaia-studio doctor`` runs it in the stack.

Three kinds of checks:

``studio_console_manifest`` (ADR-0084): the gateway image carries the Vite
manifest of the console build of the same commit and names the console's entry
script by it. The doctor asks the console upstream
(``PAPAIA_STUDIO_DOCTOR_CONSOLE_ORIGIN``, default
``http://papaia-studio-console:8080``) for ``HEAD /assets/<entry>``; any answer
but ``200`` means the two images come from different builds (``fail``), an
unreachable console is ``warn``.

``studio_app_domain`` (modul-studio S-08 Nr. 7, security §4.1 (1), STU-25-A8):

- the operating mode comes from the same settings the console and the gateway
  use: the Studio URL, the optional app origin and the core's second domain
  for apps (``INGRESS_APP_DOMAIN``), i.e. the ``apps`` host of the catalog;
- without a second domain the doctor reads the cookies the platform hosts set
  for an anonymous browser: the Studio sign-in and every hop of its redirect
  to the identity provider, and every surface (``ui[].public_url``) of the
  platform catalog the core renders, with their redirects (the edge's sign-in
  proxy). A cookie whose ``Domain`` covers app hosts makes the check ``fail``.

``studio_flow``, ``studio_data`` and ``studio_task_source`` (ADR-0091): how
Studio's links to the other modules stand. Only the gateway is on their
networks, so the doctor asks it (:data:`GATEWAY_STATE`, on the add-on's app
network). A module that is not installed, stopped or switched off is no fault
and reads ``ok``; an installed one that does not answer or refuses is ``warn``.

Requests of ``studio_app_domain`` go to the edge proxy (``PAPAIA_STUDIO_DOCTOR_EDGE_ORIGIN``, e.g.
``https://nginx-proxy-manager:443``) with the public host name as ``Host``
and TLS server name, so the add-on's internal network suffices. Nothing is
signed in, no cookie or credential is sent, nothing is written. Redirects are
followed on ``https`` only, at most :data:`MAX_HOPS` times.

Exit codes: ``0`` for ``ok`` and ``warn``, ``1`` for ``fail``, ``2`` for a
usage error.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final
from urllib.parse import urljoin, urlsplit

import httpx
from papaia_kit import catalog as kit

from papaia_studio_core.app_domain import (
    CHECK_NAME,
    CheckResult,
    CheckStatus,
    ObservedCookie,
    check_app_domain,
)
from papaia_studio_core.app_origin import (
    AppOriginError,
    OriginMode,
    derive_app_origin,
    origin_mode,
)
from papaia_studio_core.backchannel import BackchannelError, parse_origin
from papaia_studio_gateway.console_frame import DEFAULT_MANIFEST, ManifestError, load_manifest

__all__ = [
    "CONSOLE_CHECK",
    "MAX_HOPS",
    "Check",
    "EdgeTransport",
    "LINK_CHECKS",
    "main",
    "studio_app_domain",
    "studio_console_manifest",
    "studio_links",
]

#: The result type of a check (alias of the core's result).
Check = CheckResult

MAX_HOPS: Final = 5
CATALOG_FILE: Final = Path("/run/papaia/platform/services.json")
SIGN_IN_PATH: Final = "/gw/v1/auth/login"
_EDGE_ENV: Final = "PAPAIA_STUDIO_DOCTOR_EDGE_ORIGIN"
CONSOLE_CHECK: Final = "studio_console_manifest"
_CONSOLE_ENV: Final = "PAPAIA_STUDIO_DOCTOR_CONSOLE_ORIGIN"
_CONSOLE_DEFAULT: Final = "http://papaia-studio-console:8080"
_MANIFEST_ENV: Final = "PAPAIA_STUDIO_CONSOLE_MANIFEST"
_CONSOLE_HINT: Final = (
    "Gateway- und Konsolen-Abbild aus demselben Build (gleiche Version) einsetzen."
)
#: Check name -> field of the gateway's answer.
LINK_CHECKS: Final[Mapping[str, str]] = {
    "studio_flow": "flow",
    "studio_data": "data",
    "studio_task_source": "task_source",
}
GATEWAY_STATE: Final = "http://papaia-studio-gateway:8080/suitez"
_LINK_NAMES: Final = {"flow": "Flow", "data": "Data", "task_source": "Aufgabenquelle"}
#: State -> (warning, text, hint); every other answer counts as unreadable.
_LINK_TEXTS: Final[Mapping[str, tuple[bool, str, str | None]]] = {
    "reachable": (False, "erreichbar", None),
    "off": (False, "ausgeschaltet", None),
    "absent": (False, "nicht verbunden (nicht installiert)", None),
    "stopped": (False, "nicht verbunden (installiert, aber gestoppt)", None),
    "unreachable": (
        True,
        "nicht verbunden (installiert, keine Antwort)",
        "Das Modul starten, danach Studio neu starten: papaia-ctl addon start papaia-studio. "
        "Mit Flow 0.1 kommt keine Verbindung zustande; nötig ist Flow 0.2. "
        "Für Data gibt es noch keinen Netzweg von Studio; das ist kein Fehler der Einrichtung.",
    ),
    "insecure": (
        True,
        "nicht verbunden (Adresse ohne TLS)",
        "Im Profil kritis sendet Studio kein Token einer Person an eine Adresse ohne https. "
        "Das Modul muss im Plattformkatalog mit https stehen.",
    ),
    "refused": (
        True,
        "abgelehnt (das Modul oder die Anmeldung lässt Studio nicht zu)",
        "Die Paarung papaia-studio-gateway mit dem Modul bestätigen: "
        "papaia-ctl pairing approve (README, Abschnitt Pairings).",
    ),
}
_TIMEOUT: Final = httpx.Timeout(10.0)
ALL_CHECKS: Final = (CHECK_NAME, CONSOLE_CHECK, *LINK_CHECKS)
_REDIRECTS: Final = frozenset({301, 302, 303, 307, 308})
_MAX_TARGETS: Final = 64
_MAX_URL: Final = 2048


class EdgeTransport(httpx.AsyncBaseTransport):
    """Connects every request to the edge origin; ``Host`` and TLS name stay public."""

    def __init__(
        self, edge_origin: str | None, inner: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._edge = httpx.URL(edge_origin) if edge_origin else None
        self._inner = inner or httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        """Rewrite the connection target; the ``Host`` header was set from the public URL."""
        if self._edge is not None:
            request.extensions = {**request.extensions, "sni_hostname": request.url.host}
            request.url = request.url.copy_with(
                scheme=self._edge.scheme, host=self._edge.host, port=self._edge.port
            )
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        """Close the wrapped transport."""
        await self._inner.aclose()


def _https(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "https" and bool(parts.hostname) and len(url) <= _MAX_URL


def _on_app_host(url: str, app_host: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return host == app_host or host.endswith("." + app_host)


def _surfaces(path: Path | None) -> tuple[list[str], str | None]:
    """Public URLs of the catalog surfaces, and a problem if the catalog is unusable."""
    if path is None:
        return [], None
    try:
        with path.open("rb") as handle:
            data = handle.read(kit.MAX_BYTES + 1)
        if len(data) > kit.MAX_BYTES:
            return [], f"{path} ist größer als {kit.MAX_BYTES} Bytes"
        catalog = kit.parse_services(data)
    except FileNotFoundError:
        return [], None
    except OSError:
        return [], f"{path} ist nicht lesbar"
    except kit.CatalogError:
        return [], f"{path} ist ungültig"
    return [s.public_url for s in catalog.surfaces if _https(s.public_url)], None


async def _read_cookies(
    client: httpx.AsyncClient, url: str, observed: list[ObservedCookie], unreachable: list[str]
) -> None:
    """GET ``url`` and its https redirects; collect every ``Set-Cookie`` per host."""
    for _hop in range(MAX_HOPS + 1):
        host = urlsplit(url).hostname or ""
        try:
            response = await client.get(url, timeout=_TIMEOUT, follow_redirects=False)
        except httpx.HTTPError:
            unreachable.append(host)
            return
        observed.extend(
            ObservedCookie(host=host, header=value)
            for value in response.headers.get_list("set-cookie")
        )
        location = response.headers.get("location")
        if response.status_code not in _REDIRECTS or not location:
            return
        url = urljoin(url, location)
        if not _https(url):
            return


async def studio_app_domain(
    env: Mapping[str, str], *, catalog_path: Path | None, client: httpx.AsyncClient
) -> CheckResult:
    """Run ``studio_app_domain`` with the settings in ``env``."""
    public = env.get("PAPAIA_STUDIO_PUBLIC_URL", "").removesuffix("/")
    try:
        app_origin = derive_app_origin(
            public,
            env.get("PAPAIA_STUDIO_USERCONTENT_URL") or None,
            env.get("PAPAIA_STUDIO_CORE_APP_DOMAIN") or None,
        )
    except AppOriginError as exc:
        return check_app_domain(public, None, [], problem=str(exc))
    if origin_mode(public, app_origin) is OriginMode.TWO_ORIGINS:
        # A cookie of the platform's site cannot cover another site.
        return check_app_domain(public, app_origin, [])

    surfaces, catalog_problem = _surfaces(catalog_path)
    app_host = (urlsplit(app_origin).hostname or "").lower()
    # The app host itself is not a platform host; it never sets cookies.
    targets = [
        target
        for target in dict.fromkeys([public + SIGN_IN_PATH, *surfaces])
        if not _on_app_host(target, app_host)
    ][:_MAX_TARGETS]
    observed: list[ObservedCookie] = []
    unreachable: list[str] = []
    for target in targets:
        await _read_cookies(client, target, observed, unreachable)
    result = check_app_domain(public, app_origin, observed, unreachable=unreachable)
    if catalog_problem is not None and result.status is not CheckStatus.FAIL:
        return CheckResult(
            result.name,
            CheckStatus.WARN,
            f"{result.message} Katalog nicht gelesen: {catalog_problem}.",
            result.hint,
        )
    return result


async def studio_console_manifest(
    manifest: Path, *, console_origin: str, client: httpx.AsyncClient
) -> CheckResult:
    """Whether the console upstream serves the entry the gateway's manifest names."""
    try:
        entry = load_manifest(manifest).script
    except ManifestError as exc:
        return CheckResult(
            CONSOLE_CHECK, CheckStatus.FAIL, f"Konsolen-Manifest unbrauchbar: {exc}", _CONSOLE_HINT
        )
    url = console_origin.rstrip("/") + entry
    try:
        response = await client.head(url, timeout=_TIMEOUT, follow_redirects=False)
    except httpx.HTTPError:
        return CheckResult(
            CONSOLE_CHECK,
            CheckStatus.WARN,
            f"Konsole unter {console_origin} nicht erreichbar; Einstieg {entry} nicht geprüft.",
            None,
        )
    if response.status_code != 200:  # noqa: PLR2004
        return CheckResult(
            CONSOLE_CHECK,
            CheckStatus.FAIL,
            f"Die Konsole liefert {entry} nicht aus (HTTP {response.status_code}): "
            "Gateway und Konsole stammen aus verschiedenen Builds.",
            _CONSOLE_HINT,
        )
    return CheckResult(
        CONSOLE_CHECK, CheckStatus.OK, f"Die Konsole liefert den Einstieg {entry} aus.", None
    )


async def studio_links(client: httpx.AsyncClient, *, checks: Sequence[str]) -> list[CheckResult]:
    """One line per link in ``checks``, from the gateway's own view of its neighbours."""
    states: object = None
    try:
        response = await client.get(GATEWAY_STATE, timeout=_TIMEOUT, follow_redirects=False)
        states = response.json() if response.status_code == 200 else None  # noqa: PLR2004
    except (httpx.HTTPError, ValueError):
        states = None
    results = []
    for check in checks:
        field = LINK_CHECKS[check]
        state = states.get(field) if isinstance(states, dict) else None
        found = _LINK_TEXTS.get(state) if isinstance(state, str) else None
        warning, text, hint = found or (
            True,
            "unbekannt (das Gateway antwortet nicht)",
            "Studio starten: papaia-ctl addon start papaia-studio.",
        )
        status = CheckStatus.WARN if warning else CheckStatus.OK
        results.append(CheckResult(check, status, f"{_LINK_NAMES[field]}: {text}.", hint))
    return results


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="papaia-studio-doctor",
        description="Read-only checks of the papaia Studio add-on.",
    )
    parser.add_argument(
        "checks", nargs="*", help=f"checks to run (default: all): {', '.join(ALL_CHECKS)}"
    )
    parser.add_argument("--json", action="store_true", help="print one JSON document")
    parser.add_argument(
        "--catalog", type=Path, default=CATALOG_FILE, help="the core's platform catalog"
    )
    return parser


async def _run(
    env: Mapping[str, str], edge: str | None, catalog: Path, checks: Sequence[str]
) -> list[CheckResult]:
    results: list[CheckResult] = []
    if CHECK_NAME in checks:
        async with httpx.AsyncClient(
            transport=EdgeTransport(edge), follow_redirects=False
        ) as client:
            results.append(await studio_app_domain(env, catalog_path=catalog, client=client))
    if CONSOLE_CHECK in checks:
        async with httpx.AsyncClient(follow_redirects=False) as client:
            results.append(
                await studio_console_manifest(
                    Path(env.get(_MANIFEST_ENV) or DEFAULT_MANIFEST),
                    console_origin=env.get(_CONSOLE_ENV) or _CONSOLE_DEFAULT,
                    client=client,
                )
            )
    links = [name for name in checks if name in LINK_CHECKS]
    if links:
        async with httpx.AsyncClient(follow_redirects=False) as client:
            results.extend(await studio_links(client, checks=links))
    return results


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    """Entry point of ``papaia-studio-doctor``."""
    environ = os.environ if env is None else env
    args = _parser().parse_args(argv)
    unknown = [name for name in args.checks if name not in ALL_CHECKS]
    if unknown:
        print(
            f"papaia-studio-doctor: unknown check {unknown[0]!r}; "
            f"available: {', '.join(ALL_CHECKS)}",
            file=sys.stderr,
        )
        return 2
    edge = environ.get(_EDGE_ENV) or None
    if edge is not None:
        try:
            edge = parse_origin(edge, name=_EDGE_ENV)
        except BackchannelError as exc:
            print(f"papaia-studio-doctor: {exc}", file=sys.stderr)
            return 2
    selected = args.checks or list(ALL_CHECKS)
    results = asyncio.run(_run(environ, edge, args.catalog, selected))
    if args.json:
        print(json.dumps([result.to_dict() for result in results], ensure_ascii=False))
    else:
        for result in results:
            print(f"{result.name}: {result.status.value} - {result.message}")
            if result.hint:
                print(f"  {result.hint}")
    return 1 if any(result.status is CheckStatus.FAIL for result in results) else 0


if __name__ == "__main__":  # pragma: no cover - module entry
    sys.exit(main())
