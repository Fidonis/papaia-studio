"""Generate or verify the committed manifest JSON Schema.

Usage::

    python -m papaia_studio_core.gen_schema           # verify (exit 1 on drift)
    python -m papaia_studio_core.gen_schema --write   # regenerate

The schema in ``schema/manifest.v1.json`` is published for editor tooling and
external validators. It is generated from the pydantic models so that the
two can never disagree; CI runs the verification through the test suite.
"""

from __future__ import annotations

import sys
from pathlib import Path

from papaia_studio_core.manifest import render_manifest_json_schema

__all__ = ["SCHEMA_PATH", "main"]

SCHEMA_PATH = Path(__file__).resolve().parent / "schema" / "manifest.v1.json"


def main(argv: list[str] | None = None) -> int:
    """Entry point; returns the process exit code."""
    args = sys.argv[1:] if argv is None else argv
    expected = render_manifest_json_schema()
    if "--write" in args:
        SCHEMA_PATH.parent.mkdir(parents=True, exist_ok=True)
        SCHEMA_PATH.write_text(expected, encoding="utf-8")
        return 0
    current = SCHEMA_PATH.read_text(encoding="utf-8") if SCHEMA_PATH.exists() else ""
    if current != expected:
        sys.stderr.write(f"{SCHEMA_PATH.name} is out of date; run with --write\n")
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
