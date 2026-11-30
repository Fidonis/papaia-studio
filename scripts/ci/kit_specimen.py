"""Specimen page ``/_kit/specimen`` of the console from the vendored kit (PLT-83, S-24).

The console serves the kit's reference document of ``/_kit/specimen`` for the
module ``studio`` (German, light; ``pk-conform`` switches the theme on the
page) as the static file ``apps/console/public/_kit/specimen.html``. The file
is rendered from the installed wheel of kit.lock with
``papaia_kit.ui.specimen.specimen_page`` and committed; ``--check`` fails when
it differs from the vendored kit, ``--write`` renders it again after a kit
update.

Usage: uv run --locked python scripts/ci/kit_specimen.py (--check | --write) [--out FILE]
Exit codes: 0 current (or written), 1 stale, 2 usage.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from papaia_kit.ui.specimen import specimen_page

REPO = Path(__file__).resolve().parents[2]
SPECIMEN = REPO / "apps" / "console" / "public" / "_kit" / "specimen.html"


def render() -> str:
    """The reference document of /_kit/specimen for Studio, from the installed kit."""
    return specimen_page(module="studio", lang="de", theme="light")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="fail when the page is stale")
    mode.add_argument("--write", action="store_true", help="render the page again")
    parser.add_argument("--out", type=Path, default=SPECIMEN, help="the page file")
    args = parser.parse_args(argv)
    page = render()
    if args.write:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(page, encoding="utf-8")
        print(f"kit-specimen: wrote {args.out.name}")
        return 0
    try:
        current = args.out.read_text(encoding="utf-8")
    except FileNotFoundError:
        current = None
    if current != page:
        print(
            "kit-specimen: the specimen page differs from the vendored kit; run "
            "uv run --locked python scripts/ci/kit_specimen.py --write",
            file=sys.stderr,
        )
        return 1
    print("kit-specimen: current")
    return 0


if __name__ == "__main__":
    sys.exit(main())
