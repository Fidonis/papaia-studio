"""The screens of a block app in the pipeline, and what "shows only" rests on (ADR-0089)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

import pytest
import yaml

from papaia_studio_core.checks import Bundle, CheckCode, Severity, run_checks
from papaia_studio_core.checks import block_app as module
from papaia_studio_core.checks.block_app import RUNTIME_PREFIXES, runtime_files, shows_only
from papaia_studio_core.manifest import manifest_from_mapping

RUNTIME = {
    "vendor/papaia-studio-blocks/blocks.js": "export const bootBlockApp = () => undefined;\n",
    "vendor/papaia-studio-sdk/index.js": "export const studio = {};\n",
}
STARTUP = """// Start-up of a block app.
import { studio } from "./vendor/papaia-studio-sdk/index.js";
import { bootBlockApp } from "./vendor/papaia-studio-blocks/blocks.js";
import screens from "./app.screens.js";

const root = document.getElementById("app") ?? document.body;
void bootBlockApp({ root, client: studio, screens, modules: {} });
"""
PAGE = (
    '<!doctype html><html lang="en"><head><script type="module" src="app.js"></script></head>'
    '<body><div id="app"></div></body></html>'
)


@pytest.fixture(autouse=True)
def _runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    known = {p: frozenset({hashlib.sha384(c.encode()).hexdigest()}) for p, c in RUNTIME.items()}

    def files() -> Mapping[str, frozenset[str]]:
        return known

    monkeypatch.setattr(module, "runtime_files", files)


def _screens(*blocks: dict[str, Any], **parts: Any) -> dict[str, Any]:
    shown = blocks or ({"id": "t", "type": "table", "source": "invoices"},)
    return {
        "version": 1,
        "sources": {"invoices": {"kind": "tool", "connector": "demo", "tool": "list_invoices"}},
        "tables": [{"name": "notes", "columns": [{"name": "text", "type": "text"}]}],
        "screens": [{"id": "main", "title": "Main", "blocks": list(shown)}],
        "display": {},
        **parts,
    }


READ = {"kind": "tool", "connector": "demo", "tools": ["list_invoices"]}


def _manifest(*permissions: dict[str, Any]) -> dict[str, Any]:
    return {
        "apiVersion": "papaia-studio/v1",
        "kind": "App",
        "metadata": {"slug": "wall", "name": "Wall", "team": "ops", "purpose": "Show figures"},
        "spec": {
            "permissions": list(permissions),
            "store": {"tables": [{"name": "notes", "columns": [{"name": "text", "type": "text"}]}]},
        },
    }


def _bundle(screens: Any, manifest: dict[str, Any], **files: str | None) -> Bundle:
    content: dict[str, str | None] = {
        "papaia-studio.yaml": yaml.safe_dump(manifest),
        "index.html": PAGE,
        "app.js": STARTUP,
        "app.screens.json": json.dumps(screens),
        "app.screens.js": f"// Generated.\nexport default {json.dumps(screens)};\n",
        **RUNTIME,
        **{path.replace("__", "/"): text for path, text in files.items()},
        **{},
    }
    return Bundle.from_mapping({path: text for path, text in content.items() if text is not None})


def _shows_only(bundle: Bundle, manifest: dict[str, Any]) -> bool:
    return shows_only(bundle, manifest_from_mapping(manifest))


def _found(bundle: Bundle, code: CheckCode) -> list[tuple[Severity, str | None]]:
    return [(f.severity, f.detail) for f in run_checks(bundle).findings if f.code is code]


def test_a_display_that_only_reads_is_released_and_marked() -> None:
    bundle = _bundle(_screens(), _manifest(READ))
    assert not run_checks(bundle).blocked
    assert _shows_only(bundle, _manifest(READ))


def test_a_display_that_writes_exports_and_records_is_not_released() -> None:
    """A commit can put anything next to the word ``display``."""
    form = {"id": "f", "type": "form", "table": "notes", "fields": [{"column": "text"}]}
    manifest = _manifest(
        {"kind": "store", "tables": ["notes"]},
        {"kind": "export", "formats": ["csv"]},
        {"kind": "media", "capture": ["speech"], "class": "internal"},
    )
    bundle = _bundle(_screens(form), manifest)
    assert _found(bundle, CheckCode.SCREENS_INVALID)[0][0] is Severity.BLOCK
    assert run_checks(bundle).blocked
    assert not _shows_only(bundle, manifest)


@pytest.mark.parametrize(
    "extra",
    [
        {"kind": "export", "formats": ["csv"]},
        {"kind": "media", "capture": ["speech"], "class": "internal"},
        {"kind": "egress", "channel": "flow", "targets": ["report"]},
        {"kind": "llm", "models": ["default"]},
        {"kind": "view", "view": "salaries"},
        {"kind": "tool", "connector": "demo", "tools": ["delete_invoice"], "access": "delete"},
        {"kind": "tool", "connector": "demo", "tools": ["search_customers"]},
    ],
    ids=lambda p: str(p["kind"]),
)
def test_a_display_asks_for_nothing_beyond_its_screens(extra: dict[str, Any]) -> None:
    manifest = _manifest(READ, extra)
    bundle = _bundle(_screens(), manifest)
    assert _found(bundle, CheckCode.SCREENS_DISPLAY_PERMISSION) == [(Severity.BLOCK, extra["kind"])]
    assert not _shows_only(bundle, manifest)


def test_other_apps_keep_permissions_of_their_own() -> None:
    screens = _screens()
    del screens["display"]
    manifest = _manifest(READ, {"kind": "llm", "models": ["default"]})
    bundle = _bundle(screens, manifest)
    assert _found(bundle, CheckCode.SCREENS_DISPLAY_PERMISSION) == []
    assert not _shows_only(bundle, manifest)


@pytest.mark.parametrize("content", ["{", "[" * 100_000, "[]", '{"version": 1}'])
def test_a_file_the_runtime_cannot_show_blocks(content: str) -> None:
    bundle = _bundle(_screens(), _manifest(READ), **{"app.screens.json": content})
    assert _found(bundle, CheckCode.SCREENS_INVALID)[0][0] is Severity.BLOCK
    assert not _shows_only(bundle, _manifest(READ))


def test_an_app_without_screens_is_no_block_app() -> None:
    bundle = _bundle(_screens(), _manifest(READ), **{"app.screens.json": None})
    assert _found(bundle, CheckCode.SCREENS_INVALID) == []
    assert not _shows_only(bundle, _manifest(READ))


@pytest.mark.parametrize(
    "files",
    [
        {"app.js": STARTUP + "studio.store.insert('notes', { text: 'x' });\n"},
        {"app.js": None},
        {"extra.js": "export {};\n"},
        {"vendor/papaia-studio-blocks/blocks.js": "// changed\n"},
        {"vendor/papaia-studio-sdk/more.js": "export {};\n"},
        {"app.screens.js": "export default { version: 1 };\n"},
        {"app.screens.js": 'export default {"version": 1};\n'},
        {"app.screens.js": None},
        {"index.html": PAGE.replace("app.js", "other.js")},
        {"index.html": PAGE.replace("</head>", '<script src="x/y.txt"></script></head>')},
    ],
)
def test_code_next_to_the_runtime_takes_the_mark_away(files: dict[str, str | None]) -> None:
    bundle = _bundle(_screens(), _manifest(READ), **files)
    assert not _shows_only(bundle, _manifest(READ))


def test_a_display_on_its_own_table_gets_a_warning() -> None:
    screens = _screens(
        {"id": "t", "type": "table", "source": "notes"},
        sources={"notes": {"kind": "table", "table": "notes"}},
    )
    bundle = _bundle(screens, _manifest({"kind": "store", "tables": ["notes"]}))
    assert _found(bundle, CheckCode.SCREENS_DISPLAY_EMPTY) == [
        (Severity.WARN, "/sources/notes/table")
    ]
    assert not run_checks(bundle).blocked


def _shared(reach: str, grants: list[dict[str, Any]] | None = None) -> Bundle:
    """A block app with a form on its own table, shared with ``reach``."""
    form = {"id": "f", "type": "form", "table": "notes", "fields": [{"column": "text"}]}
    screens = _screens(form)
    del screens["display"]
    manifest = _manifest({"kind": "store", "tables": ["notes"]})
    manifest["spec"]["visibility"] = {"reach": reach}
    if grants is not None:
        manifest["spec"]["store"]["tables"][0]["grants"] = grants
    return _bundle(screens, manifest)


OWNER = {"who": {"kind": "owner"}, "read": True, "insert": True, "update": True, "delete": True}


@pytest.mark.parametrize("grants", [None, [OWNER]])
def test_a_shared_app_whose_table_only_owners_reach_gets_a_warning(
    grants: list[dict[str, Any]] | None,
) -> None:
    """ADR-0093: a warning, never a block, and nothing is widened."""
    bundle = _shared("team", grants)
    assert _found(bundle, CheckCode.STORE_UNREACHABLE) == [(Severity.WARN, "notes")]
    assert not any(
        f.severity is Severity.BLOCK and f.code is CheckCode.STORE_UNREACHABLE
        for f in run_checks(bundle).findings
    )


def test_a_chosen_right_or_a_private_app_needs_no_warning() -> None:
    audience = {"who": {"kind": "audience"}, "read": True, "insert": True, "rows": "own"}
    assert _found(_shared("org", [OWNER, audience]), CheckCode.STORE_UNREACHABLE) == []
    group = {"who": {"kind": "group", "id": "ops"}, "read": True}
    assert _found(_shared("team", [OWNER, group]), CheckCode.STORE_UNREACHABLE) == []
    assert _found(_shared("private"), CheckCode.STORE_UNREACHABLE) == []


def test_an_unused_table_needs_no_rights() -> None:
    screens = _screens()
    del screens["display"]
    manifest = _manifest(READ)
    manifest["spec"]["visibility"] = {"reach": "team"}
    assert _found(_bundle(screens, manifest), CheckCode.STORE_UNREACHABLE) == []


def test_the_released_runtime_is_listed() -> None:
    known = runtime_files()
    assert "vendor/papaia-studio-blocks/blocks.js" in known
    assert all(path.startswith(RUNTIME_PREFIXES) for path in known)
    assert all(len(digest) == 96 for digests in known.values() for digest in digests)
