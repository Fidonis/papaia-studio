"""No file names a kit version other than the vendored release (PLT-37).

Kit 0.1.0 is the first public kit release. The internal milestones before it
were never published, so a reference to one of them (a version, a vendored
path, a ``/_kit/<version>/`` URL, a pin, the commit or a digest of such a
build) would point to nothing a user can obtain. This check reads every
tracked text file and every tracked path:

- a line that names the kit (``kit``, ``papaia-kit``, ``@papaia/kit``,
  ``/_kit/``, "contract package") must not name a version other than the one
  in kit.lock within the same stretch of text;
- no line names the commit or a digest of an internal kit build;
- no tracked path names another kit version.

``CHANGELOG.md`` files keep their history: only their ``[Unreleased]`` part
(the text before the first released version) is read. Fixtures
that need a version that is not the vendored one are listed in ALLOWED by path
and exact text.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tomllib
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SELF = Path(__file__).resolve().relative_to(REPO).as_posix()
KIT_VERSION = tomllib.loads((REPO / "kit.lock").read_text(encoding="utf-8"))["version"]

# A word that names the kit; ``plugin-kit`` (an ESLint package) does not.
_KIT = re.compile(r"(?i)(?<!plugin-)(?<![a-z])kit(?![a-z])|contract package")
_VERSION = re.compile(r"(?<![\w.])v?(\d+\.\d+\.\d+)(?![\w.]*\d)")
_PATH_VERSION = re.compile(r"papaia[-_]kit[-_/](\d+\.\d+\.\d+)|_kit/(\d+\.\d+\.\d+)")
# The heading of a released version in a changelog.
_RELEASED = re.compile(r"^## \[\d+\.\d+\.\d+\]", re.MULTILINE)
# How far before and after the kit word a version still belongs to it.
WINDOW = 60

# The commits and digests of kit builds that were vendored before the kit
# release v0.1.0 (commit of the internal 0.2.2 and of the internal 0.1.0, their
# wheel and npm package digests; then the superseded 0.1.0 build that the final
# 0.1.0 replaced by owner decision of 25.11.2026: its commit, wheel and npm
# package; then the final 0.1.0 build before the tag, which the release v0.1.0
# replaced: its commit, wheel and npm package).
INTERNAL = (
    "f45bf964422eecaa42f17c3bf2603f5099b747e2",
    "0e00311d9089f5ca6ffb5ca65a9a3ba338d0b424",
    "9e54c6db9d7ec8bcef5e9e5548e9cde81ecda40065677dae351875bcb575a250",
    "e91a2dd05a11b138c0328badb325f7ae0ab5a72791aeeac89e3dd4bb67330862",
    "a066e41e25137b5d46adcd0cf17287dc89c470e3a5862df51489e1ea5ec3beab",
    "0ce412759e840ce6f8dfce0c6ad14e7180ac8a55",
    "6ce3870703605ec0a710256abe74d94c29e2f8bbac681294477471ef36419299",
    "4925ab93bfe883623cd37ac314dff00dc655d2944dbc10ebc70d540f287e9c5d",
    "849e344064472d94a5c934170f58162ef296c94c",
    "7ecccf90d47cce795a5b07712f9f4806839dcd0211aba71bf2f16eb6e7b1211e",
    "775af0d2b0d3332a67dbd91595a508401ba475177502f03d54403758735e23e6",
)
# A commit is also named by its short form (git's default of seven characters).
_COMMITS = tuple(c for c in INTERNAL if len(c) == 40)
_SHORT = re.compile(r"(?<![0-9a-f])[0-9a-f]{7,39}(?![0-9a-f])")


def names_an_internal_build(line: str) -> bool:
    """Whether a line names the commit (in full or short) or a digest of an internal build."""
    if any(digest in line for digest in INTERNAL):
        return True
    return any(c.startswith(m.group()) for m in _SHORT.finditer(line) for c in _COMMITS)


# Fixtures that name a version that is not the vendored one, by path and exact
# text: the gateway refuses kit files of an unknown version.
ALLOWED = {
    ("services/gateway/tests/test_console_frame.py", '"/_kit/0.0.1/css/papaia-kit.css",'),
}


def _tracked() -> list[str]:
    git = shutil.which("git")
    assert git is not None, "git not found"
    out = subprocess.run(  # noqa: S603 - resolved git, fixed arguments
        [git, "-C", str(REPO), "ls-files", "-z"], check=True, capture_output=True
    ).stdout
    return [p for p in out.decode("utf-8").split("\0") if p]


def _text(path: str) -> str | None:
    try:
        return (REPO / path).read_text(encoding="utf-8")
    except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
        return None


def kit_versions_in(line: str) -> set[str]:
    """The versions named next to a kit word in one line."""
    found: set[str] = set()
    for word in _KIT.finditer(line):
        window = line[max(0, word.start() - WINDOW) : word.end() + WINDOW]
        found.update(_VERSION.findall(window))
    for match in _PATH_VERSION.finditer(line):
        found.update(v for v in match.groups() if v)
    return found


def findings(
    paths: list[str], read: Callable[[str], str | None] = _text, version: str = KIT_VERSION
) -> list[str]:
    """Every line or path that names a kit version other than ``version``."""
    out: list[str] = []
    for path in paths:
        out += [f"{path}: path names kit {v}" for v in _path_versions(path) if v != version]
        if path == SELF:
            continue
        text = read(path)
        if text is None:
            continue
        if Path(path).name == "CHANGELOG.md":
            text = _RELEASED.split(text, maxsplit=1)[0]
        for number, line in enumerate(text.splitlines(), 1):
            if (path, line.strip()) in ALLOWED:
                continue
            other = sorted(v for v in kit_versions_in(line) if v != version)
            if other:
                out.append(f"{path}:{number}: names kit {', '.join(other)}")
            if names_an_internal_build(line):
                out.append(f"{path}:{number}: names an internal kit build")
    return out


def _path_versions(path: str) -> set[str]:
    return {v for m in _PATH_VERSION.finditer(path) for v in m.groups() if v}


def test_no_file_names_another_kit_version() -> None:
    assert findings(_tracked()) == []


def test_the_allowed_fixtures_still_exist() -> None:
    for path, text in ALLOWED:
        lines = [line.strip() for line in (REPO / path).read_text(encoding="utf-8").splitlines()]
        assert text in lines, f"{path}: stale allow-list entry"


def test_the_check_finds_versions_pins_paths_and_builds() -> None:
    texts = {
        "a.md": "Kit 9.8.7 adds the halt guard.",
        "b.toml": '"papaia-kit==9.8.7",',
        "c.html": '<link rel="stylesheet" href="/_kit/9.8.7/css/papaia-kit.css" />',
        "d.md": "The contract package 9.8.7 declares MIT.",
        "e.lock": f'commit = "{INTERNAL[0]}"',
        "h.md": f"the kit's release build of commit `{INTERNAL[5][:7]}`",
        "i.md": f"Wheel digest {INTERNAL[6]}.",
        "j.md": "Commit b0d9d81 of the kit release v0.1.0.",
        "k.md": f"The final 0.1.0 build of commit `{INTERNAL[8][:7]}` before the tag.",
        "vendor/papaia-kit/9.8.7/papaia_kit-9.8.7-py3-none-any.whl": "",
        "CHANGELOG.md": "## [Unreleased]\n- Kit 0.1.0.\n## [1.0.0] - 2026-01-01\n- Kit 9.8.7.",
        "x/CHANGELOG.md": "## [Unreleased]\n\n- Kit 9.8.7 in the console.\n",
        "f.md": "Kit 0.1.0 in the console.",
        "g.md": "The lint plugin @eslint/plugin-kit 9.8.7.",
    }
    found = findings(list(texts), read=texts.get, version="0.1.0")
    assert [f.split(":")[0] for f in found] == [
        "a.md",
        "b.toml",
        "c.html",
        "d.md",
        "e.lock",
        "h.md",
        "i.md",
        "k.md",
        "vendor/papaia-kit/9.8.7/papaia_kit-9.8.7-py3-none-any.whl",
        "x/CHANGELOG.md",
    ]
