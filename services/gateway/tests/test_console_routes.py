"""Page title, heading and breadcrumb of console documents from the route table (UXB-P11, S-24)."""

from __future__ import annotations

import copy
import html
import json
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from gateway_testkit import FakeControlPlane, Harness, build_harness, default_identity
from test_console_frame import HTML, MANIFEST, _frame, _settings_env

from papaia_studio_core.qualification import QualificationLevel
from papaia_studio_gateway.bootstrap import console_frame
from papaia_studio_gateway.config import ConfigError, load_settings
from papaia_studio_gateway.console_routes import (
    RoutesError,
    RouteTable,
    load_routes,
    parse_routes,
)

FIXTURE = Path(__file__).parent / "fixtures" / "console-routes.json"
ROUTES_DOC: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
INSTALLATION = "Musterfirma Studio"
#: Object ids as the console paths name them (canonical UUIDs, S-25).
APP = "3f6c1d2e-8a4b-4c5d-9e6f-1a2b3c4d5e6f"
FOREIGN = "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d"
#: A person with the right to build (Q1): the pages of "Meine Apps" open for them.
PERSON = default_identity(roles=frozenset({"employee"}), qualification=QualificationLevel.Q1)


def _table(doc: dict[str, Any] | None = None) -> RouteTable:
    return parse_routes(json.dumps(doc or ROUTES_DOC).encode())


@pytest.fixture
async def routed(control_plane: FakeControlPlane) -> AsyncIterator[Harness]:
    h = build_harness(control_plane, console=_frame(routes=_table()))
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


def _header(text: str) -> tuple[str, str, list[tuple[str, str]]]:
    """``<title>``, the frame's ``h1`` and its breadcrumb (label, href) of a document."""
    title = re.search(r"<title>(.*?)</title>", text, re.S)
    h1 = re.findall(r"<h1>(.*?)</h1>", text, re.S)
    assert title is not None and len(h1) == 1
    nav = re.search(r'<nav class="pk-breadcrumb"[^>]*>(.*?)</nav>', text, re.S)
    crumbs = (
        [
            (html.unescape(label), html.unescape(href))
            for href, label in re.findall(r'<a href="([^"]*)">(.*?)</a>', nav.group(1))
        ]
        if nav
        else []
    )
    return html.unescape(title.group(1)), html.unescape(h1[0]), crumbs


# --- the table ------------------------------------------------------------------------------


def test_routes_match_as_the_console_router_does() -> None:
    table = _table()

    def pattern(path: str) -> str:
        found = table.match(path)
        assert found is not None
        return found.route.pattern

    assert pattern("/") == "/"
    assert pattern("/catalog") == "/catalog"
    assert pattern("/Catalog/") == "/catalog"
    # A static segment wins over a parameter, a parameter over the splat.
    assert pattern("/apps/new") == "/apps/new"
    assert pattern(f"/apps/{APP}") == "/apps/:appId"
    assert pattern("/a/purchase-requests/orders/7") == "/a/:slug/*"
    assert pattern(f"/apps/{APP}/unknown") == "/*"
    assert pattern("/nothing-here") == "/*"
    found = table.match(f"/apps/{APP}")
    assert found is not None
    assert found.object_id() == APP
    assert found.href("/apps/:appId") == f"/apps/{APP}"
    odd = table.match("/apps/a%2Fb c")
    assert odd is not None and odd.href("/apps/:appId") == "/apps/a%252Fb%20c"
    assert odd.object_id() is None  # not an id: the title stays generic


def _broken(change: Any) -> dict[str, Any]:
    doc = copy.deepcopy(ROUTES_DOC)
    change(doc)
    return doc


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda d: d.update(extra=1), "extra"),
        (lambda d: d.update(format="papaia-studio.console-routes/2"), "format"),
        (lambda d: d["routes"][2].update(owner="x"), "owner"),
        (lambda d: d["routes"][2].update(pattern="//evil"), "not a console path"),
        (lambda d: d["routes"][2].update(pattern="https://evil.example/x"), "not a console path"),
        (lambda d: d["routes"][2].update(title_key="a b"), "title_key"),
        (lambda d: d["routes"][4]["breadcrumb_keys"][0].update(href="https://evil.example"), "own"),
        (lambda d: d["routes"][4]["breadcrumb_keys"][0].update(href="/x/:other"), "own"),
        (lambda d: d["routes"][6]["object"].update(param="other"), "object parameter"),
        (lambda d: d["routes"][6]["object"].update(kind="review"), "kind"),
        (lambda d: d["routes"].pop(), "catch-all"),
        (lambda d: d["routes"].append(copy.deepcopy(d["routes"][2])), "twice"),
        (lambda d: d["messages"]["en"].pop("newApp.title"), "no en text for 'newApp.title'"),
        (lambda d: d["messages"]["de"].update({"newApp.title": "Neue\nApp"}), "single-line"),
        (lambda d: d["messages"]["de"].update({"routes.appNamed": "App"}), "{name}"),
        (lambda d: d["messages"].update(fr={}), "exactly de and en"),
    ],
)
def test_a_route_table_that_does_not_describe_the_console_is_refused(
    change: Any, problem: str
) -> None:
    with pytest.raises(RoutesError, match=re.escape(problem)):
        parse_routes(json.dumps(_broken(change)).encode())


def test_unreadable_or_oversized_route_tables_are_refused(tmp_path: Path) -> None:
    with pytest.raises(RoutesError, match="PAPAIA_STUDIO_CONSOLE_ROUTES"):
        load_routes(tmp_path / "missing.json")
    big = tmp_path / "big.json"
    big.write_bytes(b" " * (1024 * 1024 + 1))
    with pytest.raises(RoutesError, match="larger"):
        load_routes(big)
    with pytest.raises(RoutesError, match="not JSON"):
        parse_routes(b"{")


def test_without_route_table_the_gateway_does_not_start(tmp_path: Path) -> None:
    manifest = tmp_path / "console-manifest.json"
    manifest.write_text(json.dumps(MANIFEST), encoding="utf-8")
    env = _settings_env(manifest, PAPAIA_STUDIO_CONSOLE_ROUTES=str(tmp_path / "none.json"))
    with pytest.raises(ConfigError, match="start refused: console route table"):
        console_frame(load_settings(env))
    routes = tmp_path / "console-routes.json"
    routes.write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    frame = console_frame(
        load_settings(_settings_env(manifest, PAPAIA_STUDIO_CONSOLE_ROUTES=str(routes)))
    )
    assert frame.routes is not None and frame.routes.match("/catalog") is not None


# --- the first byte -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("lang", "path", "page", "crumbs"),
    [
        ("de", "/catalog", "App-Katalog", []),
        ("en", "/catalog", "App catalog", []),
        ("de", "/apps/new", "Neue App", [("Meine Apps", "/apps")]),
        ("en", "/apps/new", "New app", [("My apps", "/apps")]),
        ("de", f"/apps/{APP}", "Einkaufsanträge", [("Meine Apps", "/apps")]),
        ("en", f"/apps/{APP}", "Einkaufsanträge", [("My apps", "/apps")]),
    ],
)
async def test_first_byte_carries_heading_title_and_breadcrumb(  # noqa: PLR0917 - parameters
    routed: Harness,
    control_plane: FakeControlPlane,
    lang: str,
    path: str,
    page: str,
    crumbs: list[tuple[str, str]],
) -> None:
    control_plane.app_names[APP] = "Einkaufsanträge"
    await routed.login(PERSON)
    routed.client.cookies.set("pk_ui", f"light.{lang}.etag-1", domain="tools.example.com")
    response = await routed.client.get(path, headers=HTML)
    assert response.status_code == 200
    assert _header(response.text) == (f"{page} – Studio – {INSTALLATION}", page, crumbs)


async def test_the_name_of_an_app_is_read_with_the_persons_rights(
    routed: Harness, control_plane: FakeControlPlane
) -> None:
    control_plane.app_names[APP] = "Einkaufsanträge"
    await routed.login(PERSON)
    response = await routed.client.get(f"/build/{APP}", headers=HTML)
    assert _header(response.text) == (
        f"Einkaufsanträge bearbeiten – Studio – {INSTALLATION}",
        "Einkaufsanträge bearbeiten",
        [("Meine Apps", "/apps"), ("Einkaufsanträge", f"/apps/{APP}")],
    )
    asked = [r for r in control_plane.proxied if r.url.path == f"/api/v1/apps/{APP}"]
    assert len(asked) == 1
    # The control plane checks the session's principal, as for every console API call.
    assert asked[0].headers["x-papaia-studio-principal"]


async def test_an_app_page_reads_the_app_once_for_access_and_name(
    routed: Harness, control_plane: FakeControlPlane
) -> None:
    control_plane.app_names[APP] = "Einkaufsanträge"
    await routed.login(PERSON)
    response = await routed.client.get(f"/apps/{APP}", headers=HTML)
    assert _header(response.text)[1] == "Einkaufsanträge"
    asked = [r for r in control_plane.proxied if r.url.path == f"/api/v1/apps/{APP}"]
    assert len(asked) == 1


async def test_a_forbidden_app_shows_no_name(
    routed: Harness, control_plane: FakeControlPlane
) -> None:
    control_plane.app_names[FOREIGN] = "Geheimprojekt"
    control_plane.foreign_apps.add(FOREIGN)
    await routed.login(PERSON)
    for path in (f"/apps/{FOREIGN}", f"/build/{FOREIGN}"):
        response = await routed.client.get(path, headers=HTML)
        # Another's app and a missing one look alike (forbidden_or_not_found, S-25).
        assert response.status_code == 403
        title, heading, crumbs = _header(response.text)
        assert heading == "Nicht gefunden oder nicht erlaubt"
        assert "Geheimprojekt" not in response.text
        assert "Geheimprojekt" not in title and crumbs == []


async def test_an_app_without_a_name_keeps_the_generic_title(
    routed: Harness, control_plane: FakeControlPlane
) -> None:
    # The control plane shows the app (200) but names nothing usable: the title stays generic.
    await routed.login(PERSON)
    response = await routed.client.get(f"/build/{APP}", headers=HTML)
    assert response.status_code == 200
    assert _header(response.text) == (
        f"App bearbeiten – Studio – {INSTALLATION}",
        "App bearbeiten",
        [("Meine Apps", "/apps"), ("App", f"/apps/{APP}")],
    )


async def test_a_failing_control_plane_leaves_the_title_generic(
    routed: Harness, control_plane: FakeControlPlane
) -> None:
    control_plane.app_names[APP] = "Einkaufsanträge"
    await routed.login(PERSON)
    control_plane.fail = True
    response = await routed.client.get(f"/apps/{APP}", headers=HTML)
    assert _header(response.text)[1] == "App"


async def test_an_app_name_is_text_never_markup(
    routed: Harness, control_plane: FakeControlPlane
) -> None:
    control_plane.app_names[APP] = '<img src=x onerror="alert(1)">\nzwei'
    await routed.login(PERSON)
    response = await routed.client.get(f"/apps/{APP}", headers=HTML)
    assert "<img src=x" not in response.text
    assert _header(response.text)[1] == '<img src=x onerror="alert(1)"> zwei'


async def test_an_unknown_route_is_the_not_found_state_in_the_frame(routed: Harness) -> None:
    await routed.login(PERSON)
    response = await routed.client.get("/does-not-exist", headers=HTML)
    assert response.status_code == 404
    assert '<main id="pk-main"' in response.text
    assert _header(response.text)[1] == "Nicht gefunden oder nicht erlaubt"
    head = await routed.client.head("/does-not-exist", headers=HTML)
    assert head.status_code == 404


@pytest.mark.parametrize("path", ["/build/catalog", "/Build/Catalog", "/build/catalog/"])
async def test_the_ready_made_apps_page_loads_directly_for_a_builder(
    routed: Harness, control_plane: FakeControlPlane, path: str
) -> None:
    """A reload of "Fertige Apps" is its own page, never the builder of a draft "catalog"."""
    await routed.login(PERSON)
    response = await routed.client.get(path, headers=HTML)
    assert response.status_code == 200, response.text[:300]
    assert _header(response.text)[1] == "Fertige Apps"
    # Nobody is asked about an app or draft called "catalog".
    assert not [p for p in control_plane.seen_paths if "catalog" in p and "/apps/" in p]
    head = await routed.client.head(path, headers=HTML)
    assert head.status_code == 200


async def test_the_ready_made_apps_page_needs_the_build_level(routed: Harness) -> None:
    await routed.login(default_identity(roles=frozenset({"employee"}), qualification=None))
    response = await routed.client.get("/build/catalog", headers=HTML)
    assert response.status_code == 403
