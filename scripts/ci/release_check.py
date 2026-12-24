"""One version, pinned images and the release cut of papaia Studio (STU-27, PLT-36-A2, PLT-37-A1).

Checks, on every pull request (`make check-release`):

- every Python member, npm workspace, both lock files, the add-on manifest,
  the Helm chart, the Compose defaults and the README name the one project
  version (the version of `packages/core`);
- the add-on bundle names the images built here as
  `ghcr.io/fidonis/papaia-studio-<component>:<version>` and every other image
  by tag and digest (`name:tag@sha256:<hex>`), never `latest`, `dev` or a
  branch name; `.env.example` and the manifest name the same pins;
- every published Dockerfile pins its bases by digest, labels the image with
  the version, the revision and the contract package (kit) version, refuses
  to build without them and runs as a numeric user other than root.

With `--tag vX.Y.Z` (release workflow, before any build) additionally: the tag
names the project version, CHANGELOG.md has a dated, non-empty section for it
and an empty "Unreleased" part, and ADR-0070 to ADR-0074 carry a decided
status. Exit code 0 when nothing is found, 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from pathlib import Path
from typing import Any

import yaml

VERSION = re.compile(r"(?:0|[1-9]\d{0,3})\.(?:0|[1-9]\d{0,3})\.(?:0|[1-9]\d{0,3})")
TAG = re.compile(r"v(" + VERSION.pattern + r")")
DIGEST = r"sha256:[0-9a-f]{64}"
OWN_PREFIX = "ghcr.io/fidonis/papaia-studio-"
OWN_IMAGE = re.compile(
    re.escape(OWN_PREFIX) + r"(?P<component>[a-z][a-z-]*):(?P<tag>[^@\s]+)(?:@" + DIGEST + r")?"
)
THIRD_PARTY_IMAGE = re.compile(
    r"(?P<name>[a-z0-9][a-z0-9./_-]*):(?P<tag>[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})@" + DIGEST
)
FLOATING_TAGS = frozenset({"latest", "dev", "main", "master", "edge", "stable", "nightly"})
COMPOSE_DEFAULT = re.compile(r"\$\{(?P<var>[A-Z][A-Z0-9_]*):-(?P<ref>[^}]+)\}")
MAX_TAG_CHARS = 32
BUILD_PLATFORM = "--platform=$BUILDPLATFORM"

ADDON_DIR = Path("deploy/papaia-addon")
RELEASE_ADRS = ("0070", "0071", "0072", "0073", "0074")
DECIDED_ADR = re.compile(r"(accepted|rejected|deprecated|superseded by ADR-\d{4})")
# The labels the release reads back from every image (docs/operations/release.md).
VERSION_LABELS = {
    "org.opencontainers.image.version": "VERSION",
    "org.opencontainers.image.revision": "REVISION",
    "de.fidonis.papaia-kit.version": "KIT_VERSION",
}
REQUIRED_ARGS_CHECK = (
    '{ [ -n "${VERSION}" ] && [ -n "${KIT_VERSION}" ]; } '
    '|| { echo "build arguments VERSION and KIT_VERSION are required" >&2; exit 1; }'
)

REFERENCE_VERSION_FILE = "packages/core/pyproject.toml"
PYPROJECTS = (
    "packages/core/pyproject.toml",
    "packages/cli/pyproject.toml",
    "packages/builder-mcp/pyproject.toml",
    "packages/context-verifier/pyproject.toml",
    "services/control-plane/pyproject.toml",
    "services/gateway/pyproject.toml",
    "services/app-host/pyproject.toml",
    "services/demo-connector/pyproject.toml",
)
PACKAGE_JSONS = (
    "package.json",
    "packages/sdk/package.json",
    "packages/blocks/package.json",
    "apps/console/package.json",
    "templates/package.json",
    "tests/e2e/package.json",
)
VERSION_FILES = (
    *PYPROJECTS,
    *PACKAGE_JSONS,
    "uv.lock",
    "package-lock.json",
    "deploy/papaia-addon/papaia-app.yaml",
    "deploy/papaia-addon/docker-compose.yml",
    "deploy/compose/docker-compose.yml",
    "deploy/helm/papaia-studio/Chart.yaml",
    "README.md",
)
PUBLISHED_DOCKERFILE_GLOBS = (
    "services/*/Dockerfile",
    "apps/console/Dockerfile",
    "packages/builder-mcp/Dockerfile",
)


class CheckError(Exception):
    """An input file is missing or cannot be read; no finding can be trusted."""


def _text(root: Path, relative: str) -> str:
    try:
        return (root / relative).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise CheckError(f"cannot read {relative}") from exc


def _yaml(root: Path, relative: str) -> Any:
    try:
        return yaml.safe_load(_text(root, relative))
    except yaml.YAMLError as exc:
        raise CheckError(f"{relative}: not valid YAML") from exc


def project_version(root: Path) -> str:
    """The version of `packages/core`; every other place must name the same."""
    try:
        data = tomllib.loads(_text(root, REFERENCE_VERSION_FILE))
    except tomllib.TOMLDecodeError as exc:
        raise CheckError(f"{REFERENCE_VERSION_FILE}: not valid TOML") from exc
    version = data.get("project", {}).get("version")
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        raise CheckError(f"{REFERENCE_VERSION_FILE}: version is not X.Y.Z")
    return version


def published_dockerfiles(root: Path) -> list[Path]:
    return sorted(path for pattern in PUBLISHED_DOCKERFILE_GLOBS for path in root.glob(pattern))


# --- versions -------------------------------------------------------------------


def version_findings(root: Path, version: str) -> list[str]:
    findings: list[str] = []

    def expect(where: str, found: object) -> None:
        if found != version:
            findings.append(f"{where}: version {found!r}, expected {version!r}")

    for relative in PYPROJECTS:
        expect(relative, tomllib.loads(_text(root, relative)).get("project", {}).get("version"))
    for relative in PACKAGE_JSONS:
        expect(relative, json.loads(_text(root, relative)).get("version"))

    workspace = {
        tomllib.loads(_text(root, relative))["project"]["name"]: relative for relative in PYPROJECTS
    }
    for package in tomllib.loads(_text(root, "uv.lock")).get("package", []):
        if package.get("name") in workspace:
            expect(f"uv.lock {package['name']}", package.get("version"))
    lock_packages = json.loads(_text(root, "package-lock.json")).get("packages", {})
    for relative in PACKAGE_JSONS:
        key = "" if relative == "package.json" else str(Path(relative).parent)
        expect(f"package-lock.json {key or '(root)'}", lock_packages.get(key, {}).get("version"))

    manifest = _yaml(root, "deploy/papaia-addon/papaia-app.yaml")
    expect("deploy/papaia-addon/papaia-app.yaml", manifest.get("version"))
    chart = _yaml(root, "deploy/helm/papaia-studio/Chart.yaml")
    expect("Chart.yaml version", chart.get("version"))
    expect("Chart.yaml appVersion", chart.get("appVersion"))

    # The overlays too: a test stack must not start images of the release before.
    for path in sorted((root / "deploy" / "compose").glob("docker-compose*.yml")):
        relative = path.relative_to(root).as_posix()
        defaults = re.findall(r"\$\{PAPAIA_STUDIO_VERSION:-([^}]+)\}", _text(root, relative))
        for found in sorted(set(defaults)):
            expect(f"{relative} PAPAIA_STUDIO_VERSION", found)
    findings.extend(readme_findings(_text(root, "README.md"), version))
    return findings


def readme_findings(text: str, version: str) -> list[str]:
    if not re.search(rf"release {re.escape(version)}(?![\d.])", text):
        return [f"README.md: the status does not name release {version}"]
    return []


# --- images of the add-on bundle ---------------------------------------------------


def _default(image: str) -> tuple[str | None, str]:
    """(variable, default reference) of `${VAR:-ref}`; (None, image) for a literal."""
    match = COMPOSE_DEFAULT.fullmatch(image.strip())
    if match is None:
        return None, image.strip()
    return match.group("var"), match.group("ref")


def compose_defaults(compose: dict[str, Any]) -> dict[str, str]:
    """Image variable -> its default reference, over every service."""
    defaults: dict[str, str] = {}
    for service in (compose.get("services") or {}).values():
        var, ref = _default(str((service or {}).get("image", "")))
        if var is not None:
            defaults[var] = ref
    return defaults


def compose_image_findings(
    compose: dict[str, Any], version: str, components: set[str]
) -> list[str]:
    findings: list[str] = []
    for name, service in (compose.get("services") or {}).items():
        image = (service or {}).get("image")
        if not isinstance(image, str) or not image.strip():
            findings.append(f"service {name}: no image (a delivery never builds)")
            continue
        var, ref = _default(image)
        if var is None:
            findings.append(f"service {name}: image {image!r} is not ${{VARIABLE:-reference}}")
            continue
        own = OWN_IMAGE.fullmatch(ref)
        if ref.startswith(OWN_PREFIX):
            if own is None:
                findings.append(f"service {name}: image {ref!r} is malformed")
            elif own.group("component") not in components:
                findings.append(f"service {name}: image {ref!r} is not built in this repository")
            elif own.group("tag") != version:
                findings.append(f"service {name}: image {ref!r} does not carry version {version}")
            continue
        third = THIRD_PARTY_IMAGE.fullmatch(ref)
        if third is None:
            findings.append(f"service {name}: image {ref!r} is not pinned by tag and digest")
        elif third.group("tag").lower() in FLOATING_TAGS:
            findings.append(f"service {name}: image {ref!r} has a floating tag")
    return findings


def third_party_images(compose: dict[str, Any]) -> list[str]:
    """Every pinned image of the bundle that is not built here, once."""
    refs = {ref for ref in compose_defaults(compose).values() if not ref.startswith(OWN_PREFIX)}
    return sorted(ref for ref in refs if THIRD_PARTY_IMAGE.fullmatch(ref))


def env_example_findings(text: str, compose: dict[str, Any]) -> list[str]:
    documented = dict(
        re.findall(r"^#?\s*([A-Z][A-Z0-9_]*_IMAGE)=(\S+)\s*$", text, flags=re.MULTILINE)
    )
    findings = []
    for var, ref in sorted(compose_defaults(compose).items()):
        if documented.get(var) != ref:
            findings.append(f".env.example: {var} is {documented.get(var)!r}, compose uses {ref!r}")
    return findings


def _tag(ref: str) -> str:
    return ref.split("@", 1)[0].rsplit(":", 1)[-1]


def manifest_findings(manifest: dict[str, Any], compose: dict[str, Any], version: str) -> list[str]:
    findings: list[str] = []
    if manifest.get("version") != version:
        findings.append(f"manifest: version {manifest.get('version')!r}, expected {version!r}")
    defaults = compose_defaults(compose)
    for component in manifest.get("components") or []:
        cid = component.get("id")
        var = component.get("image_var")
        if var not in defaults:
            findings.append(f"manifest: {cid}: image_var {var!r} is not used in docker-compose.yml")
            continue
        expected = version if component.get("kind") == "fidonis" else _tag(defaults[var])
        if component.get("version") != expected:
            findings.append(
                f"manifest: {cid}: version {component.get('version')!r}, expected {expected!r}"
            )
        if "pinned" in component and component["pinned"] is not True:
            findings.append(f"manifest: {cid}: every image is pinned by digest")
    return findings


# --- Dockerfiles ------------------------------------------------------------------


def _instructions(text: str) -> list[tuple[str, str]]:
    """(INSTRUCTION, arguments) with continuation lines joined and comments dropped."""
    joined = re.sub(r"\\\n", " ", text)
    result = []
    for line in joined.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        keyword, _, rest = stripped.partition(" ")
        result.append((keyword.upper(), rest.strip()))
    return result


def _stages(text: str, where: str, findings: list[str]) -> list[list[tuple[str, str]]]:
    """Instructions per stage; reports every base that is not pinned by tag and digest."""
    global_args: dict[str, str] = {}
    stages: list[list[tuple[str, str]]] = []
    for keyword, rest in _instructions(text):
        if keyword == "FROM":
            stages.append([])
            words = rest.split()
            # A stage whose output is the same everywhere may run on the building machine.
            base = words[words[0] == BUILD_PLATFORM]
            var = re.fullmatch(r"\$\{?([A-Z_][A-Z0-9_]*)\}?", base)
            ref = global_args.get(var.group(1), "") if var else base
            if not re.fullmatch(r"[^\s@]+:[^\s@]+@" + DIGEST, ref):
                findings.append(f"{where}: base {base} is not pinned by tag and digest")
        elif not stages:
            if keyword == "ARG" and "=" in rest:
                name, _, value = rest.partition("=")
                global_args[name.strip()] = value.strip()
        else:
            stages[-1].append((keyword, rest))
    return stages


def dockerfile_findings(text: str, where: str) -> list[str]:
    findings: list[str] = []
    stages = _stages(text, where, findings)
    if not stages:
        return [f"{where}: no FROM"]
    final = stages[-1]
    args = {rest.split("=", 1)[0].strip() for keyword, rest in final if keyword == "ARG"}
    for name in ("VERSION", "KIT_VERSION", "REVISION"):
        if name not in args:
            findings.append(f"{where}: final stage lacks ARG {name}")
    labels = " ".join(rest for keyword, rest in final if keyword == "LABEL")
    for label, arg in VERSION_LABELS.items():
        if f'{label}="${{{arg}}}"' not in labels:
            findings.append(f'{where}: final stage lacks LABEL {label}="${{{arg}}}"')
    if not any(keyword == "RUN" and REQUIRED_ARGS_CHECK in rest for keyword, rest in final):
        findings.append(f"{where}: the build does not refuse a missing VERSION or KIT_VERSION")
    users = [rest for keyword, rest in final if keyword == "USER"]
    match = re.fullmatch(r"(\d+)(?::(\d+))?", users[-1]) if users else None
    if match is None or int(match.group(1)) == 0:
        findings.append(f"{where}: the image does not end with a numeric non-root USER")
    return findings


# --- release cut ---------------------------------------------------------------------


def tag_findings(tag: str, version: str) -> list[str]:
    if len(tag) > MAX_TAG_CHARS:
        return ["tag: too long"]
    match = TAG.fullmatch(tag)
    if match is None:
        return [f"tag {tag!r}: expected vX.Y.Z"]
    if match.group(1) != version:
        return [f"tag {tag}: the project version is {version}"]
    return []


def changelog_findings(text: str, version: str) -> list[str]:
    sections = re.split(r"^## ", text, flags=re.MULTILINE)[1:]
    by_title = {
        section.split("\n", 1)[0].strip(): section.split("\n", 1)[1:] for section in sections
    }
    findings = []
    if "[Unreleased]" not in by_title:
        findings.append("CHANGELOG.md: no [Unreleased] section")
    elif "".join(by_title["[Unreleased]"]).strip():
        findings.append("CHANGELOG.md: Unreleased is not empty; cut it into the release section")
    title = next((t for t in by_title if t.startswith(f"[{version}]")), None)
    if title is None:
        findings.append(f"CHANGELOG.md: no section for {version}")
    else:
        if not re.fullmatch(rf"\[{re.escape(version)}\] - \d{{4}}-\d{{2}}-\d{{2}}", title):
            findings.append(f"CHANGELOG.md: section {title!r} is not '[X.Y.Z] - YYYY-MM-DD'")
        body = "".join(by_title[title])
        if not re.search(r"^\s*[-*] \S", body, flags=re.MULTILINE):
            findings.append(f"CHANGELOG.md: section {version} lists no change")
    return findings


def adr_status_findings(text: str, number: str) -> list[str]:
    match = re.search(r"^status:\s*(.*?)\s*$", text, flags=re.MULTILINE)
    status = match.group(1) if match else ""
    if not DECIDED_ADR.fullmatch(status):
        return [f"ADR-{number}: status {status!r} is not decided (accepted, rejected, ...)"]
    return []


def adr_findings(root: Path) -> list[str]:
    findings = []
    for number in RELEASE_ADRS:
        paths = sorted((root / "docs" / "adr").glob(f"{number}-*.md"))
        if len(paths) != 1:
            findings.append(f"ADR-{number}: expected exactly one file")
            continue
        findings.extend(adr_status_findings(paths[0].read_text(encoding="utf-8"), number))
    return findings


# --- entry point -----------------------------------------------------------------------


def check(root: Path, tag: str | None = None) -> list[str]:
    version = project_version(root)
    findings = version_findings(root, version)
    components = {path.parent.name for path in published_dockerfiles(root)}
    compose = _yaml(root, str(ADDON_DIR / "docker-compose.yml"))
    findings += [f"add-on: {f}" for f in compose_image_findings(compose, version, components)]
    findings += [
        f"add-on: {f}"
        for f in env_example_findings(_text(root, str(ADDON_DIR / ".env.example")), compose)
    ]
    manifest = _yaml(root, str(ADDON_DIR / "papaia-app.yaml"))
    findings += [f"add-on: {f}" for f in manifest_findings(manifest, compose, version)]
    for path in published_dockerfiles(root):
        relative = str(path.relative_to(root))
        findings += dockerfile_findings(_text(root, relative), relative)
    if tag is not None:
        findings += tag_findings(tag, version)
        findings += changelog_findings(_text(root, "CHANGELOG.md"), version)
        findings += adr_findings(root)
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--tag", help="release tag vX.Y.Z to check the cut against")
    printed = parser.add_mutually_exclusive_group()
    printed.add_argument("--print-version", action="store_true", help="print the project version")
    printed.add_argument(
        "--print-third-party",
        action="store_true",
        help="print the pinned third-party images of the add-on bundle (for the image scan)",
    )
    args = parser.parse_args(argv)
    try:
        if not (args.root / REFERENCE_VERSION_FILE).is_file():
            raise CheckError(f"{args.root}: not a papaia Studio checkout")
        findings = check(args.root, args.tag)
        version = project_version(args.root)
    except (CheckError, KeyError, TypeError, ValueError, AttributeError) as exc:
        print(f"release-check: {exc}", file=sys.stderr)
        return 1
    for finding in findings:
        print(f"release-check: {finding}", file=sys.stderr)
    if findings:
        return 1
    if args.print_third_party:
        print(
            "\n".join(third_party_images(_yaml(args.root, str(ADDON_DIR / "docker-compose.yml"))))
        )
    elif args.print_version:
        print(version)
    else:
        print(f"release-check: version {version}, no findings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
