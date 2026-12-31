# SPDX-License-Identifier: MIT
# Copyright Fidonis GmbH and contributors
"""Record which files are the block runtime (ADR-0089, ADR-0119).

The catalog says of a display app that it can only show data. That is true only
when the app runs the unchanged runtime, so the core package lists the SHA-384 of
its files per version (``papaia_studio_core/vetted/block-runtime.json``).

Apps keep the runtime they were built with. To tell an earlier vetted copy from
code changed by hand, every build that a later one replaces moves into
``papaia_studio_core/vetted/block-runtime-history.json``; it never leaves that list
again. The same file carries the lines of ``packages/blocks/CHANGELOG.md`` that the
console shows when owners bring the current runtime into an app.

``check_templates.py`` compares both files with the built runtime and the change
list; after a change of ``packages/blocks``, ``packages/sdk`` or the change list,
write them again::

    npm run vendor -w @papaia-studio/templates
    uv run --package papaia-studio-core python templates/scripts/block_runtime.py
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

from papaia_studio_core.block_runtime import RUNTIME_PREFIXES, UNRELEASED, build_id

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "templates" / "block-app"
VETTED = ROOT / "packages/core/src/papaia_studio_core/vetted"
RECORD = VETTED / "block-runtime.json"
HISTORY = VETTED / "block-runtime-history.json"
CHANGELOG = ROOT / "packages" / "blocks" / "CHANGELOG.md"

_SECTION = re.compile(r"^## \[(?P<name>[^\]]+)\]")


def built() -> tuple[str, dict[str, str]]:
    """Version and digests of the runtime vendored into the block-app template."""
    version = (TEMPLATE / RUNTIME_PREFIXES[0] / "VERSION").read_text(encoding="utf-8").strip()
    files = {
        path.relative_to(TEMPLATE).as_posix(): hashlib.sha384(path.read_bytes()).hexdigest()
        for prefix in RUNTIME_PREFIXES
        for path in sorted((TEMPLATE / prefix).glob("*.js"))
    }
    return version, files


def recorded() -> dict[str, dict[str, str]]:
    """The committed list, by version."""
    data: dict[str, dict[str, str]] = json.loads(RECORD.read_text(encoding="utf-8"))
    return data


def history() -> dict[str, Any]:
    """The committed superseded builds and change list."""
    if not HISTORY.is_file():
        return {"superseded": [], "changes": {}}
    data: dict[str, Any] = json.loads(HISTORY.read_text(encoding="utf-8"))
    return data


def changelog() -> dict[str, list[str]]:
    """Lines of ``packages/blocks/CHANGELOG.md`` per section (a line may wrap)."""
    sections: dict[str, list[str]] = {}
    current: list[str] | None = None
    for raw in CHANGELOG.read_text(encoding="utf-8").splitlines():
        heading = _SECTION.match(raw)
        if heading:
            current = sections.setdefault(heading["name"], [])
        elif current is not None and raw.startswith("- "):
            current.append(raw[2:].strip())
        elif current is not None and raw.startswith("  ") and current:
            current[-1] = f"{current[-1]} {raw.strip()}"
    if UNRELEASED not in sections:
        raise SystemExit(f"{CHANGELOG.relative_to(ROOT)} has no section [{UNRELEASED}]")
    return sections


def _superseded(
    old: dict[str, dict[str, str]], new: dict[str, dict[str, str]], kept: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """``kept`` plus every build of ``old`` that ``new`` no longer names."""
    names = {build_id(files) for files in new.values()}
    result = list(kept)
    seen = {build_id(b["files"]) for b in result}
    for version, files in old.items():
        key = build_id(files)
        if key not in names and key not in seen:
            result.append({"version": version, "files": files})
            seen.add(key)
    return [b for b in result if build_id(b["files"]) not in names]


def is_current() -> bool:
    """Whether both lists name the files as they are built now, with the change list."""
    version, files = built()
    if recorded().get(version) != files:
        return False
    return history().get("changes") == changelog()


def main() -> int:
    """Write the entry of the current version; released versions and replaced builds stay."""
    version, files = built()
    old = recorded() if RECORD.is_file() else {}
    releases = old | {version: files}
    RECORD.write_text(json.dumps(releases, indent=2) + "\n", encoding="utf-8")
    past = history()
    document = {
        "superseded": _superseded(old, releases, list(past.get("superseded", []))),
        "changes": changelog(),
    }
    HISTORY.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    print(
        f"{RECORD.relative_to(ROOT)}: {version}, {len(files)} files; "
        f"{len(document['superseded'])} earlier builds"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
