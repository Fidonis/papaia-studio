"""Native bundler bindings in the lockfile and in the image installs (PLT-36).

The console bundle is built inside the images with rolldown and lightningcss,
whose code for each platform ships as an optional dependency
(``@rolldown/binding-linux-x64-musl`` and the like). npm installs only the
binding of the platform it runs on and, when one cannot be fetched or unpacked,
skips it without failing; the build then stops much later with "Cannot find
native binding". Two rules keep that out of the release build:

- the lockfile carries a binding of every native package for every platform
  and C library the images install on (``release_images.PLATFORMS``, the C
  library of the Node base image);
- every image step that runs ``npm ci`` keeps optional dependencies and checks
  right after the install that the binding of its platform is present
  (``apps/console/scripts/native-bindings.mjs``).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import release_images as ri

REPO = Path(__file__).resolve().parents[2]
LOCK = REPO / "package-lock.json"
CHECK = "apps/console/scripts/native-bindings.mjs"
DOCKERFILES = sorted(
    path
    for pattern in ("services/*/Dockerfile", "apps/*/Dockerfile", "packages/*/Dockerfile")
    for path in REPO.glob(pattern)
)
# npm settings that drop optional dependencies or install for another platform.
DROPS_OPTIONAL = re.compile(
    r"--no-optional|--omit[= ]optional|npm_config_omit|npm_config_optional|"
    r"--(?:os|cpu|libc)[= ]|npm_config_(?:os|cpu|libc)\b",
    re.IGNORECASE,
)
ARCH = {"linux/amd64": "x64", "linux/arm64": "arm64"}


def _packages(lock: dict[str, Any]) -> dict[str, dict[str, Any]]:
    packages = lock.get("packages")
    assert isinstance(packages, dict), "package-lock.json has no packages map (lockfile v2 or v3)"
    return packages


def _matches(values: list[str] | None, value: str) -> bool:
    """npm's os/cpu/libc rule: no list matches all; `!x` excludes, plain entries include."""
    if not values:
        return True
    if f"!{value}" in values:
        return False
    plain = [v for v in values if not v.startswith("!")]
    return not plain or value in plain


def _resolve(packages: dict[str, dict[str, Any]], dependent: str, name: str) -> str | None:
    """The lockfile path node would load `name` from when required by `dependent`."""
    base = dependent
    while True:
        candidate = f"{base}/node_modules/{name}" if base else f"node_modules/{name}"
        if candidate in packages:
            return candidate
        if not base:
            return None
        cut = base.rfind("/node_modules/")
        base = base[:cut] if cut >= 0 else ""


def native_packages(lock: dict[str, Any]) -> dict[str, list[str]]:
    """Each package whose optional dependencies are bound to an OS or CPU, with their paths."""
    packages = _packages(lock)
    native: dict[str, list[str]] = {}
    for path, meta in packages.items():
        bindings = []
        for name in meta.get("optionalDependencies", {}):
            target = _resolve(packages, path, name)
            if target is not None and (packages[target].get("os") or packages[target].get("cpu")):
                bindings.append(target)
        if bindings:
            native[path] = bindings
    return native


def missing_platforms(lock: dict[str, Any], targets: list[tuple[str, str]]) -> list[str]:
    """`package: linux-<arch>-<libc>` for every native package without a binding there.

    A native package that ships no Linux binding at all (such as a file watcher
    for macOS only) is not loaded on Linux and is left out.
    """
    packages = _packages(lock)
    problems = []
    for path, bindings in sorted(native_packages(lock).items()):
        linux = [b for b in bindings if _matches(packages[b].get("os"), "linux")]
        if not linux:
            continue
        for arch, libc in targets:
            if not any(
                _matches(packages[b].get("cpu"), arch) and _matches(packages[b].get("libc"), libc)
                for b in linux
            ):
                problems.append(f"{path or '<root>'}: linux-{arch}-{libc}")
    return problems


def _instructions(dockerfile: str) -> list[str]:
    """Dockerfile instructions with continuation lines joined and comments dropped."""
    lines = [line for line in dockerfile.splitlines() if not line.lstrip().startswith("#")]
    return [i.strip() for i in re.sub(r"\\\n", " ", "\n".join(lines)).splitlines() if i.strip()]


def _node_images(dockerfile: str) -> list[str]:
    return re.findall(r"^ARG NODE_IMAGE=(\S+)$", dockerfile, re.MULTILINE)


def npm_dockerfiles() -> list[Path]:
    return [p for p in DOCKERFILES if re.search(r"\bnpm (?:ci|install|i)\b", p.read_text("utf-8"))]


def image_targets() -> list[tuple[str, str]]:
    """(cpu, libc) of every platform and Node base image an image runs npm on."""
    libcs: set[str] = set()
    for path in npm_dockerfiles():
        images = _node_images(path.read_text("utf-8"))
        assert images, f"{path.relative_to(REPO)}: runs npm but names no NODE_IMAGE"
        libcs.update("musl" if "alpine" in image else "glibc" for image in images)
    return sorted((ARCH[platform], libc) for platform in ri.PLATFORMS for libc in libcs)


def install_problems(dockerfile: str) -> list[str]:
    """Why the npm installs of a Dockerfile can leave a native binding out unnoticed."""
    problems = []
    instructions = _instructions(dockerfile)
    for at, instruction in enumerate(instructions):
        if DROPS_OPTIONAL.search(instruction):
            problems.append(f"drops optional dependencies: {instruction[:80]}")
        install = re.search(r"\bnpm ci\b", instruction)
        if not instruction.upper().startswith("RUN ") or install is None:
            continue
        if f"node {CHECK}" not in instruction[install.end() :]:
            problems.append(f"npm ci without the binding check after it: {instruction[:80]}")
        if not any(
            i.upper().startswith("COPY ") and "--from=" not in i and CHECK in i.split()
            for i in instructions[:at]
        ):
            problems.append("the binding check is not copied before npm ci")
    return problems


def test_images_run_npm_on_a_known_platform() -> None:
    assert npm_dockerfiles(), "no image runs npm; this test has nothing to guard"
    assert image_targets() == [("arm64", "musl"), ("x64", "musl")]


def test_lockfile_carries_every_image_binding() -> None:
    lock = json.loads(LOCK.read_text("utf-8"))
    native = native_packages(lock)
    assert "node_modules/rolldown" in native, "the bundler is no native package of the lockfile"
    assert "node_modules/lightningcss" in native
    assert missing_platforms(lock, image_targets()) == []


@pytest.mark.parametrize("path", npm_dockerfiles(), ids=lambda p: str(p.relative_to(REPO)))
def test_image_install_keeps_and_checks_the_bindings(path: Path) -> None:
    assert install_problems(path.read_text("utf-8")) == []


def test_binding_check_is_an_image_input() -> None:
    assert (REPO / CHECK).is_file()
    assert any(p == CHECK or CHECK.startswith(f"{p}/") for p in ri.INPUTS)


# --- the rules refuse what they must (synthetic lockfiles and Dockerfiles) ---


def _lock(*bindings: dict[str, Any]) -> dict[str, Any]:
    packages: dict[str, dict[str, Any]] = {
        "": {"name": "root"},
        "node_modules/bundler": {
            "version": "1.0.0",
            "optionalDependencies": {b["name"]: "1.0.0" for b in bindings},
        },
    }
    for b in bindings:
        meta = {k: v for k, v in b.items() if k != "name"}
        packages[f"node_modules/{b['name']}"] = {"version": "1.0.0", "optional": True, **meta}
    return {"lockfileVersion": 3, "packages": packages}


def _binding(cpu: str, libc: str, os: str = "linux") -> dict[str, Any]:
    return {"name": f"@b/{os}-{cpu}-{libc}", "os": [os], "cpu": [cpu], "libc": [libc]}


def test_lockfile_without_the_musl_binding_is_refused() -> None:
    lock = _lock(_binding("x64", "glibc"), _binding("arm64", "glibc"), _binding("arm64", "musl"))
    assert missing_platforms(lock, [("arm64", "musl"), ("x64", "musl")]) == [
        "node_modules/bundler: linux-x64-musl"
    ]


def test_lockfile_with_every_binding_passes() -> None:
    lock = _lock(*(_binding(c, lc) for c in ("x64", "arm64") for lc in ("glibc", "musl")))
    assert missing_platforms(lock, [("arm64", "musl"), ("x64", "musl"), ("x64", "glibc")]) == []


def test_binding_without_libc_serves_every_libc() -> None:
    lock = _lock({"name": "@b/linux-x64", "os": ["linux"], "cpu": ["x64"]})
    assert missing_platforms(lock, [("x64", "musl"), ("x64", "glibc")]) == []
    assert missing_platforms(lock, [("arm64", "musl")]) == [
        "node_modules/bundler: linux-arm64-musl"
    ]


def test_package_without_a_linux_binding_is_left_out() -> None:
    lock = _lock({"name": "watcher", "os": ["darwin"]})
    assert native_packages(lock) == {"node_modules/bundler": ["node_modules/watcher"]}
    assert missing_platforms(lock, [("x64", "musl")]) == []


def test_negated_lists_follow_npm() -> None:
    assert _matches(["!win32"], "linux")
    assert not _matches(["!linux"], "linux")
    assert _matches(None, "linux")
    assert not _matches(["darwin"], "linux")


def test_nested_binding_resolves_like_node() -> None:
    lock = _lock()
    lock["packages"]["node_modules/bundler"]["optionalDependencies"] = {"@b/x": "1.0.0"}
    lock["packages"]["node_modules/bundler/node_modules/@b/x"] = {
        "version": "1.0.0",
        "os": ["linux"],
        "cpu": ["arm64"],
    }
    assert native_packages(lock) == {
        "node_modules/bundler": ["node_modules/bundler/node_modules/@b/x"]
    }
    assert missing_platforms(lock, [("x64", "musl")]) == ["node_modules/bundler: linux-x64-musl"]


GOOD = f"""\
FROM node AS build
COPY package.json package-lock.json ./
COPY {CHECK} apps/console/scripts/
RUN for attempt in 1 2; do \\
      npm ci --ignore-scripts \\
      && node {CHECK} && exit 0; \\
    done; exit 1
"""


def test_checked_install_passes() -> None:
    assert install_problems(GOOD) == []


def test_unchecked_install_is_refused() -> None:
    dockerfile = "FROM node\nCOPY package.json ./\nRUN npm ci --ignore-scripts\n"
    assert install_problems(dockerfile) == [
        "npm ci without the binding check after it: RUN npm ci --ignore-scripts",
        "the binding check is not copied before npm ci",
    ]


@pytest.mark.parametrize(
    "flag",
    ["--omit=optional", "--no-optional", "--libc=glibc", "--cpu=x64", "--os linux"],
)
def test_install_that_drops_optional_dependencies_is_refused(flag: str) -> None:
    dockerfile = GOOD.replace("npm ci --ignore-scripts", f"npm ci --ignore-scripts {flag}")
    assert any(p.startswith("drops optional dependencies") for p in install_problems(dockerfile))


def test_optional_omitted_through_the_environment_is_refused() -> None:
    dockerfile = GOOD.replace(
        "FROM node AS build\n", "FROM node AS build\nENV npm_config_omit=optional\n"
    )
    assert any(p.startswith("drops optional dependencies") for p in install_problems(dockerfile))


def test_check_copied_after_the_install_is_refused() -> None:
    lines = GOOD.splitlines()
    dockerfile = "\n".join([lines[0], lines[1], *lines[3:], lines[2]]) + "\n"
    assert "the binding check is not copied before npm ci" in install_problems(dockerfile)


def test_the_console_is_built_on_the_building_machine_and_nothing_else_is() -> None:
    """Node crashes now and then under emulation; the image itself must keep its own platform."""
    native = "FROM --platform=$BUILDPLATFORM "
    for path in DOCKERFILES:
        lines = path.read_text(encoding="utf-8").splitlines()
        stages = [line for line in lines if line.startswith("FROM ")]
        for stage in stages:
            assert stage.startswith(native) == ("${NODE_IMAGE}" in stage), f"{path}: {stage}"
        assert not stages[-1].startswith(native), path
