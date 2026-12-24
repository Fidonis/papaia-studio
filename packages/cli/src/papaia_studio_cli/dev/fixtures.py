"""Mock gateway data for ``papaia-studio dev``.

The shell page of the local runner answers SDK calls with
``createMockTransport`` from ``@papaia-studio/sdk/mock``. This module assembles its
fixture object (format: ``MockFixtures`` in the SDK) from

1. every ``fixtures/*.json`` file of the app that is a JSON object, in file
   name order: the sections ``data``, ``views`` and ``store`` are merged key by
   key, other keys are replaced by later files;
2. an optional file of recorded responses (``papaia-studio dev --fixtures``),
   merged last with the same rules;
3. the manifest: ``scopes`` (so undeclared calls fail with ``undeclared``
   exactly as in the gateway), ``app`` (slug and name), an empty table for
   each declared store table that has no seed rows, and ``columns`` (the column
   types, so that figures over a wrong column fail as in the gateway).

Fixtures must contain synthetic data only (VER-09); ``papaia-studio check`` scans
them. Problems are collected as messages for the shell instead of stopping the
runner, so a typo in a fixture does not end a development session.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from papaia_studio_core.manifest import MANIFEST_FILENAME, Manifest, ManifestError, load_manifest
from papaia_studio_core.scopes import format_scope, scopes_from_manifest

__all__ = ["FIXTURE_DIR", "MAX_FIXTURE_BYTES", "DevState", "load_dev_state"]

FIXTURE_DIR: Final = "fixtures"
MAX_FIXTURE_BYTES: Final = 5 * 1024 * 1024
_MERGED_SECTIONS: Final = ("data", "views", "store")


@dataclass(frozen=True, slots=True)
class DevState:
    """Everything the shell page needs for one (re)load of the app."""

    manifest: Manifest | None
    fixtures: dict[str, Any]
    problems: tuple[str, ...] = field(default_factory=tuple)

    @property
    def entry(self) -> str:
        """Entry document of the app."""
        return self.manifest.spec.entry if self.manifest is not None else "index.html"

    def to_config(self, app_origin: str) -> dict[str, Any]:
        """JSON served to the shell page as ``/_dev/config.json``."""
        app = self.fixtures.get("app") or {
            "slug": "app",
            "name": "App",
            "version": "dev",
            "status": "draft",
        }
        return {
            "app_origin": app_origin,
            "entry": self.entry,
            "app": app,
            "scopes": self.fixtures.get("scopes", []),
            "fixtures": self.fixtures,
            "problems": list(self.problems),
        }


def _merge(target: dict[str, Any], source: dict[str, Any]) -> None:
    for key, value in source.items():
        if key in _MERGED_SECTIONS and isinstance(value, dict):
            section = target.get(key)
            merged = dict(section) if isinstance(section, dict) else {}
            merged.update(value)
            target[key] = merged
        else:
            target[key] = value


def _read_json(path: Path, label: str, problems: list[str]) -> dict[str, Any] | None:
    try:
        if path.is_symlink() or not path.is_file():
            problems.append(f"{label}: not a regular file, ignored.")
            return None
        if path.stat().st_size > MAX_FIXTURE_BYTES:
            problems.append(f"{label}: larger than 5 MiB, ignored.")
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        problems.append(f"{label}: cannot be read ({exc.__class__.__name__}).")
        return None
    except json.JSONDecodeError as exc:
        problems.append(f"{label}: invalid JSON at line {exc.lineno}.")
        return None
    if not isinstance(data, dict):
        problems.append(f"{label}: must contain a JSON object, ignored.")
        return None
    return data


def load_dev_state(app_dir: Path, recorded: Path | None = None) -> DevState:
    """Read manifest and fixtures of ``app_dir``; never raises for content problems."""
    problems: list[str] = []
    manifest: Manifest | None = None
    manifest_path = app_dir / MANIFEST_FILENAME
    try:
        manifest = load_manifest(manifest_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        problems.append(f"{MANIFEST_FILENAME} is missing; serving index.html without scopes.")
    except (OSError, UnicodeDecodeError):
        problems.append(f"{MANIFEST_FILENAME} cannot be read.")
    except ManifestError as exc:
        first = exc.issues[0] if exc.issues else None
        where = f" (line {first.line})" if first is not None and first.line else ""
        problems.append(f"{MANIFEST_FILENAME} is not valid{where}; run 'papaia-studio check'.")

    fixtures: dict[str, Any] = {}
    fixture_dir = app_dir / FIXTURE_DIR
    if fixture_dir.is_dir() and not fixture_dir.is_symlink():
        for path in sorted(fixture_dir.glob("*.json")):
            data = _read_json(path, f"{FIXTURE_DIR}/{path.name}", problems)
            if data is not None:
                _merge(fixtures, data)
    if recorded is not None:
        data = _read_json(recorded, str(recorded), problems)
        if data is not None:
            _merge(fixtures, data)

    if manifest is not None:
        scopes = sorted(format_scope(scope) for scope in scopes_from_manifest(manifest))
        fixtures.setdefault("scopes", scopes)
        fixtures.setdefault(
            "app",
            {
                "slug": manifest.metadata.slug,
                "name": manifest.metadata.name,
                "version": "dev",
                "status": "draft",
            },
        )
        store = fixtures.get("store")
        tables = dict(store) if isinstance(store, dict) else {}
        for table in manifest.spec.store.tables:
            tables.setdefault(table.name, [])
        if tables:
            fixtures["store"] = tables
            fixtures.setdefault(
                "columns",
                {
                    table.name: {column.name: column.type.value for column in table.columns}
                    for table in manifest.spec.store.tables
                },
            )
    return DevState(manifest, fixtures, tuple(problems))
