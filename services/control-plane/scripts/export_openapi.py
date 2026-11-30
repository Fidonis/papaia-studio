"""Write ``services/control-plane/openapi.json`` from the application code."""

from __future__ import annotations

import json
from pathlib import Path

from papaia_studio_control_plane.openapi import openapi_document

TARGET = Path(__file__).resolve().parents[1] / "openapi.json"


def main() -> None:
    """Export the document (sorted keys, two-space indent, trailing newline)."""
    TARGET.write_text(
        json.dumps(openapi_document(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
