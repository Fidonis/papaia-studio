"""scripts/release_images.py: pinned add-on images and the reproducible build (PLT-36).

The check runs on the real add-on here (and in `make check-images`); every
rule is shown on a synthetic add-on to refuse what it must. The build is
checked through the command it issues: no test starts a container.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest
import release_images as ri

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "release_images.py"
VERSION = ri.project_version(REPO)
DIGEST_A = "sha256:" + "a1" * 32
DIGEST_B = "sha256:" + "b2" * 32
THIRD_PARTY = "docker.io/alpine/socat:1.8.1.3@sha256:" + "c3" * 32


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - this interpreter and script, test arguments
        [sys.executable, str(SCRIPT), "--root", str(REPO), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _ref(component: str, digest: str | None = DIGEST_A, tag: str = VERSION) -> str:
    return f"ghcr.io/fidonis/papaia-studio-{component}:{tag}" + (f"@{digest}" if digest else "")


def _addon(
    root: Path,
    refs: dict[str, str] | None = None,
    example: dict[str, str] | None = None,
    extra_services: str = "",
) -> Path:
    """A minimal checkout: core version, one add-on compose file and its .env.example."""
    (root / "packages" / "core").mkdir(parents=True, exist_ok=True)
    (root / "packages" / "core" / "pyproject.toml").write_text(
        f'[project]\nname = "papaia-studio-core"\nversion = "{VERSION}"\n', encoding="utf-8"
    )
    (root / "kit.lock").write_text('version = "0.4.1"\n', encoding="utf-8")
    refs = refs if refs is not None else {i.component: _ref(i.component) for i in ri.IMAGES}
    addon = root / "deploy" / "papaia-addon"
    addon.mkdir(parents=True, exist_ok=True)
    services = ["services:"]
    for image in ri.IMAGES:
        if image.component in refs:
            services += [
                f"  papaia-studio-{image.component}:",
                f"    image: ${{{image.variable}:-{refs[image.component]}}}",
            ]
    services += [
        "  papaia-studio-socat:",
        f"    image: ${{PAPAIA_STUDIO_SOCAT_IMAGE:-{THIRD_PARTY}}}",
    ]
    (addon / "docker-compose.yml").write_text(
        "\n".join(services) + "\n" + extra_services, encoding="utf-8"
    )
    documented = {i.variable: refs[i.component] for i in ri.IMAGES if i.component in refs}
    documented["PAPAIA_STUDIO_SOCAT_IMAGE"] = THIRD_PARTY
    documented.update(example or {})
    (addon / ".env.example").write_text(
        "# Images\n" + "".join(f"# {var}={ref}\n" for var, ref in documented.items()),
        encoding="utf-8",
    )
    return root


# --- the real add-on (written red first: nine tag-only entries on the base) ---------


def test_the_addon_pins_every_image_by_version_and_digest() -> None:
    result = _run("check")
    assert result.returncode == 0, result.stderr
    assert ri.check(REPO) == []


def test_the_seven_images_are_the_published_dockerfiles() -> None:
    dockerfiles = {
        str(p.relative_to(REPO))
        for pattern in ("services/*/Dockerfile", "apps/console/Dockerfile", "packages/*/Dockerfile")
        for p in REPO.glob(pattern)
    }
    assert {image.dockerfile for image in ri.IMAGES} == dockerfiles
    assert len(ri.IMAGES) == 7


def test_python_images_compile_their_bytecode_in_a_fixed_order() -> None:
    """Parallel compilers write varying files, and the digest of the image varies with them."""
    found = 0
    for path in sorted(REPO.glob("*/*/Dockerfile")):
        text = path.read_text(encoding="utf-8")
        if "uv sync" not in text:
            continue
        found += 1
        assert "UV_COMPILE_BYTECODE" not in text, path
        assert "PYTHONHASHSEED=0 /opt/venv/bin/python -B -m compileall -q -j 1" in text, path
    assert found == 5  # noqa: PLR2004 - gateway, control plane, app host, builder, demo connector


def test_every_own_image_has_one_digest_in_the_addon() -> None:
    pinned = ri.pinned(REPO)
    assert sorted(pinned) == sorted(image.component for image in ri.IMAGES)


def test_make_lint_runs_the_check_and_the_image_targets_exist() -> None:
    makefile = (REPO / "Makefile").read_text(encoding="utf-8")
    lint = next(line for line in makefile.splitlines() if line.startswith("lint:"))
    assert "check-images" in lint
    for target in ("check-images", "image-build", "image-pin", "image-verify-pin", "build-images"):
        assert f"\n{target}:" in makefile, target
    assert "scripts/release_images.py check" in makefile


def test_ci_runs_the_check() -> None:
    ci = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "python scripts/release_images.py check" in ci


# --- check -----------------------------------------------------------------------------


def test_a_pinned_addon_passes(tmp_path: Path) -> None:
    assert ri.check(_addon(tmp_path)) == []


def test_tag_only_entries_fail(tmp_path: Path) -> None:
    refs = {i.component: _ref(i.component) for i in ri.IMAGES}
    refs["gateway"] = _ref("gateway", digest=None)
    problems = ri.check(_addon(tmp_path, refs))
    assert any("papaia-studio-gateway" in p and "no digest" in p for p in problems), problems


@pytest.mark.parametrize("tag", ["latest", "dev", "main", "release-0.2"])
def test_a_moving_tag_fails_for_own_images(tmp_path: Path, tag: str) -> None:
    refs = {i.component: _ref(i.component) for i in ri.IMAGES}
    refs["console"] = _ref("console", tag=tag)
    problems = ri.check(_addon(tmp_path, refs))
    assert any("papaia-studio-console" in p for p in problems), problems


@pytest.mark.parametrize("tag", ["latest", "dev", "main", "master", "nightly"])
def test_a_moving_tag_fails_for_third_party_images(tmp_path: Path, tag: str) -> None:
    moving = f"docker.io/alpine/socat:{tag}@sha256:" + "d4" * 32
    extra = f"  socat:\n    image: ${{PAPAIA_STUDIO_SOCAT_IMAGE:-{moving}}}\n"
    root = _addon(tmp_path, example={"PAPAIA_STUDIO_SOCAT_IMAGE": moving}, extra_services=extra)
    problems = ri.check(root)
    assert any("moving tag" in p and "socat" in p for p in problems), problems


@pytest.mark.parametrize("tag", ["feature-x", "alpine", "release", "x1.0"])
def test_a_third_party_tag_must_name_a_version(tmp_path: Path, tag: str) -> None:
    branch = f"docker.io/alpine/socat:{tag}@sha256:" + "d4" * 32
    extra = f"  socat:\n    image: ${{PAPAIA_STUDIO_SOCAT_IMAGE:-{branch}}}\n"
    root = _addon(tmp_path, example={"PAPAIA_STUDIO_SOCAT_IMAGE": branch}, extra_services=extra)
    problems = ri.check(root)
    assert any("not a version" in p and "socat" in p for p in problems), problems


@pytest.mark.parametrize("tag", ["16.16-alpine", "1.8.1.3", "v0.27.1", "3"])
def test_a_versioned_third_party_tag_passes(tag: str) -> None:
    assert ri.reference_problems(f"docker.io/alpine/socat:{tag}@sha256:" + "d4" * 32, VERSION) == []


def test_a_third_party_image_without_digest_fails(tmp_path: Path) -> None:
    extra = "  socat:\n    image: docker.io/alpine/socat:1.8.1.3\n"
    problems = ri.check(_addon(tmp_path, extra_services=extra))
    assert any("socat" in p and "no digest" in p for p in problems), problems


def test_another_version_than_the_project_fails(tmp_path: Path) -> None:
    refs = {i.component: _ref(i.component) for i in ri.IMAGES}
    refs["app-host"] = _ref("app-host", tag="0.0.1")
    problems = ri.check(_addon(tmp_path, refs))
    assert any("papaia-studio-app-host" in p and VERSION in p for p in problems), problems


def test_a_missing_own_image_fails(tmp_path: Path) -> None:
    refs = {i.component: _ref(i.component) for i in ri.IMAGES if i.component != "builder-mcp"}
    problems = ri.check(_addon(tmp_path, refs))
    assert any("papaia-studio-builder-mcp" in p and "not named" in p for p in problems)


def test_an_image_not_built_here_fails(tmp_path: Path) -> None:
    extra = f"  other:\n    image: ${{X_IMAGE:-{_ref('unknown')}}}\n"
    root = _addon(tmp_path, example={"X_IMAGE": _ref("unknown")}, extra_services=extra)
    assert any("not built here" in p for p in ri.check(root))


def test_two_digests_of_one_image_fail(tmp_path: Path) -> None:
    extra = (
        "  papaia-studio-migrate:\n"
        f"    image: ${{PAPAIA_STUDIO_CONTROL_PLANE_IMAGE:-{_ref('control-plane', DIGEST_B)}}}\n"
    )
    problems = ri.check(_addon(tmp_path, extra_services=extra))
    assert any("papaia-studio-control-plane" in p and "2 pins" in p for p in problems), problems


def test_a_mismatch_with_the_env_example_fails(tmp_path: Path) -> None:
    stale = {"PAPAIA_STUDIO_GATEWAY_IMAGE": _ref("gateway", DIGEST_B)}
    problems = ri.check(_addon(tmp_path, example=stale))
    assert any(".env.example" in p and "PAPAIA_STUDIO_GATEWAY_IMAGE" in p for p in problems)


def test_a_missing_entry_of_the_env_example_fails(tmp_path: Path) -> None:
    root = _addon(tmp_path)
    example = root / "deploy" / "papaia-addon" / ".env.example"
    lines = example.read_text(encoding="utf-8").splitlines()
    example.write_text(
        "\n".join(line for line in lines if "DEMO_CONNECTOR" not in line) + "\n", encoding="utf-8"
    )
    problems = ri.check(root)
    assert any("PAPAIA_STUDIO_DEMO_CONNECTOR_IMAGE" in p for p in problems), problems


def test_an_env_example_entry_without_service_fails(tmp_path: Path) -> None:
    root = _addon(tmp_path, example={"PAPAIA_STUDIO_UNUSED_IMAGE": THIRD_PARTY})
    assert any("PAPAIA_STUDIO_UNUSED_IMAGE" in p for p in ri.check(root))


def test_every_compose_file_of_the_addon_is_checked(tmp_path: Path) -> None:
    root = _addon(tmp_path)
    overlay = root / "deploy" / "papaia-addon" / "extra" / "docker-compose.override.yml"
    overlay.parent.mkdir()
    overlay.write_text(f"services:\n  x:\n    image: {_ref('gateway', None)}\n", encoding="utf-8")
    problems = ri.check(root)
    assert any("docker-compose.override.yml" in p and "no digest" in p for p in problems)


@pytest.mark.parametrize(
    "ref",
    [
        "ghcr.io/fidonis/papaia-studio-gateway",
        "ghcr.io/fidonis/papaia-studio-gateway@sha256:abc",
        "Ghcr.io/x:1.0@sha256:" + "a" * 64,
        "x:1.0@sha256:" + "a" * 64 + " ; rm",
    ],
)
def test_malformed_references_fail(ref: str) -> None:
    assert ri.reference_problems(ref, VERSION) != []


@pytest.mark.parametrize(
    "text", ['project = "0.1.0"\n', "version = 3\n", "[project]\nname = 'x'\n", "x = [\n"]
)
def test_a_malformed_version_file_is_an_image_error(tmp_path: Path, text: str) -> None:
    (tmp_path / "kit.lock").write_text(text, encoding="utf-8")
    with pytest.raises(ri.ImageError):
        ri.kit_version(tmp_path)


# --- pin -------------------------------------------------------------------------------


def test_pin_moves_every_entry_of_one_image_together(tmp_path: Path) -> None:
    refs = {i.component: _ref(i.component, digest=None) for i in ri.IMAGES}
    extra = "".join(
        f"  papaia-studio-cp-{n}:\n"
        f"    image: ${{PAPAIA_STUDIO_CONTROL_PLANE_IMAGE:-{_ref('control-plane', None)}}}\n"
        for n in range(3)
    )
    root = _addon(tmp_path, refs, extra_services=extra)
    digests = {image.component: DIGEST_A for image in ri.IMAGES}
    digests["control-plane"] = DIGEST_B
    changed = ri.pin(root, digests)
    assert {p.name for p in changed} == {"docker-compose.yml", ".env.example"}
    compose = (root / "deploy" / "papaia-addon" / "docker-compose.yml").read_text(encoding="utf-8")
    assert compose.count(_ref("control-plane", DIGEST_B)) == 4
    assert compose.count(_ref("gateway", DIGEST_A)) == 1
    assert THIRD_PARTY in compose
    assert ri.check(root) == []
    assert ri.pinned(root)["control-plane"] == DIGEST_B


def test_pin_replaces_an_earlier_digest(tmp_path: Path) -> None:
    root = _addon(tmp_path)
    ri.pin(root, {"gateway": DIGEST_B})
    assert ri.pinned(root)["gateway"] == DIGEST_B
    assert ri.pinned(root)["console"] == DIGEST_A
    assert ri.check(root) == []


def test_pin_does_not_touch_a_longer_image_name(tmp_path: Path) -> None:
    longer = f"ghcr.io/fidonis/papaia-studio-gateway-extra:{VERSION}"
    root = _addon(tmp_path, extra_services=f"  x:\n    image: {longer}\n")
    ri.pin(root, {"gateway": DIGEST_B})
    compose = (root / "deploy" / "papaia-addon" / "docker-compose.yml").read_text(encoding="utf-8")
    assert f"image: {longer}\n" in compose


@pytest.mark.parametrize(
    "digests",
    [{"gateway": "sha256:xyz"}, {"unknown": DIGEST_A}, {"gateway": DIGEST_A + "\nx: y"}],
)
def test_pin_refuses_bad_input(tmp_path: Path, digests: dict[str, str]) -> None:
    root = _addon(tmp_path)
    before = (root / "deploy" / "papaia-addon" / "docker-compose.yml").read_bytes()
    with pytest.raises(ri.ImageError):
        ri.pin(root, digests)
    assert (root / "deploy" / "papaia-addon" / "docker-compose.yml").read_bytes() == before


def test_pin_reads_the_digests_of_the_last_build(tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    for image in ri.IMAGES:
        (out / f"{image.component}.build.json").write_text(
            json.dumps({"containerimage.digest": DIGEST_B}), encoding="utf-8"
        )
    assert ri.built(out) == {image.component: DIGEST_B for image in ri.IMAGES}
    root = _addon(tmp_path / "repo")
    ri.pin(root, ri.built(out))
    assert set(ri.pinned(root).values()) == {DIGEST_B}


def test_built_refuses_a_missing_or_broken_record(tmp_path: Path) -> None:
    with pytest.raises(ri.ImageError):
        ri.built(tmp_path)
    for image in ri.IMAGES:
        (tmp_path / f"{image.component}.build.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ri.ImageError):
        ri.built(tmp_path)


def test_mismatches_name_each_differing_image() -> None:
    pinned = {"gateway": DIGEST_A, "console": DIGEST_A}
    assert ri.mismatches(pinned, {"gateway": DIGEST_A, "console": DIGEST_A}) == []
    found = ri.mismatches(pinned, {"gateway": DIGEST_B, "console": DIGEST_A})
    assert len(found) == 1 and "papaia-studio-gateway" in found[0] and DIGEST_B in found[0]
    assert ri.mismatches(pinned, {"gateway": DIGEST_A}) != []


# --- build -----------------------------------------------------------------------------


def _command(tmp_path: Path, image: ri.Image | None = None) -> list[str]:
    return ri.build_command(
        REPO,
        image or ri.IMAGES[0],
        builder="papaia-studio-images",
        version=VERSION,
        kit_version="0.4.1",
        revision="0" * 40,
        epoch=1764000000,
        out=tmp_path,
    )


def test_the_build_covers_both_platforms(tmp_path: Path) -> None:
    command = _command(tmp_path)
    assert command[command.index("--platform") + 1] == "linux/amd64,linux/arm64"


def test_the_build_uses_fixed_times(tmp_path: Path) -> None:
    command = _command(tmp_path)
    assert "SOURCE_DATE_EPOCH=1764000000" in command
    output = command[command.index("--output") + 1].split(",")
    assert "rewrite-timestamp=true" in output
    assert "type=oci" in output


def test_the_build_puts_no_attestation_into_the_index(tmp_path: Path) -> None:
    command = _command(tmp_path)
    assert "--provenance=false" in command
    assert "--sbom=false" in command
    assert not any(arg.startswith("--attest") for arg in command)


def test_the_build_names_its_inputs_and_writes_one_archive(tmp_path: Path) -> None:
    image = next(i for i in ri.IMAGES if i.component == "gateway")
    command = _command(tmp_path, image)
    assert command[:3] == ["docker", "buildx", "build"]
    assert command[command.index("--builder") + 1] == "papaia-studio-images"
    assert command[command.index("--file") + 1] == str(REPO / "services/gateway/Dockerfile")
    assert f"dest={tmp_path / 'gateway.oci.tar'}" in command[command.index("--output") + 1]
    assert command[command.index("--metadata-file") + 1] == str(tmp_path / "gateway.build.json")
    for arg in (f"VERSION={VERSION}", "KIT_VERSION=0.4.1", "REVISION=" + "0" * 40):
        assert arg in command
    assert "--push" not in command and not any("push=true" in arg for arg in command)
    assert command[-1] == str(REPO)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"version": "0.2"},
        {"kit_version": "x"},
        {"revision": "HEAD"},
        {"epoch": -1},
        {"builder": "Bad Name;"},
    ],
)
def test_the_build_command_refuses_bad_input(tmp_path: Path, kwargs: dict[str, object]) -> None:
    args: dict[str, object] = {
        "builder": "b",
        "version": VERSION,
        "kit_version": "0.4.1",
        "revision": "0" * 40,
        "epoch": 0,
        "out": tmp_path,
    }
    args.update(kwargs)
    with pytest.raises(ri.ImageError):
        ri.build_command(REPO, ri.IMAGES[0], **args)  # type: ignore[arg-type]


def test_the_builder_runs_the_pinned_buildkit() -> None:
    assert ri.BUILDKIT_IMAGE.startswith("docker.io/moby/buildkit:v")
    assert ri.DIGEST.search(ri.BUILDKIT_IMAGE)
    create = ri.builder_create_command("papaia-studio-images")
    assert "--driver" in create and create[create.index("--driver") + 1] == "docker-container"
    assert f"image={ri.BUILDKIT_IMAGE}" in create
    good = f'Driver: docker-container\nDriver Options: image="{ri.BUILDKIT_IMAGE}"\n'
    assert ri.builder_problems(good) == []
    assert ri.builder_problems("Driver: docker\n") != []
    other = 'Driver: docker-container\nDriver Options: image="docker.io/moby/buildkit:latest"\n'
    assert ri.builder_problems(other) != []


def _git(root: Path, *args: str, date: str = "2026-01-02T03:04:05Z") -> str:
    return subprocess.run(  # noqa: S603 - fixed git command in a temporary repository
        ["git", "-C", str(root), *args],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
        env={
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.org",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.org",
            "GIT_COMMITTER_DATE": date,
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
        },
    ).stdout.strip()


def test_revision_and_time_come_from_the_last_change_of_an_input(tmp_path: Path) -> None:
    root = _addon(tmp_path)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "inputs")
    inputs = _git(root, "rev-parse", "HEAD")
    assert ri.input_revision(root) == (inputs, 1767323045)
    ri.pin(root, {"gateway": DIGEST_B})
    _git(root, "commit", "-q", "-am", "pin", date="2026-02-02T00:00:00Z")
    assert ri.input_revision(root) == (inputs, 1767323045)
    (root / "packages" / "core" / "new.py").write_text("X = 1\n", encoding="utf-8")
    assert ri.dirty_inputs(root) == ["packages/core/new.py"]
    with pytest.raises(ri.ImageError, match="uncommitted"):
        ri.input_revision(root)


def _committed_checkout(tmp_path: Path) -> tuple[Path, str]:
    root = _addon(tmp_path)
    (root / "templates" / "quiz").mkdir(parents=True)
    (root / "templates" / "quiz" / "index.html").write_text("<p>quiz</p>\n", encoding="utf-8")
    (root / "templates" / ".gitignore").write_text("*/vendor/\nblock-app/app.screens.js\n")
    (root / ".gitignore").write_text("dist/\n", encoding="utf-8")
    (root / ".dockerignore").write_text("docs\n", encoding="utf-8")
    (root / "docs").mkdir()
    (root / "docs" / "notes.txt").write_text("not an input\n", encoding="utf-8")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "inputs")
    return root, _git(root, "rev-parse", "HEAD")


def test_the_context_is_the_committed_inputs_only(tmp_path: Path) -> None:
    """Git-ignored files the .dockerignore lets through never reach the build."""
    root, revision = _committed_checkout(tmp_path / "repo")
    vendor = root / "templates" / "quiz" / "vendor"
    vendor.mkdir()
    (vendor / "sdk.js").write_text("// generated by make lint\n", encoding="utf-8")
    (root / "templates" / "block-app").mkdir()
    (root / "templates" / "block-app" / "app.screens.js").write_text("x\n", encoding="utf-8")
    (root / "dist").mkdir()
    (root / "dist" / "stale.whl").write_text("x\n", encoding="utf-8")
    assert ri.dirty_inputs(root) == []
    context = ri.export_context(root, revision, tmp_path / "context")
    files = sorted(str(p.relative_to(context)) for p in context.rglob("*") if p.is_file())
    assert "templates/quiz/index.html" in files
    assert "packages/core/pyproject.toml" in files
    assert ".gitignore" in files and ".dockerignore" in files
    assert not any("vendor" in f or "app.screens.js" in f or "stale" in f for f in files), files
    assert not any(f.startswith(("deploy/", "docs/")) for f in files), files
    index = (context / "templates" / "quiz" / "index.html").stat().st_mode & 0o777
    assert index == 0o644


def test_the_context_is_the_same_whatever_the_working_tree_holds(tmp_path: Path) -> None:
    root, revision = _committed_checkout(tmp_path / "repo")
    first = ri.export_context(root, revision, tmp_path / "a")
    (root / "templates" / "quiz" / "vendor").mkdir()
    (root / "templates" / "quiz" / "vendor" / "sdk.js").write_text("x\n", encoding="utf-8")
    second = ri.export_context(root, revision, tmp_path / "b")

    def tree(base: Path) -> dict[str, tuple[bytes, int]]:
        return {
            str(p.relative_to(base)): (p.read_bytes(), p.stat().st_mode)
            for p in base.rglob("*")
            if p.is_file()
        }

    assert tree(first) == tree(second)


def test_the_context_refuses_a_used_directory_and_a_bad_revision(tmp_path: Path) -> None:
    root, revision = _committed_checkout(tmp_path / "repo")
    used = tmp_path / "used"
    used.mkdir()
    (used / "x").write_text("x", encoding="utf-8")
    with pytest.raises(ri.ImageError):
        ri.export_context(root, revision, used)
    with pytest.raises(ri.ImageError):
        ri.export_context(root, "HEAD", tmp_path / "c")


def test_the_root_ignore_file_is_an_input() -> None:
    assert ".gitignore" in ri.INPUTS


def test_the_inputs_cover_every_copied_path() -> None:
    """Every source a Dockerfile copies from the context lies under a declared input."""
    for image in ri.IMAGES:
        for source in ri.copied_sources((REPO / image.dockerfile).read_text(encoding="utf-8")):
            if source == ".":
                continue
            assert any(
                source == item or source.startswith(item.rstrip("/") + "/") for item in ri.INPUTS
            ), (image.dockerfile, source)


# --- command line ------------------------------------------------------------------------


def test_built_prints_the_references(tmp_path: Path) -> None:
    for image in ri.IMAGES:
        (tmp_path / f"{image.component}.build.json").write_text(
            json.dumps({"containerimage.digest": DIGEST_A}), encoding="utf-8"
        )
    result = _run("built", "--out", str(tmp_path))
    assert result.returncode == 0, result.stderr
    assert sorted(result.stdout.split()) == sorted(_ref(i.component) for i in ri.IMAGES)


def test_unknown_arguments_and_components_are_refused() -> None:
    assert _run("check", "--bogus").returncode != 0
    assert _run("build", "--component", "unknown").returncode != 0
    assert _run("nothing").returncode != 0


# --- release branches: pin check, summary, layouts, pin from the CI build (STUDIO-052) ---


def _blob(data: object) -> tuple[bytes, str]:
    raw = json.dumps(data, sort_keys=True).encode()
    return raw, "sha256:" + hashlib.sha256(raw).hexdigest()


def _archive(
    path: Path, platforms: tuple[str, ...] = ri.PLATFORMS, extra: str = ""
) -> dict[str, str]:
    """An OCI archive as `docker buildx build --output type=oci` writes it; platform -> manifest."""
    blobs: dict[str, bytes] = {}
    manifests = []
    result = {}
    for platform in platforms:
        os_name, _, arch = platform.partition("/")
        raw, digest = _blob({"schemaVersion": 2, "config": {"platform": platform}})
        blobs[digest] = raw
        manifests.append(
            {
                "mediaType": "application/vnd.oci.image.manifest.v1+json",
                "digest": digest,
                "size": len(raw),
                "platform": {"os": os_name, "architecture": arch},
            }
        )
        result[platform] = digest
    raw, index_digest = _blob({"schemaVersion": 2, "manifests": manifests})
    blobs[index_digest] = raw
    top = json.dumps(
        {
            "schemaVersion": 2,
            "manifests": [
                {
                    "mediaType": "application/vnd.oci.image.index.v1+json",
                    "digest": index_digest,
                    "size": len(raw),
                }
            ],
        }
    ).encode()
    entries = {"oci-layout": b'{"imageLayoutVersion":"1.0.0"}', "index.json": top}
    entries.update({f"blobs/sha256/{d[7:]}": b for d, b in blobs.items()})
    if extra:
        entries[extra] = b"x"
    with tarfile.open(path, "w") as tar:
        for name, data in entries.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    result["index"] = index_digest
    return result


def _last_build(out: Path) -> dict[str, dict[str, str]]:
    """Build records and archives of all seven images, as `image-build` leaves them."""
    out.mkdir(parents=True, exist_ok=True)
    found = {}
    for image in ri.IMAGES:
        digests = _archive(out / f"{image.component}.oci.tar")
        (out / f"{image.component}.build.json").write_text(
            json.dumps({"containerimage.digest": digests["index"]}), encoding="utf-8"
        )
        found[image.component] = digests
    return found


def test_the_manifest_of_each_platform_is_read_from_the_archive(tmp_path: Path) -> None:
    digests = _archive(tmp_path / "console.oci.tar")
    manifests = ri.platform_manifests(tmp_path / "console.oci.tar")
    assert manifests == {p: digests[p] for p in ri.PLATFORMS}


@pytest.mark.parametrize("extra", ["../escape", "blobs/sha256/../../x", "notes.txt"])
def test_an_archive_with_foreign_entries_is_refused(tmp_path: Path, extra: str) -> None:
    _archive(tmp_path / "console.oci.tar", extra=extra)
    with pytest.raises(ri.ImageError, match="unexpected entry"):
        ri.platform_manifests(tmp_path / "console.oci.tar")


def test_an_archive_without_both_platforms_is_refused(tmp_path: Path) -> None:
    _archive(tmp_path / "console.oci.tar", platforms=("linux/amd64",))
    with pytest.raises(ri.ImageError, match="linux/arm64"):
        ri.platform_manifests(tmp_path / "console.oci.tar")
    with pytest.raises(ri.ImageError):
        ri.platform_manifests(tmp_path / "missing.oci.tar")


def test_layouts_hold_one_platform_each(tmp_path: Path) -> None:
    digests = _archive(tmp_path / "gateway.oci.tar")
    layouts = ri.unpack(tmp_path / "gateway.oci.tar", tmp_path, "gateway")
    assert sorted(layouts) == sorted(ri.PLATFORMS)
    for platform, layout in layouts.items():
        assert layout == tmp_path / f"gateway.{platform.rpartition('/')[2]}"
        index = json.loads((layout / "index.json").read_text(encoding="utf-8"))
        assert [m["digest"] for m in index["manifests"]] == [digests[platform]]
        assert (layout / "oci-layout").is_file()
        assert (layout / "blobs" / "sha256" / digests[platform][7:]).is_file()


def test_the_cli_writes_the_layouts_of_the_last_build(tmp_path: Path) -> None:
    _last_build(tmp_path)
    result = _run("layouts", "--out", str(tmp_path))
    assert result.returncode == 0, result.stderr
    lines = [line.split() for line in result.stdout.splitlines()]
    assert len(lines) == 2 * len(ri.IMAGES)
    for ref, platform, layout in lines:
        assert ref.startswith(ri.OWN_PREFIX) and "@sha256:" in ref
        assert platform in ri.PLATFORMS
        assert (Path(layout) / "index.json").is_file()


def test_the_summary_names_the_built_reference_the_pin_and_each_platform(tmp_path: Path) -> None:
    found = _last_build(tmp_path / "out")
    root = _addon(tmp_path / "repo")
    ri.pin(root, {"console": found["console"]["index"]})
    text = ri.summary(root, tmp_path / "out")
    for image in ri.IMAGES:
        digests = found[image.component]
        row = next(line for line in text.splitlines() if f"{image.name}:{VERSION}@" in line)
        assert f"{image.name}:{VERSION}@{digests['index']}" in row
        for platform in ri.PLATFORMS:
            assert digests[platform] in row
        if image.component == "console":
            assert "equals the pin" in row
        else:
            assert "differs from the pin" in row and DIGEST_A in row
    for platform in ri.PLATFORMS:
        assert platform in text
    pin_line = next(line for line in text.splitlines() if "make image-pin IMAGE_DIGESTS=" in line)
    for image in ri.IMAGES:
        assert f"{image.component}={found[image.component]['index']}" in pin_line


def test_the_summary_without_a_build_fails(tmp_path: Path) -> None:
    root = _addon(tmp_path / "repo")
    with pytest.raises(ri.ImageError):
        ri.summary(root, tmp_path / "empty")
    result = _run("summary", "--out", str(tmp_path / "empty"))
    assert result.returncode == 1


def test_the_summary_of_an_unpinned_addon_says_so(tmp_path: Path) -> None:
    found = _last_build(tmp_path / "out")
    root = _addon(tmp_path / "repo", refs={i.component: _ref(i.component, None) for i in ri.IMAGES})
    text = ri.summary(root, tmp_path / "out")
    assert text.count("no pin") == len(ri.IMAGES)
    assert found["gateway"]["index"] in text


def test_build_with_the_pin_check_fails_on_a_differing_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _addon(tmp_path / "repo")
    built_digests = {i.component: DIGEST_A for i in ri.IMAGES}
    built_digests["gateway"] = DIGEST_B
    monkeypatch.setattr(ri, "build", lambda *a, **k: dict(built_digests))
    args = ["--root", str(root), "build", "--out", str(tmp_path / "out"), "--verify-pin"]
    assert ri.main(args) == 1
    assert ri.main(args[:-1]) == 0, "without the flag the build only builds"
    built_digests["gateway"] = DIGEST_A
    assert ri.main(args) == 0


def test_pin_takes_the_digests_of_the_ci_build(tmp_path: Path) -> None:
    root = _addon(tmp_path / "repo")
    given = [f"--digest={i.component}={DIGEST_B}" for i in ri.IMAGES]
    result = subprocess.run(  # noqa: S603 - this interpreter and script, test arguments
        [
            sys.executable,
            str(SCRIPT),
            "--root",
            str(root),
            "pin",
            "--out",
            str(tmp_path / "none"),
            *given,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert ri.pinned(root) == {i.component: DIGEST_B for i in ri.IMAGES}


@pytest.mark.parametrize(
    "given",
    [
        "console=sha256:abc",
        "console",
        "unknown=" + DIGEST_B,
        "console=" + DIGEST_B.upper(),
    ],
)
def test_pin_refuses_a_malformed_given_digest(tmp_path: Path, given: str) -> None:
    root = _addon(tmp_path / "repo")
    before = (root / "deploy" / "papaia-addon" / "docker-compose.yml").read_bytes()
    assert ri.main(["--root", str(root), "pin", "--out", str(tmp_path), "--digest", given]) != 0
    assert (root / "deploy" / "papaia-addon" / "docker-compose.yml").read_bytes() == before


def test_the_release_push_sends_the_pinned_build_by_digest(tmp_path: Path) -> None:
    command = ri.push_command(
        REPO,
        ri.IMAGES[0],
        builder="papaia-studio-images",
        version=VERSION,
        kit_version="0.4.1",
        revision="0" * 40,
        epoch=1764000000,
        out=tmp_path,
    )
    build = _command(tmp_path)
    # Every setting that shapes the bytes is the one of the pinned build.
    for flag in ("--platform", "--file", "--builder"):
        assert command[command.index(flag) + 1] == build[build.index(flag) + 1]
    for arg in build:
        if arg.startswith(("VERSION=", "KIT_VERSION=", "REVISION=", "SOURCE_DATE_EPOCH=")):
            assert arg in command
    assert "--provenance=false" in command and "--sbom=false" in command
    output = command[command.index("--output") + 1].split(",")
    shaping = [o for o in build[build.index("--output") + 1].split(",")
               if not o.startswith(("type=", "dest="))]  # fmt: skip
    assert set(shaping) <= set(output)
    assert "type=image" in output and "push=true" in output
    assert "push-by-digest=true" in output, "no tag before the digest is compared"
    assert f"name={ri.IMAGES[0].name}" in output
    assert command[command.index("--metadata-file") + 1] == str(tmp_path / "console.push.json")


def _push_record(digest: str) -> dict[str, object]:
    record: dict[str, object] = {"containerimage.digest": digest}
    for platform in ri.PLATFORMS:
        record[f"buildx.build.provenance/{platform}"] = {"buildType": "b", "p": platform}
    return record


def test_the_release_push_tags_only_the_pinned_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _addon(tmp_path / "repo")
    calls: list[list[str]] = []
    pushed = {"digest": DIGEST_B}

    def fake_run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        if "--metadata-file" in command:
            record = Path(command[command.index("--metadata-file") + 1])
            record.write_text(json.dumps(_push_record(pushed["digest"])))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(ri, "input_revision", lambda _root: ("0" * 40, 1764000000))
    monkeypatch.setattr(ri, "ensure_builder", lambda _builder: None)
    monkeypatch.setattr(ri, "export_context", lambda _r, _v, dest: dest)
    monkeypatch.setattr(ri, "registry_digest", lambda ref: pushed["digest"])
    monkeypatch.setattr(subprocess, "run", fake_run)
    out = tmp_path / "out"
    with pytest.raises(ri.ImageError, match="pins"):
        ri.push(root, out, builder="b", components=["console"])
    assert not any("imagetools" in c for c in calls), "a differing digest is never tagged"
    calls.clear()
    pushed["digest"] = DIGEST_A
    assert ri.push(root, out, builder="b", components=["console"]) == {"console": DIGEST_A}
    tag = next(c for c in calls if "imagetools" in c)
    assert tag[-1] == f"{ri.IMAGES[0].name}@{DIGEST_A}"
    assert tag[tag.index("--tag") + 1] == f"{ri.IMAGES[0].name}:{VERSION}"


def test_the_release_push_checks_the_tag_in_the_registry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _addon(tmp_path / "repo")

    def fake_run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        if "--metadata-file" in command:
            record = Path(command[command.index("--metadata-file") + 1])
            record.write_text(json.dumps(_push_record(DIGEST_A)))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(ri, "input_revision", lambda _root: ("0" * 40, 1764000000))
    monkeypatch.setattr(ri, "ensure_builder", lambda _builder: None)
    monkeypatch.setattr(ri, "export_context", lambda _r, _v, dest: dest)
    monkeypatch.setattr(ri, "registry_digest", lambda ref: DIGEST_B)
    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(ri.ImageError, match="registry"):
        ri.push(root, tmp_path / "out", builder="b", components=["console"])


def test_the_registry_digest_is_the_hash_of_the_raw_index(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = b'{"schemaVersion":2}'

    def fake_run(command: list[str], **_: object) -> subprocess.CompletedProcess[bytes]:
        assert command[:4] == ["docker", "buildx", "imagetools", "inspect"]
        assert "--raw" in command
        return subprocess.CompletedProcess(command, 0, raw, b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert ri.registry_digest("ghcr.io/x/y:1.0.0") == "sha256:" + hashlib.sha256(raw).hexdigest()


def test_the_release_and_summary_targets_exist() -> None:
    makefile = (REPO / "Makefile").read_text(encoding="utf-8")
    for target in ("image-summary", "image-layouts"):
        assert f"\n{target}:" in makefile, target
    pin = re.search(r"^image-pin:.*?(?=^\S|\Z)", makefile, re.MULTILINE | re.DOTALL)
    assert pin is not None and "--digest" in pin.group(0) and "IMAGE_DIGESTS" in pin.group(0)


def test_the_docs_state_the_release_branch_check_and_the_pin_procedure() -> None:
    docs = (REPO / "docs" / "operations" / "release.md").read_text(encoding="utf-8")
    assert "### Pin check on release branches" in docs
    for phrase in ("releases/", "make image-pin IMAGE_DIGESTS=", "step summary", "emulation"):
        assert phrase in docs, phrase


def test_the_release_push_keeps_the_provenance_of_each_platform(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MFR-05: the index carries no attestation, so the provenance is attested beside it."""
    root = _addon(tmp_path / "repo")
    provenance = {"buildType": "https://mobyproject.org/buildkit@v1", "materials": []}

    def fake_run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        if "--metadata-file" in command:
            record = Path(command[command.index("--metadata-file") + 1])
            data: dict[str, object] = {"containerimage.digest": DIGEST_A}
            for platform in ri.PLATFORMS:
                data[f"buildx.build.provenance/{platform}"] = {**provenance, "p": platform}
            record.write_text(json.dumps(data))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(ri, "input_revision", lambda _root: ("0" * 40, 1764000000))
    monkeypatch.setattr(ri, "ensure_builder", lambda _builder: None)
    monkeypatch.setattr(ri, "export_context", lambda _r, _v, dest: dest)
    monkeypatch.setattr(ri, "registry_digest", lambda ref: DIGEST_A)
    monkeypatch.setattr(subprocess, "run", fake_run)
    out = tmp_path / "out"
    ri.push(root, out, builder="b", components=["console"])
    for platform in ri.PLATFORMS:
        written = out / f"console.provenance.{platform.rpartition('/')[2]}.json"
        assert json.loads(written.read_text(encoding="utf-8")) == {**provenance, "p": platform}


def test_the_release_push_refuses_a_build_without_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _addon(tmp_path / "repo")

    def fake_run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        if "--metadata-file" in command:
            record = Path(command[command.index("--metadata-file") + 1])
            record.write_text(json.dumps({"containerimage.digest": DIGEST_A}))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(ri, "input_revision", lambda _root: ("0" * 40, 1764000000))
    monkeypatch.setattr(ri, "ensure_builder", lambda _builder: None)
    monkeypatch.setattr(ri, "export_context", lambda _r, _v, dest: dest)
    monkeypatch.setattr(ri, "registry_digest", lambda ref: DIGEST_A)
    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(ri.ImageError, match="provenance"):
        ri.push(root, tmp_path / "out", builder="b", components=["console"])
