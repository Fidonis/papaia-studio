"""Navigation of the console in the frame (S-24 Nr. 3, STU-30, PLT-77, RE-78)."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import papaia_kit
import pytest
from gateway_testkit import FakeControlPlane, Harness, build_harness, default_identity
from papaia_kit.catalog import ServicesReader, content_hash, parse_services
from papaia_kit.ui.words import NAV_MAX_CHARS, find_replaced
from test_console_frame import HTML, _frame

from papaia_studio_core.qualification import QualificationLevel
from papaia_studio_gateway.claims import Identity
from papaia_studio_gateway.console_nav import (
    NAV_TEXTS,
    PAGES,
    manager_link,
    navigation,
    page_allowed,
)
from papaia_studio_gateway.console_paths import object_of

KIT = Path(papaia_kit.__file__).parent / "_data" / "contract"
MANAGER_URL = "https://manager.example.test"


@dataclass(frozen=True)
class Persona:
    roles: frozenset[str]
    level: QualificationLevel


USER = Persona(frozenset({"employee"}), QualificationLevel.Q1)
REVIEWER = Persona(frozenset({"employee", "team_reviewer"}), QualificationLevel.Q1)
ADMIN = Persona(frozenset({"employee", "platform_admin"}), QualificationLevel.Q1)

MAIN = ["Suchen", "App-Katalog", "Meine Apps", "Neue App", "Meine Aufgaben"]
ADMINISTRATION = [
    "Not-Aus",
    "Anbindungen freischalten",
    "Werkzeugänderungen",
    "Freigaben",
    "Richtlinien",
    "Freigabestufen",
    "Rollen-Zuordnung",
    "Einrichtung",
    "Einstellungen",
]
OPERATIONS = [
    "Verwaltungsübersicht",
    "App-Inventar",
    "Datenwege",
    "Zugriffssimulator",
    "Kiosk-Geräte",
]
#: S-24 Nr. 3 per role: group -> entries, in order.
EXPECTED: dict[str, list[tuple[str, list[str]]]] = {
    "user": [("Apps", MAIN)],
    "reviewer": [("Apps", MAIN), ("Prüfen", ["Prüfen"])],
    "admin": [
        ("Apps", MAIN),
        ("Prüfen", ["Datenschutz"]),
        ("Verwaltung", [*ADMINISTRATION, "Rollen vergeben", "Audit-Log"]),
        ("Betrieb", OPERATIONS),
    ],
}
PERSONAS = {"user": USER, "reviewer": REVIEWER, "admin": ADMIN}


def _catalog(*, manager: bool = True, targets: bool = True) -> dict[str, Any]:
    doc = json.loads((KIT / "shell" / "inputs" / "rs-anna-de-light.json").read_text("utf-8"))
    catalog: dict[str, Any] = copy.deepcopy(doc["catalog"])
    if not manager:
        catalog["services"] = [s for s in catalog["services"] if s["id"] != "manager"]
    elif targets:
        for service in catalog["services"]:
            if service["id"] == "manager":
                service["ui"][0]["targets"] = {
                    "users": {"pattern": "/users"},
                    "audit": {"pattern": "/audit"},
                }
                service["content_hash"] = content_hash(service)
    return catalog


def _identity(persona: Persona) -> Identity:
    return default_identity(roles=persona.roles, qualification=persona.level)


def _harness(
    control_plane: FakeControlPlane, tmp_path: Path, catalog: dict[str, Any] | None
) -> Harness:
    reader = None
    if catalog is not None:
        folder = tmp_path / "platform"
        folder.mkdir(parents=True)
        (folder / "services.json").write_text(json.dumps(catalog), encoding="utf-8")
        reader = ServicesReader(folder / "services.json")
    return build_harness(control_plane, console=_frame(catalog=reader))


@pytest.fixture
async def platform(control_plane: FakeControlPlane, tmp_path: Path) -> AsyncIterator[Harness]:
    h = _harness(control_plane, tmp_path, _catalog())
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


@pytest.fixture
async def standalone(control_plane: FakeControlPlane, tmp_path: Path) -> AsyncIterator[Harness]:
    h = _harness(control_plane, tmp_path, None)
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


def _groups(html: str) -> list[tuple[str, list[str]]]:
    """Groups and row labels of the frame's navigation (without the kit's "Übersicht")."""
    nav = re.search(r'<nav class="pk-nav" data-pk-zone="nav".*?</nav>', html, re.S)
    assert nav is not None
    groups: list[tuple[str, list[str]]] = []
    for part in re.split(r'<h2 id="pk-nav-g\d+" class="pk-nav-group">', nav.group(0))[1:]:
        title = part.split("</h2>", 1)[0]
        labels = re.findall(r'<span class="pk-label">([^<]+)', part)
        groups.append((title, [label.strip() for label in labels]))
    return groups


def _rows(html: str) -> dict[str, str]:
    """Label -> href of every navigation row."""
    nav = re.search(r'<nav class="pk-nav" data-pk-zone="nav".*?</nav>', html, re.S)
    assert nav is not None
    rows = re.findall(r'<a href="([^"]+)"[^>]*>(.*?)</a>', nav.group(0), re.S)
    found: dict[str, str] = {}
    for href, inner in rows:
        label = re.search(r'<span class="pk-label">([^<]+)', inner)
        assert label is not None
        found[label.group(1).strip()] = href
    return found


def _own_paths() -> list[str]:
    """Own addresses of the entries; an entry that prefers the manager's page is left out."""
    return [p.path for p in PAGES if p.path is not None and p.target is None]


# --- navigation per role ----------------------------------------------------------------------


@pytest.mark.parametrize("persona", sorted(PERSONAS))
async def test_navigation_lists_exactly_the_entries_of_the_role(
    platform: Harness, persona: str
) -> None:
    await platform.login(_identity(PERSONAS[persona]))
    response = await platform.client.get("/catalog", headers=HTML)
    assert response.status_code == 200
    assert _groups(response.text) == EXPECTED[persona]
    # Übersicht comes first, from the kit.
    nav = response.text.split('data-pk-zone="nav"', 1)[1]
    assert nav.index(">Übersicht<") < nav.index(">Suchen<")


@pytest.mark.parametrize("persona", sorted(PERSONAS))
async def test_every_hidden_entry_is_refused_by_the_gateway(
    platform: Harness, persona: str
) -> None:
    await platform.login(_identity(PERSONAS[persona]))
    shown = set(_rows((await platform.client.get("/catalog", headers=HTML)).text).values())
    for path in _own_paths():
        response = await platform.client.get(path, headers=HTML)
        if path in shown:
            assert response.status_code == 200, path
            assert "/assets/index-Bx1.js" in response.text
        else:
            assert response.status_code == 403, path
            # The kit's state without the console bundle: nothing of the page loads.
            assert "Nicht gefunden oder nicht erlaubt" in response.text
            assert "/assets/index-Bx1.js" not in response.text
            assert 'data-pk-state="not_found"' in response.text
        # Pages below an entry follow its rule; an object address below an
        # entry (``/tasks/x``) is also checked with the object's owner.
        below = await platform.client.get(f"{path}/x", headers=HTML)
        if object_of(f"{path}/x") is None:
            assert below.status_code == response.status_code, path
        else:
            assert below.status_code == 403, path


async def test_a_q0_person_sees_no_building_and_cannot_open_it(platform: Harness) -> None:
    await platform.login(_identity(Persona(frozenset(), QualificationLevel.Q0)))
    html = (await platform.client.get("/", headers=HTML)).text
    assert _groups(html) == [("Apps", ["Suchen", "App-Katalog", "Meine Aufgaben"])]
    assert (await platform.client.get("/build/new", headers=HTML)).status_code == 403
    assert (await platform.client.get("/build/developers", headers=HTML)).status_code == 403
    assert (await platform.client.get("/apps/new", headers=HTML)).status_code == 403


async def test_a_q4_champion_reviews_without_a_role(platform: Harness) -> None:
    await platform.login(_identity(Persona(frozenset(), QualificationLevel.Q4)))
    html = (await platform.client.get("/", headers=HTML)).text
    assert ("Prüfen", ["Prüfen"]) in _groups(html)
    assert (await platform.client.get("/reviews", headers=HTML)).status_code == 200


@pytest.mark.parametrize(
    ("role", "entries", "page"),
    [
        ("works_council", ["Prüfen", "Betriebsrat"], "/compliance/works-council"),
        ("works_council_reader", ["Prüfen", "Betriebsrat", "Datenschutz"], None),
        ("dpo", ["Prüfen", "Datenschutz"], "/compliance/privacy"),
        ("privacy_coordinator", ["Datenschutz"], "/compliance/privacy"),
    ],
)
async def test_works_council_and_data_protection_find_their_page(
    platform: Harness, role: str, entries: list[str], page: str | None
) -> None:
    """A council that finds no way to its feed misses the period after which silence consents."""
    await platform.login(_identity(Persona(frozenset({role}), QualificationLevel.Q0)))
    html = (await platform.client.get("/", headers=HTML)).text
    assert dict(_groups(html))["Prüfen"] == entries
    if page is not None:
        assert (await platform.client.get(page, headers=HTML)).status_code == 200


async def test_the_current_entry_is_marked_on_its_sub_pages(platform: Harness) -> None:
    await platform.login(_identity(ADMIN))
    html = (await platform.client.get("/admin/emergency-stop/k-1", headers=HTML)).text
    assert re.search(r'<a href="/admin/emergency-stop" aria-current="page">', html)


async def test_navigation_speaks_the_page_language(platform: Harness) -> None:
    await platform.login(_identity(ADMIN))
    platform.client.cookies.set("pk_ui", "light.en.e1", domain="tools.example.com")
    groups = _groups((await platform.client.get("/catalog", headers=HTML)).text)
    assert groups[0] == ("Apps", ["Search", "App catalog", "My apps", "New app", "My tasks"])
    assert groups[1] == ("Review", ["Data protection"])
    assert groups[2][0] == "Administration"
    assert groups[2][1][0] == "Emergency stop"


def test_rules_are_display_and_control_alike() -> None:
    for persona in PERSONAS.values():
        nav = navigation(
            path="/", roles=persona.roles, level=persona.level, lang="de", catalog=None
        )
        shown = {item["href"] for group in nav["groups"] for item in group["items"]}
        for path in _own_paths():
            assert (path in shown) == page_allowed(path, persona.roles, persona.level)


@pytest.mark.parametrize(
    "path",
    [
        "/ADMIN/Setup",
        "/admin/setup/",
        "/catalog/../admin/setup",
        "/catalog/./x",
        "/admin//setup",
        "//admin/setup",
    ],
)
def test_other_spellings_of_an_address_do_not_pass_the_rule(path: str) -> None:
    assert not page_allowed(path, frozenset({"employee"}), 1)
    # The trailing slash and the case keep the rule for a person who passes it.
    if path in {"/ADMIN/Setup", "/admin/setup/"}:
        assert page_allowed(path, frozenset({"platform_admin"}), 1)


async def test_a_dot_segment_is_refused_by_the_gateway(platform: Harness) -> None:
    await platform.login(_identity(USER))
    # Both /catalog and /search are open to the person: only the dot segment refuses.
    response = await platform.client.get("/catalog/%2e%2e/search", headers=HTML)
    assert response.status_code == 403
    assert "/assets/index-Bx1.js" not in response.text


def test_pages_outside_the_navigation_keep_their_own_checks() -> None:
    assert page_allowed("/qualification", frozenset(), 0)
    assert page_allowed("/a/expenses", frozenset(), 0)
    # A prefix of an entry is not the entry.
    assert page_allowed("/admin/setup-wizard", frozenset(), 0)
    assert not page_allowed("/admin/setup/step", frozenset(), 0)


# --- manager rows -----------------------------------------------------------------------------


async def test_manager_rows_come_from_the_catalog_filtered_on_studio(platform: Harness) -> None:
    await platform.login(_identity(ADMIN))
    html = (await platform.client.get("/catalog", headers=HTML)).text
    rows = _rows(html)
    assert rows["Rollen vergeben"] == f"{MANAGER_URL}/users?module=studio"
    assert rows["Audit-Log"] == f"{MANAGER_URL}/audit?module=studio"
    # The kit adds the manager's symbol and "(in Manager)" to each.
    for label in ("Rollen vergeben", "Audit-Log"):
        row = re.search(
            rf'<a href="[^"]+"[^>]*>((?:(?!</a>).)*?{label}(?:(?!</a>).)*)</a>', html, re.S
        )
        assert row is not None
        assert "(in Manager)" in row.group(1)
        assert "#pk-icon-manager" in row.group(1)


async def test_an_auditor_sees_only_the_audit_log_row(platform: Harness) -> None:
    await platform.login(_identity(Persona(frozenset({"auditor"}), QualificationLevel.Q0)))
    groups = dict(_groups((await platform.client.get("/catalog", headers=HTML)).text))
    assert groups["Verwaltung"] == [
        "Not-Aus",
        "Anbindungen freischalten",
        "Werkzeugänderungen",
        "Freigaben",
        "Richtlinien",
        "Rollen-Zuordnung",
        "Audit-Log",
    ]
    assert groups["Betrieb"] == [
        "Verwaltungsübersicht",
        "App-Inventar",
        "Datenwege",
        "Zugriffssimulator",
    ]


@pytest.mark.parametrize(
    ("catalog", "why"),
    [
        (None, "standalone"),
        (_catalog(manager=False), "no manager"),
        (_catalog(targets=False), "manager without targets"),
    ],
)
async def test_without_manager_surface_the_manager_rows_are_missing(
    control_plane: FakeControlPlane,
    tmp_path: Path,
    catalog: dict[str, Any] | None,
    why: str,
) -> None:
    h = _harness(control_plane, tmp_path, catalog)
    try:
        await h.login(_identity(ADMIN))
        html = (await h.client.get("/catalog", headers=HTML)).text
        # Studio's own audit page stands in for the manager's.
        assert _groups(html)[2] == ("Verwaltung", [*ADMINISTRATION, "Audit-Log"]), why
        assert _rows(html)["Audit-Log"] == "/compliance/audit", why
        assert "manager.example.test" not in html.split('data-pk-zone="nav"', 1)[1], why
    finally:
        await h.client.aclose()
        for closer in h.gateway.closers:
            await closer()


def test_manager_link_needs_the_target_in_the_catalog() -> None:
    catalog = parse_services(json.dumps(_catalog()).encode())
    assert manager_link(catalog, "users") == f"{MANAGER_URL}/users?module=studio"
    assert manager_link(catalog, "unknown") is None
    assert manager_link(None, "users") is None


# --- the former page "Personen" ---------------------------------------------------------------


@pytest.mark.parametrize("path", ["/people", "/admin/users", "/admin/users/u-erika"])
async def test_the_page_people_answers_308_to_the_manager(platform: Harness, path: str) -> None:
    await platform.login(_identity(ADMIN))
    response = await platform.client.get(path, headers=HTML, follow_redirects=False)
    assert response.status_code == 308
    assert response.headers["location"] == f"{MANAGER_URL}/users?module=studio"


async def test_the_console_learns_whether_a_user_page_exists(
    control_plane: FakeControlPlane, tmp_path: Path, platform: Harness, standalone: Harness
) -> None:
    meta = '<meta name="papaia-studio-people" content="manager">'
    await platform.login()
    assert meta in (await platform.client.get("/", headers=HTML)).text
    await standalone.login()
    assert meta not in (await standalone.client.get("/", headers=HTML)).text
    # Part of the platform, but no manager runs there: the address answers 404.
    without = _harness(control_plane, tmp_path / "without", _catalog(manager=False))
    await without.login()
    page = await without.client.get("/", headers=HTML)
    assert 'content="papaia"' in page.text and meta not in page.text
    await without.client.aclose()
    for closer in without.gateway.closers:
        await closer()


@pytest.mark.parametrize("path", ["/people", "/admin/users"])
async def test_the_page_people_is_404_without_manager(standalone: Harness, path: str) -> None:
    await standalone.login(_identity(ADMIN))
    response = await standalone.client.get(path, headers=HTML, follow_redirects=False)
    assert response.status_code == 404
    assert "pk-main" not in response.text


async def test_no_entry_leads_to_the_page_people(platform: Harness) -> None:
    await platform.login(_identity(ADMIN))
    rows = _rows((await platform.client.get("/catalog", headers=HTML)).text)
    assert not any(href.endswith(("/admin/users", "/people")) for href in rows.values())
    assert "Personen" not in rows


# --- wording ----------------------------------------------------------------------------------


def _texts() -> Iterator[tuple[str, str, str]]:
    for key, text in NAV_TEXTS.items():
        for lang in ("de", "en"):
            yield key, lang, text[lang]


@pytest.mark.parametrize(("key", "lang", "text"), list(_texts()))
def test_labels_use_glossary_terms(key: str, lang: str, text: str) -> None:
    assert key.startswith("studio.nav.")
    assert not find_replaced(text, "label", [lang]), (key, text)
    assert 0 < len(text) <= NAV_MAX_CHARS


def test_every_entry_and_group_has_a_label_in_both_languages() -> None:
    keys = {p.key for p in PAGES} | {p.group for p in PAGES}
    assert keys == set(NAV_TEXTS)
    assert NAV_TEXTS["studio.nav.emergency_stop"]["de"] == "Not-Aus"
    assert NAV_TEXTS["studio.nav.data_paths"]["de"] == "Datenwege"


# --- symbols ------------------------------------------------------------------------------------


def test_every_entry_has_an_own_symbol_of_the_sprite() -> None:
    sprite = (papaia_kit.ui_dist_dir() / "icons" / "sprite.svg").read_text(encoding="utf-8")
    known = set(re.findall(r'<symbol id="pk-icon-([a-z0-9-]+)"', sprite))
    assert {p.symbol for p in PAGES} <= known
    # In the narrow rail the symbol is all a row shows: no two rows look alike.
    assert len({p.symbol for p in PAGES}) == len(PAGES)


async def test_every_row_starts_with_its_symbol(platform: Harness) -> None:
    await platform.login(
        _identity(Persona(ADMIN.roles | REVIEWER.roles | {"works_council"}, ADMIN.level))
    )
    html = (await platform.client.get("/catalog", headers=HTML)).text
    nav = re.search(r'<nav class="pk-nav" data-pk-zone="nav".*?</nav>', html, re.S)
    assert nav is not None
    # One row without a symbol would hide the symbols of all others (kit shell contract 15).
    assert "pk-nav-mark" not in nav.group(0)
    rows = re.findall(r"<a href=[^>]*>.*?</a>", nav.group(0), re.S)
    assert len(rows) == len(PAGES) + 1
    assert all("data-pk-nav-symbol" in row for row in rows)


# --- usability review: every administration page has its row -----------------------------------


def _labels(nav: dict[str, Any]) -> dict[str, list[str]]:
    return {g["label"]: [i["label"] for i in g["items"]] for g in nav["groups"]}


def test_without_own_audit_page_and_manager_the_audit_row_is_missing() -> None:
    # In the papaia stack Studio's audit page answers 404; only the manager's counts.
    nav = navigation(
        path="/catalog",
        roles={"platform_admin"},
        level=1,
        lang="de",
        catalog=None,
        audit_page=False,
    )
    assert "Audit-Log" not in _labels(nav)["Verwaltung"]


def test_the_helpdesk_finds_inventory_and_simulator_but_no_settings() -> None:
    nav = navigation(path="/catalog", roles={"helpdesk"}, level=0, lang="de", catalog=None)
    labels = _labels(nav)
    assert labels["Betrieb"] == ["App-Inventar", "Zugriffssimulator"]
    assert labels["Verwaltung"] == ["Not-Aus"]


def test_operations_rows_speak_english_too() -> None:
    nav = navigation(
        path="/inventory/a-1", roles={"platform_admin"}, level=1, lang="en", catalog=None
    )
    assert _labels(nav)["Operations"] == [
        "Administration overview",
        "App inventory",
        "Data paths",
        "Access simulator",
        "Kiosk devices",
    ]
    # The detail page of an app belongs to the inventory row.
    assert nav["current"] == "/inventory"
