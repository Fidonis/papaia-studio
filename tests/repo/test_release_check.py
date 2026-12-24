"""scripts/ci/release_check.py: one version, pinned images, release cut (STU-27, PLT-36, PLT-37).

The checks run on the real tree (every pull request, `make check-release`) and
on synthetic inputs here, so that each rule is shown to refuse what it must.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import release_check as rc

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "ci" / "release_check.py"
DIGEST = "sha256:" + "ab" * 32
PG = f"docker.io/library/postgres:16.16-alpine@{DIGEST}"
VERSION = rc.project_version(REPO)


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - this interpreter and script, test arguments
        [sys.executable, str(SCRIPT), *args], capture_output=True, text=True, check=False
    )


def _compose(**images: str) -> dict[str, Any]:
    return {"services": {name: {"image": image} for name, image in images.items()}}


def _version_files() -> list[str]:
    """Every file ``version_findings`` reads."""
    overlays = (REPO / "deploy" / "compose").glob("docker-compose*.yml")
    return [
        *rc.PYPROJECTS,
        *rc.PACKAGE_JSONS,
        "uv.lock",
        "package-lock.json",
        "README.md",
        "deploy/papaia-addon/papaia-app.yaml",
        "deploy/helm/papaia-studio/Chart.yaml",
        *(path.relative_to(REPO).as_posix() for path in overlays),
    ]


# --- the real tree ---------------------------------------------------------


def test_the_tree_passes() -> None:
    assert rc.check(REPO) == []


def test_command_passes_and_prints_the_version() -> None:
    result = _run("--print-version")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == VERSION


def test_project_version_is_semantic() -> None:
    assert rc.VERSION.fullmatch(VERSION)


def test_an_overlay_that_lags_behind_is_named(tmp_path: Path) -> None:
    for relative in _version_files():
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / relative, target)
    assert rc.version_findings(tmp_path, VERSION) == []
    overlay = tmp_path / "deploy/compose/docker-compose.speech-test.yml"
    text = overlay.read_text(encoding="utf-8")
    overlay.write_text(text.replace(f"VERSION:-{VERSION}", "VERSION:-0.0.1"), encoding="utf-8")
    (finding,) = rc.version_findings(tmp_path, VERSION)
    assert finding.startswith("deploy/compose/docker-compose.speech-test.yml PAPAIA_STUDIO_VERSION")


def test_every_published_dockerfile_is_checked() -> None:
    names = {path.parent.name for path in rc.published_dockerfiles(REPO)}
    assert names == {
        "console",
        "gateway",
        "control-plane",
        "app-host",
        "builder-mcp",
        "demo-connector",
        "postgres",
    }


def test_a_version_drift_in_any_package_is_found(tmp_path: Path) -> None:
    root = tmp_path / "tree"
    for relative in rc.VERSION_FILES:
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / relative, target)
    assert rc.version_findings(root, VERSION) == []
    pyproject = root / "services" / "gateway" / "pyproject.toml"
    pyproject.write_text(
        pyproject.read_text(encoding="utf-8").replace(
            f'version = "{VERSION}"', 'version = "9.9.9"', 1
        ),
        encoding="utf-8",
    )
    findings = rc.version_findings(root, VERSION)
    assert any("services/gateway/pyproject.toml" in f for f in findings), findings


# --- images of the add-on bundle ---------------------------------------------


def test_own_image_must_carry_the_project_version() -> None:
    good = f"${{X:-ghcr.io/fidonis/papaia-studio-gateway:{VERSION}}}"
    assert rc.compose_image_findings(_compose(gw=good), VERSION, {"gateway"}) == []
    bad = "${X:-ghcr.io/fidonis/papaia-studio-gateway:0.0.1}"
    assert rc.compose_image_findings(_compose(gw=bad), VERSION, {"gateway"})


def test_own_image_may_carry_a_digest_besides_the_version() -> None:
    image = f"${{X:-ghcr.io/fidonis/papaia-studio-gateway:{VERSION}@{DIGEST}}}"
    assert rc.compose_image_findings(_compose(gw=image), VERSION, {"gateway"}) == []


def test_own_image_must_be_built_here() -> None:
    image = f"${{X:-ghcr.io/fidonis/papaia-studio-unknown:{VERSION}}}"
    assert rc.compose_image_findings(_compose(x=image), VERSION, {"gateway"})


def test_third_party_image_pinned_by_tag_and_digest_passes() -> None:
    assert rc.compose_image_findings(_compose(db=f"${{PG:-{PG}}}"), VERSION, set()) == []


@pytest.mark.parametrize(
    "image",
    [
        "${PG:-docker.io/library/postgres:16.16-alpine}",
        f"${{PG:-docker.io/library/postgres@{DIGEST}}}",
        f"${{PG:-docker.io/library/postgres:latest@{DIGEST}}}",
        f"${{PG:-docker.io/library/postgres:dev@{DIGEST}}}",
        f"${{PG:-docker.io/library/postgres:main@{DIGEST}}}",
        "${PG:-docker.io/library/postgres:16@sha256:abc}",
        PG,
        "${PG}",
    ],
)
def test_unpinned_or_floating_third_party_image_fails(image: str) -> None:
    assert rc.compose_image_findings(_compose(db=image), VERSION, set())


def test_service_without_image_fails() -> None:
    assert rc.compose_image_findings({"services": {"db": {"build": "."}}}, VERSION, set())


def test_env_example_must_name_the_compose_default() -> None:
    compose = _compose(db=f"${{PG_IMAGE:-{PG}}}")
    assert rc.env_example_findings(f"# PG_IMAGE={PG}\n", compose) == []
    stale = "# PG_IMAGE=docker.io/library/postgres:16.14-alpine\n"
    assert rc.env_example_findings(stale, compose)
    assert rc.env_example_findings("", compose)


def _manifest(version: str, upstream: str = "16.16-alpine", **extra: Any) -> dict[str, Any]:
    return {
        "version": version,
        "components": [
            {"id": "gw", "kind": "fidonis", "image_var": "GW", "version": version},
            {"id": "postgres", "kind": "upstream", "image_var": "PG", "version": upstream, **extra},
        ],
    }


def test_manifest_versions_follow_the_compose_defaults() -> None:
    compose = _compose(
        gw=f"${{GW:-ghcr.io/fidonis/papaia-studio-gateway:{VERSION}}}", db=f"${{PG:-{PG}}}"
    )
    assert rc.manifest_findings(_manifest(VERSION), compose, VERSION) == []
    assert rc.manifest_findings(_manifest("0.0.1"), compose, VERSION)
    assert rc.manifest_findings(_manifest(VERSION, upstream="16.14-alpine"), compose, VERSION)
    assert rc.manifest_findings(_manifest(VERSION, pinned=False), compose, VERSION)
    unknown_var = _manifest(VERSION)
    unknown_var["components"][1]["image_var"] = "NOPE"
    assert rc.manifest_findings(unknown_var, compose, VERSION)


# --- Dockerfiles ---------------------------------------------------------------

GOOD_DOCKERFILE = f"""\
ARG BASE=python:3.12-slim-bookworm@{DIGEST}
FROM ${{BASE}} AS build
RUN true
FROM ${{BASE}}
ARG VERSION
ARG KIT_VERSION
ARG REVISION=unknown
LABEL org.opencontainers.image.version="${{VERSION}}" \\
      org.opencontainers.image.revision="${{REVISION}}" \\
      de.fidonis.papaia-kit.version="${{KIT_VERSION}}"
RUN {rc.REQUIRED_ARGS_CHECK}
USER 10001:10001
"""


def test_hardened_dockerfile_passes() -> None:
    assert rc.dockerfile_findings(GOOD_DOCKERFILE, "x") == []


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (f"@{DIGEST}", ""),
        ("USER 10001:10001", "USER root"),
        ("USER 10001:10001", "USER 0:0"),
        ("USER 10001:10001", ""),
        ("ARG KIT_VERSION\n", ""),
        ('org.opencontainers.image.version="${VERSION}"', 'org.opencontainers.image.version="1"'),
        ('de.fidonis.papaia-kit.version="${KIT_VERSION}"', "x=y"),
        (f"RUN {rc.REQUIRED_ARGS_CHECK}", "RUN true"),
    ],
)
def test_dockerfile_rule_refuses(old: str, new: str) -> None:
    text = GOOD_DOCKERFILE.replace(old, new)
    assert text != GOOD_DOCKERFILE
    assert rc.dockerfile_findings(text, "x")


def test_version_arguments_must_be_in_the_final_stage() -> None:
    text = GOOD_DOCKERFILE.replace("ARG VERSION\nARG KIT_VERSION\n", "ARG KIT_VERSION\n").replace(
        "FROM ${BASE} AS build\n", "FROM ${BASE} AS build\nARG VERSION\n"
    )
    assert "ARG VERSION\n" not in text.split("FROM ${BASE}\n", 1)[1]
    assert rc.dockerfile_findings(text, "x")


# --- release cut ---------------------------------------------------------------

CHANGELOG = """\
# Changelog

## [Unreleased]

## [1.2.3] - 2026-12-01

### Added

- Something.

## [1.2.2] - 2026-11-01

- Older.
"""


def test_tag_must_name_the_project_version() -> None:
    assert rc.tag_findings("v1.2.3", "1.2.3") == []
    for tag in ("1.2.3", "v1.2", "v1.2.4", "v1.2.3-rc1", "v01.2.3", "v1.2.3\n"):
        assert rc.tag_findings(tag, "1.2.3"), tag


def test_changelog_has_a_dated_section_and_an_empty_unreleased_part() -> None:
    assert rc.changelog_findings(CHANGELOG, "1.2.3") == []
    assert rc.changelog_findings(CHANGELOG, "1.2.4")
    pending = CHANGELOG.replace("## [Unreleased]\n", "## [Unreleased]\n\n- Not cut yet.\n")
    assert rc.changelog_findings(pending, "1.2.3")
    undated = CHANGELOG.replace("## [1.2.3] - 2026-12-01", "## [1.2.3]")
    assert rc.changelog_findings(undated, "1.2.3")
    empty = CHANGELOG.replace("### Added\n\n- Something.\n", "")
    assert rc.changelog_findings(empty, "1.2.3")
    assert rc.changelog_findings(CHANGELOG.replace("## [Unreleased]\n", ""), "1.2.3")


def test_readme_must_name_the_version() -> None:
    assert rc.readme_findings("Status: release 1.2.3 (pre-1.0)", "1.2.3") == []
    assert rc.readme_findings("Status: release 1.2.2", "1.2.3")


@pytest.mark.parametrize("status", ["accepted", "rejected", "deprecated", "superseded by ADR-0099"])
def test_decided_adr_passes(status: str) -> None:
    assert rc.adr_status_findings(f"---\nstatus: {status}\n---\n# T\n", "0070") == []


@pytest.mark.parametrize("status", ["proposed", "draft", ""])
def test_undecided_adr_fails_the_cut(status: str) -> None:
    assert rc.adr_status_findings(f"---\nstatus: {status}\n---\n# T\n", "0070")


def test_cut_adrs_are_the_ones_the_requirement_names() -> None:
    assert rc.RELEASE_ADRS == ("0070", "0071", "0072", "0073", "0074")


def test_tag_check_refuses_the_current_tree_only_for_unreleased_entries() -> None:
    # A cut tree passes the tag mode: the release section is dated and every ADR
    # the cut names is decided. Between two releases CONTRIBUTING.md asks for
    # entries under "Unreleased"; then the tag must be refused, for exactly that
    # reason, so that nothing else hides behind it until the next cut.
    changelog = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    unreleased = changelog.split("## [Unreleased]", 1)[1].split("\n## ", 1)[0].strip()
    result = _run("--tag", f"v{VERSION}")
    if not unreleased:
        assert result.returncode == 0, result.stderr
        assert result.stderr == ""
        return
    assert result.returncode == 1
    expected = ["CHANGELOG.md: Unreleased is not empty; cut it into the release section"]
    if f"\n## [{VERSION}]" not in changelog:
        # The version is already raised for the next release; the cut adds its section.
        expected.append(f"CHANGELOG.md: no section for {VERSION}")
    assert rc.changelog_findings(changelog, VERSION) == expected
    findings = [line for line in result.stderr.splitlines() if "CHANGELOG.md:" in line]
    assert len(findings) == len(expected), result.stderr
    assert "ADR-" not in result.stderr, result.stderr


@pytest.mark.parametrize("tag", ["v1", "latest", "v" + "1" * 300, "v1.2.3;rm"])
def test_malformed_tag_is_refused_without_traceback(tag: str) -> None:
    result = _run("--tag", tag)
    assert result.returncode == 1
    assert "Traceback" not in result.stderr


def test_third_party_images_are_listed_for_the_scan() -> None:
    result = _run("--print-third-party")
    assert result.returncode == 0, result.stderr
    # Every image of the add-on is built here since ADR-0101; one that is not would be listed.
    assert all(rc.THIRD_PARTY_IMAGE.fullmatch(image) for image in result.stdout.split())
    own = f"${{GW:-ghcr.io/fidonis/papaia-studio-gateway:{VERSION}@{DIGEST}}}"
    assert rc.third_party_images(_compose(gw=own, db=f"${{PG:-{PG}}}")) == [PG]


def test_unknown_root_is_refused(tmp_path: Path) -> None:
    result = _run("--root", str(tmp_path / "missing"))
    assert result.returncode == 1
    assert "Traceback" not in result.stderr
