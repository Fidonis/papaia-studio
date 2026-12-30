"""Checks of a block app: its screens file and what it promises (ADR-0058, ADR-0089).

The builder validates ``app.screens.json`` while an app is written. A bundle can
also come from a commit, so the pipeline applies the same rules again: a file
the block runtime would refuse to show is not released.

:func:`shows_only` backs the statement "this app only shows data" that the
catalog makes to people. It is about the whole bundle, not about the word
``display`` in a file: the screens keep the rules of a display app, the manifest
asks for nothing beyond what they read, and the only code is the unchanged
runtime with the usual start-up.
"""

from __future__ import annotations

import functools
import hashlib
import json
import re
from collections.abc import Collection, Mapping
from html.parser import HTMLParser
from importlib import resources
from pathlib import PurePosixPath
from typing import Any, Final

from papaia_studio_core.checks.bundle import Bundle
from papaia_studio_core.checks.findings import CheckCode, Finding, Severity
from papaia_studio_core.manifest import (
    Access,
    GrantSubjectKind,
    Manifest,
    Permission,
    Reach,
    StorePermission,
    ToolPermission,
    ViewPermission,
)
from papaia_studio_core.screens import (
    SCREENS_FILE,
    derive_manifest_spec,
    is_valid,
    validate_screens,
)
from papaia_studio_core.vetted import check_vendor_files

__all__ = ["RUNTIME_PREFIXES", "SCREENS_MODULE", "check_block_app", "runtime_files", "shows_only"]

#: Generated module with the content of ``app.screens.json``; the page imports it.
SCREENS_MODULE: Final = "app.screens.js"
#: Folders of the block runtime and the SDK inside a bundle.
RUNTIME_PREFIXES: Final = ("vendor/papaia-studio-blocks/", "vendor/papaia-studio-sdk/")
_CODE_SUFFIXES: Final = frozenset({".js", ".mjs", ".cjs", ".html", ".htm", ".xhtml", ".svg"})
_MODULE: Final = re.compile(r"\A(?://[^\n]*\n)*export default (?P<json>.*);\s*\Z", re.DOTALL)
#: ``app.js`` of a block app without custom blocks, comments left out.
_STARTUP: Final = (
    'import { studio } from "./vendor/papaia-studio-sdk/index.js";',
    'import { bootBlockApp } from "./vendor/papaia-studio-blocks/blocks.js";',
    'import screens from "./app.screens.js";',
    'const root = document.getElementById("app") ?? document.body;',
    "void bootBlockApp({ root, client: studio, screens, modules: {} });",
)


@functools.cache
def runtime_files() -> Mapping[str, frozenset[str]]:
    """``{path in the bundle: SHA-384 of every released version}`` of the runtime's code."""
    text = (
        resources.files("papaia_studio_core.vetted")
        .joinpath("block-runtime.json")
        .read_text(encoding="utf-8")
    )
    releases: dict[str, dict[str, str]] = json.loads(text)
    known: dict[str, set[str]] = {}
    for files in releases.values():
        for path, digest in files.items():
            known.setdefault(path, set()).add(digest)
    return {path: frozenset(digests) for path, digests in known.items()}


def _document(bundle: Bundle) -> Any:
    """The parsed screens file; raises :class:`ValueError` when it is no JSON."""
    return json.loads(bundle.files[SCREENS_FILE])


def _excess(manifest: Manifest, document: Mapping[str, Any]) -> list[str]:
    """Permissions of the manifest that do not follow from the screens of a display app."""
    derived = derive_manifest_spec(document)["permissions"]
    views = {p["view"] for p in derived if p["kind"] == "view"}
    tools = {(p["connector"], tool) for p in derived if p["kind"] == "tool" for tool in p["tools"]}
    tables = {table for p in derived if p["kind"] == "store" for table in p["tables"]}

    def follows(permission: Permission) -> bool:
        match permission:
            case ViewPermission():
                return permission.view in views
            case ToolPermission():
                named = {(permission.connector, tool) for tool in permission.tools}
                return permission.access is Access.READ and named <= tools
            case StorePermission():
                return set(permission.tables) <= tables
            case _:
                return False

    excess = [p.kind for p in manifest.spec.permissions if not follows(p)]
    return sorted({*excess, *(["offline"] if manifest.spec.offline is not None else [])})


def _owner_only_tables(manifest: Manifest) -> list[str]:
    """Tables a shared app uses although nobody but its owners has a right on them.

    A private app needs no rights for others. Grants are never widened here:
    the author chooses them, and the choice is part of the reviewed version.
    """
    if manifest.spec.visibility.reach is Reach.PRIVATE:
        return []
    used = {table for p in manifest.permissions_of(StorePermission) for table in p.tables}
    return [
        table.name
        for table in manifest.spec.store.tables
        if table.name in used
        and all(grant.who.kind is GrantSubjectKind.OWNER for grant in table.effective_grants)
    ]


def check_block_app(bundle: Bundle, manifest: Manifest | None, manifest_path: str) -> list[Finding]:
    """Findings for ``app.screens.json``; an app without that file has none."""
    if SCREENS_FILE not in bundle.files:
        return []
    try:
        document = _document(bundle)
    except (ValueError, RecursionError):
        return [Finding(Severity.BLOCK, CheckCode.SCREENS_INVALID, SCREENS_FILE, None, "JSON")]
    issues = validate_screens(document)
    findings = [
        Finding(
            Severity.BLOCK, CheckCode.SCREENS_INVALID, SCREENS_FILE, None, f"{i.path}: {i.message}"
        )
        for i in issues
        if i.severity == "error"
    ]
    findings.extend(
        Finding(Severity.WARN, CheckCode.SCREENS_DISPLAY_EMPTY, SCREENS_FILE, None, issue.path)
        for issue in issues
        if issue.code == "display_table_unfilled"
    )
    if manifest is not None:
        findings.extend(
            Finding(Severity.WARN, CheckCode.STORE_UNREACHABLE, manifest_path, None, table)
            for table in _owner_only_tables(manifest)
        )
    if manifest is not None and is_valid(issues) and "display" in document:
        findings.extend(
            Finding(Severity.BLOCK, CheckCode.SCREENS_DISPLAY_PERMISSION, manifest_path, None, kind)
            for kind in _excess(manifest, document)
        )
    return findings


class _Scripts(HTMLParser):
    """What an entry page loads and runs."""

    def __init__(self) -> None:
        super().__init__()
        self.sources: set[str | None] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script":
            self.sources.add(dict(attrs).get("src"))


def _is_runtime_only(bundle: Bundle, entry: str, document: Any, vetted: Collection[str]) -> bool:
    """Whether the bundle runs nothing but the block runtime on ``document``."""
    known = runtime_files()
    for path, content in bundle.files.items():
        if PurePosixPath(path).suffix.lower() not in _CODE_SUFFIXES:
            continue
        if path in vetted or path in {entry, "app.js", SCREENS_MODULE}:
            continue
        if hashlib.sha384(content).hexdigest() not in known.get(path, ()):
            return False
    module = _MODULE.match(bundle.text(SCREENS_MODULE) or "")
    try:
        if module is None or json.loads(module["json"]) != document:
            return False
    except ValueError:
        return False
    startup = [line.strip() for line in (bundle.text("app.js") or "").splitlines()]
    if [line for line in startup if line and not line.startswith("//")] != list(_STARTUP):
        return False
    page = _Scripts()
    page.feed(bundle.text(entry) or "")
    return "app.js" in page.sources and page.sources <= {"app.js", *vetted}


def shows_only(bundle: Bundle, manifest: Manifest) -> bool:
    """Whether the app can do nothing but show data (section ``display``, ADR-0089)."""
    if SCREENS_FILE not in bundle.files:
        return False
    try:
        document = _document(bundle)
    except (ValueError, RecursionError):
        return False
    if not is_valid(validate_screens(document)) or "display" not in document:
        return False
    _, vetted = check_vendor_files(bundle.files)
    return not _excess(manifest, document) and _is_runtime_only(
        bundle, manifest.spec.entry, document, vetted
    )
