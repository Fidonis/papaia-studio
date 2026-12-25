"""The test set of the document check: files, cases and scoring fit together (ADR-0103)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "tests" / "document-check"


def _run(*command: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed commands of this repository
        command, capture_output=True, text=True, check=False, cwd=ROOT
    )


def test_cases_and_files_belong_together() -> None:
    result = _run(sys.executable, str(FOLDER / "make.py"), "--check")
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_set_has_every_kind_of_document() -> None:
    cases = json.loads((FOLDER / "cases.json").read_text("utf-8"))
    assert len(cases) >= 20
    assert {c["language"] for c in cases} == {"de", "en"}
    assert {c["format"] for c in cases} == {"jpg", "pdf", "scan"}
    assert {c["look"] for c in cases} >= {"clean", "skewed", "dark", "hand", "worn"}
    assert any(len(c["pages"]) > 1 for c in cases)
    files = {p.name for p in (FOLDER / "files").iterdir()}
    assert files == {c["file"] for c in cases}


def test_the_rules_alone_miss_nothing_on_the_true_text() -> None:
    result = _run("node", str(FOLDER / "score.mjs"), "--truth")
    assert result.returncode == 0, result.stderr
    assert "misses                      0 of" in result.stdout
    assert "false alarms                2 of" in result.stdout
