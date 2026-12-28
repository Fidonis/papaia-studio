# SPDX-License-Identifier: MIT
# Copyright Fidonis GmbH and contributors
"""Record which files are the block runtime (ADR-0089).

The catalog says of a display app that it can only show data. That is true only
when the app runs the unchanged runtime, so the core package lists the SHA-384 of
its files per version (``papaia_studio_core/vetted/block-runtime.json``).
``check_templates.py`` compares the list with the built files; after a change of
``packages/blocks`` or ``packages/sdk``, write it again::

    npm run vendor -w @papaia-studio/templates
    uv run --package papaia-studio-core python templates/scripts/block_runtime.py
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from papaia_studio_core.checks.block_app import RUNTIME_PREFIXES

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "templates" / "block-app"
RECORD = ROOT / "packages/core/src/papaia_studio_core/vetted/block-runtime.json"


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


def is_current() -> bool:
    """Whether the list names the files as they are built now."""
    version, files = built()
    return recorded().get(version) == files


def main() -> int:
    """Write the entry of the current version; released versions stay."""
    version, files = built()
    releases = (recorded() if RECORD.is_file() else {}) | {version: files}
    RECORD.write_text(json.dumps(releases, indent=2) + "\n", encoding="utf-8")
    print(f"{RECORD.relative_to(ROOT)}: {version}, {len(files)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
