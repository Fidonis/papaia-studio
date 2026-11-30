"""The data ceiling for external builder clients (ADR-0008, BLD-07).

Whatever an external chat client sees travels to its LLM provider, possibly in
a third country, where papaia Studio's class-based routing cannot follow. The
builder MCP server therefore only releases file content up to the client's
ceiling (at most ``internal``). Drafts contain code, the manifest, prompts and
fixtures; real connector data and store rows never exist in a draft and are
never fetched by this server. The risk is fixtures: someone may have pasted
real data into them.

Rules for :func:`release_file`, applied to every file read:

1. Binary files and files above :data:`MAX_READ_BYTES` are not returned.
2. Any file with a secret finding (core secret scan) is withheld entirely.
3. Fixture files (core ``is_fixture_path`` plus the manifest's expectation
   tables) are withheld when the personal-data scan finds anything.
4. Fixture files in the SDK mock format (``data``/``views``/``store``/``llm``
   sections) are filtered entry by entry: a tool or view takes its class from
   the catalog, a store table from the manifest, the ``llm`` answer the
   highest class the app touches. Entries above the ceiling are removed and
   named in ``withheld``. Unknown resources count as the highest class.
5. Other fixture files take the highest class the app touches (no valid
   manifest: highest class) and are withheld above the ceiling.

Code, manifest and prompts are returned unless rule 1 or 2 applies: they are
the author's own work, not data.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Final

from papaia_studio_core.catalog import CatalogView
from papaia_studio_core.checks.personal_data import is_fixture_path, scan_personal_data
from papaia_studio_core.checks.secrets import scan_secrets
from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import MANIFEST_FILENAME, Manifest, ManifestError, load_manifest
from papaia_studio_core.scopes import ScopeError, parse_scope

__all__ = ["MAX_READ_BYTES", "ReleasedFile", "manifest_or_none", "release_file"]

MAX_READ_BYTES: Final = 1024 * 1024
_MOCK_SECTIONS: Final = frozenset({"data", "views", "store", "llm"})


@dataclass(frozen=True, slots=True)
class ReleasedFile:
    """What may be shown to the client for one file."""

    path: str
    content: str | None
    withheld: tuple[str, ...] = field(default_factory=tuple)
    reason: str | None = None
    findings: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        """Tool result."""
        return {
            "path": self.path,
            "content": self.content,
            "withheld": list(self.withheld),
            "reason": self.reason,
            "findings": list(self.findings),
        }


def _app_class(manifest: Manifest | None, catalog: CatalogView) -> DataClass:
    if manifest is None:
        return DataClass.highest()
    return catalog.data_class_of_manifest(manifest)


def _scope_class(scope_text: str, manifest: Manifest | None, catalog: CatalogView) -> DataClass:
    try:
        scope = parse_scope(scope_text)
    except ScopeError:
        return DataClass.highest()
    return catalog.class_of(scope, manifest)


def _table_class(name: str, manifest: Manifest | None) -> DataClass:
    if manifest is None:
        return DataClass.highest()
    for table in manifest.spec.store.tables:
        if table.name == name:
            return table.effective_class
    return DataClass.highest()


def _filter_mock(
    data: dict[str, Any], manifest: Manifest | None, catalog: CatalogView, ceiling: DataClass
) -> tuple[dict[str, Any], list[str]]:
    withheld: list[str] = []
    result = dict(data)

    def class_of(section: str, key: str) -> DataClass:
        if section == "data":
            # Fixture keys are "<connector>/<tool>"; the class does not depend on access.
            return _scope_class(f"tool:{key}:read", manifest, catalog)
        if section == "views":
            return _scope_class(f"view:{key}", manifest, catalog)
        return _table_class(key, manifest)

    for section in ("data", "views", "store"):
        entries = data.get(section)
        if not isinstance(entries, dict):
            continue
        kept: dict[str, Any] = {}
        for key, value in entries.items():
            if class_of(section, str(key)) > ceiling:
                withheld.append(f"{section}:{key}")
            else:
                kept[key] = value
        result[section] = kept
    if "llm" in data and _app_class(manifest, catalog) > ceiling:
        del result["llm"]
        withheld.append("llm")
    return result, withheld


def release_file(  # noqa: PLR0911 - one early return per ceiling rule, in rule order
    path: str,
    content: bytes,
    *,
    manifest: Manifest | None,
    catalog: CatalogView,
    ceiling: DataClass,
) -> ReleasedFile:
    """Apply the ceiling rules to one file of a draft."""
    if len(content) > MAX_READ_BYTES:
        return ReleasedFile(path, None, reason="too_large")
    if b"\x00" in content[:8192]:
        return ReleasedFile(path, None, reason="binary")
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return ReleasedFile(path, None, reason="binary")
    secrets = scan_secrets(text, path)
    if secrets:
        return ReleasedFile(
            path,
            None,
            reason="secret",
            findings=tuple({"code": f.code.value, "line": f.line} for f in secrets),
        )
    expectations = manifest.spec.tests.expectations if manifest is not None else ()
    if not is_fixture_path(path, expectations):
        return ReleasedFile(path, text)
    personal = scan_personal_data(text, path)
    if personal:
        return ReleasedFile(
            path,
            None,
            reason="personal_data",
            findings=tuple({"code": f.code.value, "line": f.line} for f in personal),
        )
    if PurePosixPath(path).suffix.lower() == ".json":
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if isinstance(data, dict) and _MOCK_SECTIONS & data.keys():
            filtered, withheld = _filter_mock(data, manifest, catalog, ceiling)
            rendered = json.dumps(filtered, indent=2, ensure_ascii=False) if withheld else text
            return ReleasedFile(path, rendered, tuple(withheld))
    if _app_class(manifest, catalog) > ceiling:
        return ReleasedFile(path, None, reason="above_ceiling")
    return ReleasedFile(path, text)


def manifest_or_none(files: Mapping[str, bytes]) -> Manifest | None:
    """The draft's manifest if it parses (fixtures of a broken app count as highest)."""
    raw = files.get(MANIFEST_FILENAME)
    if raw is None:
        return None
    try:
        return load_manifest(raw.decode("utf-8"))
    except (ManifestError, UnicodeDecodeError):
        return None
