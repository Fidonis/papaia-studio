"""Shared helpers for the repository tests (CI definition and repository checks).

``tests/repo`` is not a workspace member, and pytest runs in importlib mode,
so the CI scripts under ``scripts/ci`` and the release tooling under
``scripts`` are put on ``sys.path`` here to make them importable from every
test file.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "ci"))
sys.path.insert(0, str(REPO / "scripts"))
