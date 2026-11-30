"""Wording check with the word list of the contract package (PLT-27).

The list and the allowed contexts come from ``papaia_kit.repo``. The only
paths left out are the vetted third-party libraries vendored byte for byte
under ``templates/vendor-libs/<name>@<version>/`` (ADR-0045): they are pinned
by SHA-384 and cannot be edited.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import kit_words

# Assembled at runtime so that this file passes the check it tests.
DENIED = "".join(["cur", "sor"])


def _repo(root: Path, files: dict[str, str]) -> Path:
    subprocess.run(["git", "init", "-q", str(root)], check=True)  # noqa: S603, S607
    for rel, body in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    return root


def test_denied_term_in_own_code_is_reported(tmp_path: Path) -> None:
    root = _repo(tmp_path, {"apps/console/src/a.ts": f"const label = '{DENIED} tool';\n"})
    findings = kit_words.scan(root)
    assert [f.location for f in findings] == ["apps/console/src/a.ts:1"]


def test_vendored_library_is_left_out(tmp_path: Path) -> None:
    root = _repo(
        tmp_path,
        {
            "templates/vendor-libs/uplot@1.6.31/uPlot.esm.js": f"let {DENIED} = null;\n",
            "templates/vendor-libs/README.md": f"the {DENIED} tool\n",
            "templates/other/uplot@1.6.31/x.js": f"let {DENIED} = null;\n",
        },
    )
    locations = sorted(f.location for f in kit_words.scan(root))
    assert locations == ["templates/other/uplot@1.6.31/x.js:1", "templates/vendor-libs/README.md:1"]


def test_main_fails_on_findings(tmp_path: Path) -> None:
    root = _repo(tmp_path, {"README.md": f"{DENIED}\n"})
    assert kit_words.main(["--root", str(root)]) == 1
    clean = _repo(tmp_path / "clean", {"README.md": "plain words\n"})
    assert kit_words.main(["--root", str(clean)]) == 0
