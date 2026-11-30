"""The help page ``/help`` in the frame (oberflaeche 3.5, PLT-80, S-25).

Studio's terms with the kit glossary's definitions, the module version and the
contact point of the installation (``branding.contact`` of the catalog), in
German and English, for every signed-in person.
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import AsyncIterator
from html import unescape
from pathlib import Path
from typing import Any

import pytest
from gateway_testkit import FakeControlPlane, Harness, build_harness, default_identity
from papaia_kit.catalog import ServicesReader
from papaia_kit.ui.glossary import load_glossary
from papaia_kit.ui.words import find_replaced
from test_console_frame import HTML, _frame
from test_console_nav import _catalog

from papaia_studio_gateway import __version__
from papaia_studio_gateway.console_help import HELP_TERMS, TEXTS, contact_of

BUNDLE = "/assets/index-Bx1.js"
EVERYONE = default_identity(roles=frozenset())


def _with_contact(name: Any) -> dict[str, Any]:
    catalog = copy.deepcopy(_catalog())
    catalog.setdefault("branding", {})["contact"] = {"name": name}
    return catalog


async def _harness(
    control_plane: FakeControlPlane, tmp_path: Path, catalog: dict[str, Any] | None
) -> Harness:
    reader = None
    if catalog is not None:
        folder = tmp_path / "platform"
        folder.mkdir()
        (folder / "services.json").write_text(json.dumps(catalog), encoding="utf-8")
        reader = ServicesReader(folder / "services.json")
    h = build_harness(control_plane, console=_frame(catalog=reader))
    await h.login(EVERYONE)
    return h


@pytest.fixture
async def helped(control_plane: FakeControlPlane, tmp_path: Path) -> AsyncIterator[Harness]:
    h = await _harness(control_plane, tmp_path, _with_contact("IT-Service, Tel. 1234"))
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


def _main(html: str) -> str:
    found = re.search(r"<main[^>]*>(.*)</main>", html, re.S)
    assert found is not None
    return found.group(1)


@pytest.mark.parametrize("lang", ["de", "en"])
async def test_help_shows_each_term_of_studio_with_its_definition(
    helped: Harness, lang: str
) -> None:
    helped.client.cookies.set("pk_ui", f"light.{lang}.e1", domain="tools.example.com")
    response = await helped.client.get("/help", headers=HTML)
    assert response.status_code == 200
    main = unescape(_main(response.text))
    glossary = load_glossary()
    for key in HELP_TERMS:
        part = glossary.by_id[key].lang(lang)
        assert f"<dt>{part.term}</dt><dd>{part.definition}</dd>" in main, key
    assert TEXTS[lang]["intro"] in main


async def test_help_is_the_page_title_and_needs_no_console_bundle(helped: Harness) -> None:
    response = await helped.client.get("/help", headers=HTML)
    assert "<title>Hilfe" in response.text
    assert BUNDLE not in response.text
    assert response.headers["cache-control"] == "no-store"


async def test_help_names_the_contact_point_and_the_version(helped: Harness) -> None:
    main = unescape(_main((await helped.client.get("/help", headers=HTML)).text))
    assert "IT-Service, Tel. 1234" in main
    assert __version__ in main


@pytest.mark.parametrize("name", [None, "", "  ", "x" * 201, "a\nb", 7])
async def test_without_usable_contact_the_page_says_whom_to_ask(
    control_plane: FakeControlPlane, tmp_path: Path, name: Any
) -> None:
    h = await _harness(control_plane, tmp_path, _with_contact(name))
    try:
        main = unescape(_main((await h.client.get("/help", headers=HTML)).text))
        assert TEXTS["de"]["contact_missing"] in main
    finally:
        await h.client.aclose()
        for closer in h.gateway.closers:
            await closer()


async def test_help_without_platform_catalog(
    control_plane: FakeControlPlane, tmp_path: Path
) -> None:
    h = await _harness(control_plane, tmp_path, None)
    try:
        response = await h.client.get("/help", headers=HTML)
        assert response.status_code == 200
        assert TEXTS["de"]["contact_missing"] in unescape(_main(response.text))
    finally:
        await h.client.aclose()
        for closer in h.gateway.closers:
            await closer()


async def test_the_contact_is_text_never_markup(
    control_plane: FakeControlPlane, tmp_path: Path
) -> None:
    h = await _harness(control_plane, tmp_path, _with_contact("<script>x()</script>"))
    try:
        main = _main((await h.client.get("/help", headers=HTML)).text)
        assert "<script>x()" not in main
        assert "&lt;script&gt;" in main
    finally:
        await h.client.aclose()
        for closer in h.gateway.closers:
            await closer()


async def test_help_is_for_signed_in_persons(
    control_plane: FakeControlPlane, tmp_path: Path
) -> None:
    h = build_harness(control_plane, console=_frame())
    try:
        response = await h.client.get("/help", headers=HTML, follow_redirects=False)
        assert response.status_code == 303
        assert "return_to=%2Fhelp" in response.headers["location"]
        # Not a document request: nothing.
        assert (await h.client.get("/help")).status_code == 404
    finally:
        await h.client.aclose()
        for closer in h.gateway.closers:
            await closer()


async def test_the_why_page_below_help_stays_the_console_page(helped: Harness) -> None:
    response = await helped.client.get("/help/why", headers=HTML)
    assert response.status_code == 200
    assert BUNDLE in response.text


def test_the_terms_are_studio_terms_of_the_glossary() -> None:
    glossary = load_glossary()
    assert set(HELP_TERMS) <= set(glossary.by_id)
    assert {"app", "app_katalog", "bauhilfe", "teilen", "pruefen", "aufgabe"} <= set(HELP_TERMS)
    assert len(set(HELP_TERMS)) == len(HELP_TERMS)


@pytest.mark.parametrize("lang", ["de", "en"])
def test_the_own_texts_use_glossary_wording(lang: str) -> None:
    assert set(TEXTS) == {"de", "en"}
    assert set(TEXTS["de"]) == set(TEXTS["en"])
    for key, text in TEXTS[lang].items():
        assert text.strip() == text and text, key
        assert not find_replaced(text, "text", [lang]), (key, text)


def test_contact_of_reads_only_a_plain_name() -> None:
    assert contact_of(None) is None


# -- the contact point for the console (S-26 ``studio.build.no_connection``) ----------------


async def test_the_session_names_the_contact_point(helped: Harness) -> None:
    """The builder's sentence "Ansprechstelle: {contact}." reads it from the session."""
    body = (await helped.client.get("/gw/v1/session")).json()
    assert body["contact"] == "IT-Service, Tel. 1234"


@pytest.mark.parametrize("catalog", ["none", "missing", "control"])
async def test_the_session_has_no_contact_without_a_usable_one(
    control_plane: FakeControlPlane, tmp_path: Path, catalog: str
) -> None:
    missing = copy.deepcopy(_catalog())
    missing.get("branding", {}).pop("contact", None)
    document = {"none": None, "missing": missing, "control": _with_contact("IT\x07")}[catalog]
    h = await _harness(control_plane, tmp_path, document)
    try:
        body = (await h.client.get("/gw/v1/session")).json()
        assert body["authenticated"] is True
        assert body["contact"] is None
    finally:
        await h.client.aclose()
        for closer in h.gateway.closers:
            await closer()
