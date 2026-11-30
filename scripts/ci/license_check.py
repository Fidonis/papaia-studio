"""The project licence of papaia Studio is MIT, everywhere (ADR-0083, PLT-40-A5).

Checks, on every pull request (`make check-project-license`), over the files
git tracks:

- `LICENSE` is the MIT text with the Fidonis copyright line, and there is no
  project `NOTICE` (MIT has none);
- the third-party listing (`THIRD_PARTY_LICENSES.md`) exists and names every
  vendored licence file by its path;
- every `pyproject.toml` with a `[project]` table, every `package.json` and the
  workspace entries of the npm lock files declare `MIT`;
- the Helm chart's `license` field and `artifacthub.io/license` annotation are
  `MIT`;
- every published Dockerfile labels the image `org.opencontainers.image.licenses="MIT"`
  and copies `LICENSE` and the listing into `/usr/share/doc/papaia-studio/`;
- every `SPDX-License-Identifier` in a project file is `MIT`; vendored
  third-party files keep their own header;
- no project file names Apache-2.0 as a licence, except the third-party
  listings, the dependency licence policy and the decision records that
  document the change (`WORDING_ALLOWED`).

Exit code 0 when nothing is found, 1 otherwise; findings go to stdout.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

PROJECT_LICENSE = "MIT"
COPYRIGHT = "Copyright (c) 2026 Fidonis GmbH and contributors"
NOTICES = "THIRD_PARTY_LICENSES.md"
CHART = "deploy/helm/papaia-studio/Chart.yaml"
CHART_ANNOTATION = "artifacthub.io/license"
DOC_DIR = "/usr/share/doc/papaia-studio/"
PUBLISHED_DOCKERFILE_GLOBS = (
    "services/*/Dockerfile",
    "apps/console/Dockerfile",
    "packages/builder-mcp/Dockerfile",
)

_MIT_BODY = """\
Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

# Third-party material shipped as files. It keeps its own licence and header and
# must be named in the listing (`NOTICES`).
VENDORED = (
    re.compile(r"vendor/"),
    re.compile(r"templates/vendor-libs/(?:@[^/]+/)?[^/@]+@[^/]+/"),
    re.compile(r"apps/console/src/components/icons/LICENSE\.lucide$"),
)
# Licence files of vendored material. The kit wheels under vendor/ carry their
# own metadata and are listed with the dependencies, not as loose files.
VENDORED_LICENSE = re.compile(r"(?:^|/)(?:LICEN[CS]E|COPYING)[^/]*$")

# Files that may name Apache-2.0: they speak about third-party licences or about
# the change itself, never about the licence of this project.
WORDING_ALLOWED = {
    NOTICES: "third-party listing",
    "license-exceptions.toml": "licence exceptions of dependencies",
    "templates/vendor-libs/README.md": "listing of the vendored template libraries",
    "packages/core/src/papaia_studio_core/vetted/libraries.yaml": "vetted libraries, licences",
    "packages/core/src/papaia_studio_core/checks/dependencies.py": "licence policy of app deps",
    "packages/core/tests/test_checks_dependencies.py": "tests of the dependency licence policy",
    "package-lock.json": "lock file: licences of dependencies",
    "scripts/design/package-lock.json": "lock file: licences of dependencies",
    "uv.lock": "lock file: licences of dependencies",
    "CHANGELOG.md": "history, records the change",
    "docs/adr/0004-license-apache-2.md": "superseded decision",
    "docs/adr/0075-dependency-license-check-and-weak-copyleft-exceptions.md": "dependency licences",
    "docs/adr/0083-license-mit.md": "decision that replaces ADR-0004",
    "scripts/ci/license_check.py": "this check",
    "tests/repo/test_license_check.py": "tests of this check",
}
APACHE = re.compile(
    r"Apache[- ]2(?:\.0)?\b|Apache License|Apache Software License|apache\.org/licenses",
    re.IGNORECASE,
)
_SPDX_ID = r"[^\s*/>`'\"]+"
SPDX = re.compile(rf"SPDX-License-Identifier:\s*({_SPDX_ID}(?:\s+(?:AND|OR|WITH)\s+{_SPDX_ID})*)")
IMAGE_LICENSE = re.compile(r'org\.opencontainers\.image\.licenses="([^"]*)"')


class CheckError(Exception):
    """The tree cannot be listed; no finding can be trusted."""


def license_text() -> str:
    """The expected `LICENSE`: MIT with the Fidonis copyright line."""
    return f"MIT License\n\n{COPYRIGHT}\n\n{_MIT_BODY}"


def tracked_files(root: Path) -> list[str]:
    """Paths git tracks (or has staged) under `root`, POSIX style, sorted."""
    git = shutil.which("git")
    if git is None:
        raise CheckError("git not found")
    result = subprocess.run(  # noqa: S603 - resolved git, fixed arguments
        [git, "-C", str(root), "ls-files", "-z", "--cached"],
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise CheckError(f"git ls-files failed: {result.stderr.decode(errors='replace').strip()}")
    names = (name for name in result.stdout.decode("utf-8").split("\0") if name)
    return sorted(name for name in names if (root / name).is_file())


def is_vendored(relative: str) -> bool:
    return any(pattern.match(relative) for pattern in VENDORED)


def _read(root: Path, relative: str) -> str | None:
    try:
        return (root / relative).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


# --- LICENSE, NOTICE and the third-party listing -----------------------------------


def license_findings(root: Path, files: list[str]) -> list[str]:
    findings: list[str] = []
    text = _read(root, "LICENSE")
    if text is None:
        findings.append("LICENSE: missing")
    elif text.replace("\r\n", "\n").rstrip() != license_text().rstrip():
        findings.append(f"LICENSE: not the MIT text with '{COPYRIGHT}'")
    if "NOTICE" in files:
        findings.append(
            "NOTICE: the project has no NOTICE under MIT; third-party notices go to " + NOTICES
        )
    listing = _read(root, NOTICES)
    if listing is None:
        findings.append(f"{NOTICES}: missing")
        return findings
    for relative in files:
        loose_vendored_license = (
            is_vendored(relative)
            and VENDORED_LICENSE.search(relative) is not None
            and not relative.startswith("vendor/")
        )
        if loose_vendored_license and f"`{relative}`" not in listing:
            findings.append(f"{NOTICES}: does not name the vendored licence file `{relative}`")
    return findings


# --- package metadata, chart and images ---------------------------------------------


def package_files(root: Path, files: list[str] | None = None) -> list[str]:
    """Every project `pyproject.toml` with a `[project]` table and every `package.json`."""
    found: list[str] = []
    for relative in files if files is not None else tracked_files(root):
        if is_vendored(relative):
            continue
        name = PurePosixPath(relative).name
        if name == "package.json":
            found.append(relative)
        elif name == "pyproject.toml":
            data = _toml(root, relative)
            if isinstance(data, dict) and "project" in data:
                found.append(relative)
    return found


def _toml(root: Path, relative: str) -> Any:
    text = _read(root, relative)
    if text is None:
        return None
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None


def declared_license(root: Path, relative: str) -> object:
    """The licence a package declares (`None` when it cannot be read)."""
    if relative.endswith(".toml"):
        data = _toml(root, relative)
        return data.get("project", {}).get("license") if isinstance(data, dict) else None
    text = _read(root, relative)
    try:
        data = json.loads(text) if text is not None else None
    except json.JSONDecodeError:
        return None
    return data.get("license") if isinstance(data, dict) else None


def package_findings(root: Path, files: list[str]) -> list[str]:
    findings: list[str] = []
    for relative in package_files(root, files):
        found = declared_license(root, relative)
        if found != PROJECT_LICENSE:
            findings.append(f"{relative}: license {found!r}, expected {PROJECT_LICENSE!r}")
    for relative in files:
        if PurePosixPath(relative).name != "package-lock.json" or is_vendored(relative):
            continue
        text = _read(root, relative)
        try:
            packages = json.loads(text).get("packages", {}) if text is not None else {}
        except (json.JSONDecodeError, AttributeError):
            findings.append(f"{relative}: not valid JSON")
            continue
        for key, entry in sorted(packages.items()):
            # Workspace entries are this project; node_modules entries are dependencies.
            if (
                "node_modules/" in key
                or key.startswith("node_modules")
                or not isinstance(entry, dict)
            ):
                continue
            found = entry.get("license")
            if found != PROJECT_LICENSE:
                findings.append(
                    f"{relative} {key or '(root)'}: license {found!r}, expected {PROJECT_LICENSE!r}"
                )
    return findings


def chart_findings(root: Path) -> list[str]:
    text = _read(root, CHART)
    if text is None:
        return []
    try:
        chart = yaml.safe_load(text)
    except yaml.YAMLError:
        return [f"{CHART}: not valid YAML"]
    if not isinstance(chart, dict):
        return [f"{CHART}: not a mapping"]
    findings: list[str] = []
    if chart.get("license") != PROJECT_LICENSE:
        findings.append(f"{CHART}: license {chart.get('license')!r}, expected {PROJECT_LICENSE!r}")
    annotation = (chart.get("annotations") or {}).get(CHART_ANNOTATION)
    if annotation != PROJECT_LICENSE:
        findings.append(f"{CHART}: {CHART_ANNOTATION} {annotation!r}, expected {PROJECT_LICENSE!r}")
    return findings


def published_dockerfiles(root: Path) -> list[Path]:
    return sorted(path for pattern in PUBLISHED_DOCKERFILE_GLOBS for path in root.glob(pattern))


def dockerfile_findings(text: str, where: str) -> list[str]:
    findings: list[str] = []
    labels = IMAGE_LICENSE.findall(text)
    if labels != [PROJECT_LICENSE]:
        findings.append(
            f'{where}: org.opencontainers.image.licenses {labels!r}, expected ["{PROJECT_LICENSE}"]'
        )
    if not re.search(
        rf"^COPY LICENSE {re.escape(NOTICES)} {re.escape(DOC_DIR)}$", text, re.MULTILINE
    ):
        findings.append(f"{where}: does not copy LICENSE and {NOTICES} to {DOC_DIR}")
    return findings


# --- SPDX headers and wording --------------------------------------------------------


def text_findings(root: Path, files: list[str]) -> list[str]:
    findings: list[str] = []
    for relative in files:
        if is_vendored(relative):
            continue
        text = _read(root, relative)
        if text is None:
            continue
        wording_allowed = relative in WORDING_ALLOWED
        for number, line in enumerate(text.splitlines(), start=1):
            if wording_allowed:
                continue
            headers = SPDX.findall(line)
            for spdx in headers:
                if spdx != PROJECT_LICENSE:
                    findings.append(
                        f"{relative}:{number}: SPDX-License-Identifier {spdx}, expected MIT"
                    )
            if not headers and APACHE.search(line):
                findings.append(
                    f"{relative}:{number}: names the Apache licence: {line.strip()[:120]}"
                )
    return findings


def check(root: Path) -> list[str]:
    files = tracked_files(root)
    findings = license_findings(root, files)
    findings.extend(package_findings(root, files))
    findings.extend(chart_findings(root))
    for path in published_dockerfiles(root):
        where = path.relative_to(root).as_posix()
        findings.extend(dockerfile_findings(path.read_text(encoding="utf-8"), where))
    findings.extend(text_findings(root, files))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args(argv)
    try:
        findings = check(args.root)
    except CheckError as exc:
        print(f"licence check failed: {exc}")
        return 1
    for finding in findings:
        print(finding)
    if findings:
        print(f"{len(findings)} licence finding(s); project licence {PROJECT_LICENSE} (ADR-0083)")
        return 1
    print(f"project licence {PROJECT_LICENSE}: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
