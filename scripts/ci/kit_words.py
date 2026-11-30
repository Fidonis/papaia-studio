"""Wording check with the word list of the contract package (PLT-27).

Runs ``papaia_kit.repo.scan_files`` (every tracked and new file, lock files
and binaries excluded) and leaves out only the vetted third-party libraries
vendored byte for byte under ``templates/vendor-libs/<name>@<version>/``
(ADR-0045). Those files are pinned by SHA-384 and cannot be edited; their
code uses an ordinary CSS and DOM word that the list denies.

Usage: uv run --locked python scripts/ci/kit_words.py [--root PATH]
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from papaia_kit.repo import Finding, scan_files

# templates/vendor-libs/<name>@<major>.<minor>.<patch>/..., as pinned by the
# vendored-library manifest; any other directory is scanned.
VENDORED_LIBRARY = re.compile(r"^templates/vendor-libs/[a-z0-9][a-z0-9._-]*@\d+\.\d+\.\d+/")


def scan(root: Path) -> list[Finding]:
    """Findings of the contract package's word list outside vendored libraries."""
    return [f for f in scan_files(root) if not VENDORED_LIBRARY.match(f.location)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    findings = scan(args.root.resolve())
    for finding in findings:
        print(f"  {finding.location}: {finding.message}", file=sys.stderr)
    if findings:
        print(f"{len(findings)} denied term(s)", file=sys.stderr)
        return 1
    print("words: no denied terms")
    return 0


if __name__ == "__main__":
    sys.exit(main())
