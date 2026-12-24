"""Every module a container image imports at run time is in that image.

The images install one workspace member without the development group
(`uv sync --locked --no-dev --no-editable --package <name>`, see the
Dockerfiles). A module that a member imports but does not declare is then
present in the development environment, so every unit test stays green, and
missing in the image, so the service does not start. This check closes that
gap: for each image it exports the locked runtime set exactly as the
Dockerfile installs it and asserts that every third-party module imported by
the source of the member and of its workspace dependencies is provided by a
distribution in that set.
"""

from __future__ import annotations

import ast
import re
import shutil
import subprocess
import sys
import tomllib
from importlib.metadata import packages_distributions
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
UV_SYNC = re.compile(r"uv sync --locked --no-dev --no-editable --package (\S+)")
DOCKERFILES = sorted(
    path
    for pattern in ("packages/*/Dockerfile", "services/*/Dockerfile")
    for path in REPO.glob(pattern)
    # The PostgreSQL image installs no Python.
    if path.parent.name != "postgres"
)


def _normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _image_package(dockerfile: Path) -> str:
    match = UV_SYNC.search(dockerfile.read_text(encoding="utf-8"))
    assert match, f"{dockerfile.relative_to(REPO)} installs no workspace member"
    return match.group(1)


def _member_name(member_dir: Path) -> str:
    data = tomllib.loads((member_dir / "pyproject.toml").read_text(encoding="utf-8"))
    name: str = data["project"]["name"]
    return name


def _runtime_set(package: str) -> tuple[set[str], list[Path]]:
    """Distributions and workspace member directories of the image's install."""
    uv = shutil.which("uv")
    assert uv, "uv is required for the repository tests"
    result = subprocess.run(  # noqa: S603 - fixed arguments, no shell
        [uv, "export", "--frozen", "--no-dev", "--no-hashes", "--no-header", "--package", package],
        cwd=REPO,
        check=True,
        capture_output=True,
        text=True,
    )
    distributions: set[str] = set()
    members: list[Path] = []
    for raw in result.stdout.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("-e "):
            member_dir = (REPO / line.removeprefix("-e ").strip()).resolve()
            members.append(member_dir)
            distributions.add(_normalise(_member_name(member_dir)))
            continue
        if line.startswith("./") and line.endswith(".whl"):
            # A vendored wheel bound by path: <distribution>-<version>-<tags>.whl
            distributions.add(_normalise(Path(line).name.split("-", 1)[0]))
            continue
        distributions.add(_normalise(re.split(r"[=<>;@ \[]", line, maxsplit=1)[0]))
    return distributions, members


def _imported_modules(member_dir: Path) -> set[str]:
    """Top-level names of absolute imports in the member's shipped source."""
    names: set[str] = set()
    for source in (member_dir / "src").rglob("*.py"):
        tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(alias.name.split(".", 1)[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names.add(node.module.split(".", 1)[0])
    return names


def _own_modules(members: list[Path]) -> set[str]:
    return {
        child.name
        for member_dir in members
        for child in (member_dir / "src").iterdir()
        if child.is_dir() and (child / "__init__.py").exists()
    }


def test_every_image_is_checked() -> None:
    assert len(DOCKERFILES) >= 5
    assert REPO / "services" / "control-plane" / "Dockerfile" in DOCKERFILES


@pytest.mark.parametrize(
    "dockerfile", DOCKERFILES, ids=[str(p.parent.relative_to(REPO)) for p in DOCKERFILES]
)
def test_runtime_imports_are_installed_in_the_image(dockerfile: Path) -> None:
    package = _image_package(dockerfile)
    distributions, members = _runtime_set(package)
    assert members, f"{package}: the export names no workspace member"
    providers = packages_distributions()
    own = _own_modules(members)
    missing: dict[str, list[str]] = {}
    for member_dir in members:
        for module in sorted(_imported_modules(member_dir)):
            if module in sys.stdlib_module_names or module in own or module == "__future__":
                continue
            candidates = {_normalise(dist) for dist in providers.get(module, [])}
            assert candidates, f"{package}: no installed distribution provides {module!r}"
            if not candidates & distributions:
                missing.setdefault(module, []).append(str(member_dir.relative_to(REPO)))
    assert not missing, (
        f"{package}: imported at run time but not installed by "
        f"'uv sync --no-dev --package {package}': {missing}"
    )


def test_the_control_plane_image_carries_the_contract_package() -> None:
    distributions, _ = _runtime_set("papaia-studio-control-plane")
    assert "papaia-kit" in distributions
