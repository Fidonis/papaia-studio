"""The Python based images carry the fixed Debian packages (PLT-36-A4).

The digest 935c3c5b... of python:3.12-slim-bookworm ships libpam-modules,
libpam-modules-bin, libpam-runtime and libpam0g 1.5.2-6+deb12u2 with
CVE-2025-6020 (HIGH, fixed in 1.5.2-6+deb12u3), libzstd1 1.5.4+dfsg2-5 with
CVE-2026-124851 and zlib1g 1:1.2.13.dfsg-1 with CVE-2026-85091 (both HIGH,
fixed in +deb12u1), libc6 and libc-bin 2.36-9+deb12u14 with CVE-2026-136270 and
the util-linux packages 2.38.1-5+deb12u3 with CVE-2026-53613 (both HIGH), login and
passwd 1:4.13+dfsg1-1+deb12u2 with CVE-2026-150246 (HIGH); the
scan gate of the workflow "Images" fails on them in
every image whose runtime stage is that base. Either the base is pinned to a
later digest of the same tag, or, while no such digest carries the fixes, the
runtime stage upgrades exactly these eighteen packages to the fixed versions in one
apt step that leaves no package lists behind. Only the runtime stage ships;
the build stage is not part of the image.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
DOCKERFILES = sorted(
    path
    for pattern in ("services/*/Dockerfile", "apps/*/Dockerfile", "packages/*/Dockerfile")
    for path in REPO.glob(pattern)
)
TAG = "python:3.12-slim-bookworm"
VULNERABLE = "sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df"
PAM = ("libpam-modules", "libpam-modules-bin", "libpam-runtime", "libpam0g")
FIXED = "1.5.2-6+deb12u3"
# The other fixed libraries of bookworm-security the step takes, with their versions.
GLIBC = "2.36-9+deb12u15"
UTIL_LINUX = "2.38.1-5+deb12u4"
SHADOW = "1:4.13.1+dfsg1-0+deb12u1"
LIBRARIES = {
    "libzstd1": "1.5.4+dfsg2-5+deb12u1",
    "zlib1g": "1:1.2.13.dfsg-1+deb12u1",
    "libc6": GLIBC,
    "libc-bin": GLIBC,
    "bsdutils": f"1:{UTIL_LINUX}",
    "libblkid1": UTIL_LINUX,
    "libmount1": UTIL_LINUX,
    "libsmartcols1": UTIL_LINUX,
    "libuuid1": UTIL_LINUX,
    "mount": UTIL_LINUX,
    "util-linux": UTIL_LINUX,
    "util-linux-extra": UTIL_LINUX,
    "login": SHADOW,
    "passwd": SHADOW,
}
PYTHON_BASED = {
    "packages/builder-mcp/Dockerfile",
    "services/app-host/Dockerfile",
    "services/control-plane/Dockerfile",
    "services/demo-connector/Dockerfile",
    "services/gateway/Dockerfile",
}
ARG = re.compile(
    r"^ARG PYTHON_IMAGE=(?P<image>[^\s@]+)@(?P<digest>sha256:[0-9a-f]{64})\s*$", re.MULTILINE
)


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _python_based() -> list[Path]:
    return [path for path in DOCKERFILES if "ARG PYTHON_IMAGE=" in _text(path)]


def _base(path: Path) -> tuple[str, str]:
    found = [(match["image"], match["digest"]) for match in ARG.finditer(_text(path))]
    assert len(found) == 1, f"{path}: {found}"
    return found[0]


def _runtime_stage(path: Path) -> str:
    """The last stage, from its FROM line to the end; it must be the Python base."""
    source = _text(path)
    starts = [match.start() for match in re.finditer(r"^FROM ", source, re.MULTILINE)]
    assert starts, f"{path}: no FROM"
    stage = source[starts[-1] :]
    assert stage.startswith("FROM ${PYTHON_IMAGE}\n"), f"{path}: the runtime stage is not Python"
    return stage


def _runs(stage: str) -> list[str]:
    """Every RUN instruction of a stage with its continuation lines joined."""
    joined = re.sub(r"\\\n", " ", stage)
    return [line for line in joined.splitlines() if line.startswith("RUN ")]


def _upgrade_step(stage: str) -> str | None:
    steps = [s for s in _runs(stage) if "apt-get install" in s and "--only-upgrade" in s]
    assert len(steps) <= 1, steps
    return steps[0] if steps else None


def _ids(paths: list[Path]) -> list[str]:
    return [str(path.relative_to(REPO)) for path in paths]


def test_the_python_based_images_are_the_five_known_ones() -> None:
    assert set(_ids(_python_based())) == PYTHON_BASED


@pytest.mark.parametrize("path", _python_based(), ids=_ids(_python_based()))
def test_the_base_keeps_the_python_tag(path: Path) -> None:
    image, _ = _base(path)
    assert image == TAG


@pytest.mark.parametrize("path", _python_based(), ids=_ids(_python_based()))
def test_the_image_does_not_keep_the_vulnerable_pam_packages(path: Path) -> None:
    _, digest = _base(path)
    if digest != VULNERABLE:
        return
    step = _upgrade_step(_runtime_stage(path))
    assert step is not None, f"{path}: the vulnerable base needs the pam upgrade at run time"
    packages = re.findall(r"\b(libpam[\w.+-]*)=(\S+)", step)
    assert sorted(packages) == sorted((name, FIXED) for name in PAM)
    libraries = dict(re.findall(r"\s([a-z0-9][\w.+-]*)=(\S+)", step.split("--only-upgrade", 1)[1]))
    assert {name: libraries.get(name) for name in LIBRARIES} == LIBRARIES


@pytest.mark.parametrize("path", _python_based(), ids=_ids(_python_based()))
def test_the_upgrade_step_installs_nothing_else_and_cleans_up(path: Path) -> None:
    step = _upgrade_step(_runtime_stage(path))
    if step is None:
        return
    assert "--no-install-recommends" in step
    assert re.findall(r"\s([a-z0-9][\w.+-]*)=\S", step.split("--only-upgrade", 1)[1]) == [
        *PAM,
        *LIBRARIES,
    ]
    assert "rm -rf /var/lib/apt/lists/*" in step


@pytest.mark.parametrize("path", _python_based(), ids=_ids(_python_based()))
def test_the_upgrade_step_names_the_cve_and_goes_with_the_next_re_pin(path: Path) -> None:
    stage = _runtime_stage(path)
    if _upgrade_step(stage) is None:
        return
    index = stage.index("--only-upgrade")
    before = stage[: stage.rindex("RUN ", 0, index)].splitlines()
    comment: list[str] = []
    while before and before[-1].startswith("#"):
        comment.insert(0, before.pop())
    text = " ".join(comment)
    assert "CVE-2025-6020" in text
    assert "CVE-2026-124851" in text and "CVE-2026-85091" in text
    assert "CVE-2026-136270" in text and "CVE-2026-53613" in text
    assert "CVE-2026-150246" in text
    assert "re-pin" in text


@pytest.mark.parametrize("path", _python_based(), ids=_ids(_python_based()))
def test_the_build_stage_does_not_upgrade(path: Path) -> None:
    """The fix belongs where the image ships from; the build stage stays as it is."""
    source = _text(path)
    runtime = _runtime_stage(path)
    assert "--only-upgrade" not in source[: len(source) - len(runtime)]


@pytest.mark.parametrize("path", _python_based(), ids=_ids(_python_based()))
def test_the_upgrade_step_leaves_no_dated_log(path: Path) -> None:
    """A log with the time of the build gives every build another digest."""
    step = _upgrade_step(_runtime_stage(path))
    if step is None:
        return
    removed = step.split("rm -rf", 1)[1].split()
    logs = {"/var/log/apt", "/var/log/dpkg.log", "/var/log/alternatives.log"}
    assert logs <= set(removed)
