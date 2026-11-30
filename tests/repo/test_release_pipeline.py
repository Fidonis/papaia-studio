"""The image pipeline builds, scans, signs and lists every image (STU-27-A2/A3, PLT-36).

Pull requests build and scan without publishing anything; a published release
builds both platforms, checks the tag against the version, scans, signs each
digest with the release key, attaches the CycloneDX SBOM as a signed
attestation, verifies the signature twice and writes every digest into the
release notes. Publishing itself (registry, key) is an owner decision (E-07).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import release_images
import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / ".github" / "workflows"
MAKEFILE = (REPO / "Makefile").read_text(encoding="utf-8")
PINNED_ACTION = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
PINNED_IMAGE = re.compile(r"^[\w./-]+(?::[\w.-]+)?@sha256:[0-9a-f]{64}$")


def _workflow(name: str) -> dict[Any, Any]:
    data: dict[Any, Any] = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    return data


def _on(workflow: dict[Any, Any]) -> dict[str, Any]:
    on = workflow.get("on", workflow.get(True))
    assert isinstance(on, dict)
    return on


def _steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = job.get("steps", [])
    return steps


def _step(job: dict[str, Any], name: str) -> tuple[int, dict[str, Any]]:
    for index, step in enumerate(_steps(job)):
        if step.get("name") == name:
            return index, step
    raise AssertionError(f"step {name!r} is missing")


def _make_target(name: str) -> str:
    match = re.search(rf"^{re.escape(name)}:.*?(?=^\S|\Z)", MAKEFILE, re.MULTILINE | re.DOTALL)
    assert match is not None, f"make target {name} is missing"
    return match.group(0)


IMAGES = _workflow("images.yml")
BUILD = IMAGES["jobs"]["build"]
PUBLISH = "github.event_name == 'release'"


def test_images_run_for_pull_requests_releases_and_the_monthly_review() -> None:
    on = _on(IMAGES)
    assert set(on) == {"pull_request", "push", "release", "schedule", "workflow_dispatch"}
    # Every push to a release branch, whatever it changes: the pins are checked there.
    assert on["push"] == {"branches": ["releases/**"]}
    assert on["release"] == {"types": ["published"]}
    # The monthly review reads the report of a run on the default branch.
    assert [entry["cron"] for entry in on["schedule"]] == ["17 4 1 * *"]
    assert on["workflow_dispatch"] in (None, {})
    paths = on["pull_request"]["paths"]
    for path in (
        "scripts/ci/image_scan_gate.py",
        "scripts/ci/release_check.py",
        "deploy/papaia-addon/docker-compose.yml",
    ):
        assert _filtered(path, paths), path


def test_every_action_is_pinned_by_commit() -> None:
    for name in ("images.yml", "security.yml", "ci.yml"):
        for job in _workflow(name)["jobs"].values():
            for step in _steps(job):
                if "uses" in step:
                    assert PINNED_ACTION.match(step["uses"]), f"{name}: {step['uses']}"


def test_build_job_has_no_keyless_identity_token() -> None:
    permissions = BUILD["permissions"]
    assert "id-token" not in permissions
    assert permissions["contents"] == "read"
    assert IMAGES["permissions"] == {"contents": "read"}


def test_release_checks_the_tag_before_building() -> None:
    check_index, check = _step(BUILD, "Check the release tag")
    build_index, _ = _step(BUILD, "Build with the pin check (release)")
    assert check_index < build_index
    assert PUBLISH in check["if"]
    assert "scripts/ci/release_check.py --tag" in check["run"]
    assert "${TAG}" in check["run"] and "github.event.release.tag_name" in str(check["env"])


def test_images_carry_version_kit_version_and_revision() -> None:
    _, build = _step(BUILD, "Build (amd64, no push)")
    args = build["with"]["build-args"]
    for name in ("VERSION=", "KIT_VERSION=", "REVISION="):
        assert name in args, name
    # The release build takes them from scripts/release_images.py (build_command).
    _, pinned = _step(BUILD, "Build with the pin check (release)")
    assert "make image-build" in pinned["run"]


def test_release_builds_both_platforms_and_pull_requests_push_nothing() -> None:
    assert BUILD["env"]["PUSH"] == "${{ github.event_name == 'release' }}"
    _, build = _step(BUILD, "Build (amd64, no push)")
    assert build["if"] == "env.PUSH != 'true'"
    assert build["with"]["platforms"] == "linux/amd64"
    assert build["with"]["push"] is False and build["with"]["load"] is True
    # A release builds both platforms (release_images.PLATFORMS) and pushes
    # only that build, after the pin check.
    _, pinned = _step(BUILD, "Build with the pin check (release)")
    _, push = _step(BUILD, "Push the pinned build (release)")
    for step in (pinned, push):
        assert step["if"] == PUBLISH
    for name, step in enumerate(_steps(BUILD)):
        if "build-push-action" in str(step.get("uses")):
            assert step["with"]["push"] is False, name


def test_every_build_is_scanned_and_fixable_findings_fail() -> None:
    index, scan = _step(BUILD, "Scan image (fixable high and critical findings fail)")
    assert "if" not in scan, "the scan runs for pull requests too"
    command = scan["run"]
    # The scanner writes the complete report; the gate decides from it.
    assert "trivy image" in command and "--format json" in command
    for dropped in ("--ignore-unfixed", "--severity", "--exit-code", "--ignorefile"):
        assert dropped not in command, dropped
    assert "scripts/ci/image_scan_gate.py" in command
    assert "--exceptions .trivyignore.yaml" in command
    assert "--no-fix" in command and "GITHUB_STEP_SUMMARY" in command
    assert 'exit "${status}"' in command, "every platform is scanned, then the step fails"
    # A release accepts only countersigned exception entries.
    assert '[[ "${PUSH}" == "true" ]] && release=(--release)' in command
    assert '"${release[@]}"' in command
    sign_index, _ = _step(BUILD, "Sign image and attest SBOM")
    assert index < sign_index, "nothing is signed before it is scanned"


def test_the_gate_runs_in_the_locked_environment() -> None:
    _, uv = next(
        (i, step) for i, step in enumerate(_steps(BUILD)) if "setup-uv" in str(step.get("uses"))
    )
    assert "if" not in uv, "the gate needs Python on pull requests too"
    _, scan = _step(BUILD, "Scan image (fixable high and critical findings fail)")
    assert "uv run --locked --only-group dev python scripts/ci/image_scan_gate.py" in scan["run"]


def test_the_scan_report_is_kept_for_ninety_days() -> None:
    scan_index, _ = _step(BUILD, "Scan image (fixable high and critical findings fail)")
    index, upload = _step(BUILD, "Upload the scan report")
    assert scan_index < index
    assert upload["if"] == "always()", "a failing scan keeps its report"
    assert upload["with"]["name"] == "image-scan-${{ matrix.component }}"
    assert upload["with"]["retention-days"] == 90
    assert "scan" in str(upload["with"]["path"])


def test_every_pull_request_runs_the_gate_self_test() -> None:
    assert "pull_request" in _on(_workflow("ci.yml"))
    repo_checks = _workflow("ci.yml")["jobs"]["repo-checks"]
    script = "\n".join(str(step.get("run", "")) for step in _steps(repo_checks))
    assert "scripts/ci/scan-gate-self-test.sh" in script
    assert "check-scan-gate" in _make_target("lint").splitlines()[0]
    assert "scripts/ci/scan-gate-self-test.sh" in _make_target("check-scan-gate")


def test_signature_uses_the_release_key_from_the_environment() -> None:
    _, sign = _step(BUILD, "Sign image and attest SBOM")
    assert PUBLISH in sign["if"]
    command = sign["run"]
    assert "--key env://COSIGN_PRIVATE_KEY" in command
    assert "cosign attest" in command and "--type cyclonedx" in command
    assert sign["env"]["COSIGN_PRIVATE_KEY"] == "${{ secrets.COSIGN_PRIVATE_KEY }}"
    assert sign["env"]["COSIGN_PASSWORD"] == "${{ secrets.COSIGN_PASSWORD }}"
    assert "sha256:[0-9a-f]{64}" in command, "the digest is checked before signing"
    assert BUILD["env"]["COSIGN_REPOSITORY"] == "ghcr.io/fidonis/papaia-signatures"


def test_signature_and_sbom_are_verified_after_signing() -> None:
    sign_index, _ = _step(BUILD, "Sign image and attest SBOM")
    verify_index, verify = _step(BUILD, "Verify signature and SBOM attestation")
    assert sign_index < verify_index
    command = verify["run"]
    assert "cosign verify --key" in command
    assert "cosign verify-attestation --key" in command and "--type cyclonedx" in command
    assert "scripts/ci/verify_signature.py" in command


def test_no_secret_reaches_a_command_line() -> None:
    for name in ("images.yml", "security.yml", "ci.yml"):
        for job in _workflow(name)["jobs"].values():
            for step in _steps(job):
                assert "secrets." not in str(step.get("run", "")), f"{name}: {step.get('name')}"


def test_release_notes_list_every_digest() -> None:
    notes = IMAGES["jobs"]["release-assets"]
    assert notes["if"] == PUBLISH
    script = "\n".join(str(step.get("run", "")) for step in _steps(notes))
    assert "gh release edit" in script and "--notes-file" in script
    _, digest = _step(BUILD, "Record the digest")
    assert PUBLISH in digest["if"]


def test_dependency_scan_runs_nightly() -> None:
    schedule = _on(_workflow("security.yml"))["schedule"]
    assert any(re.fullmatch(r"\d+ \d+ \* \* \*", entry["cron"]) for entry in schedule)


def test_pull_request_runs_the_release_check() -> None:
    repo_checks = _workflow("ci.yml")["jobs"]["repo-checks"]
    script = "\n".join(str(step.get("run", "")) for step in _steps(repo_checks))
    assert "scripts/ci/release_check.py" in script


def test_make_lint_runs_the_release_check() -> None:
    assert "check-release" in _make_target("lint").splitlines()[0]
    assert "scripts/ci/release_check.py" in _make_target("check-release")


def test_local_images_are_built_with_the_version_labels() -> None:
    build = _make_target("build-images")
    for arg in ("VERSION=$(VERSION)", "KIT_VERSION=$(KIT_VERSION)", "REVISION="):
        assert f"--build-arg {arg}" in build, arg
    assert re.search(r"^IMAGE_TAG \?= \$\(VERSION\)$", MAKEFILE, re.MULTILINE)


def test_local_image_scan_uses_a_pinned_scanner_and_the_same_gate() -> None:
    scan = _make_target("image-scan")
    assert "$(TRIVY_RUN) --output" in scan and "--image-src remote" in scan
    assert scan.count("$(SCAN_GATE)") == 2, "own and third-party images pass the same gate"
    trivy = re.search(r"^TRIVY_RUN := .*?(?=^\S)", MAKEFILE, re.MULTILINE | re.DOTALL)
    assert trivy is not None
    assert "--format json" in trivy.group(0)
    for dropped in ("--ignore-unfixed", "--severity", "--exit-code", "--ignorefile"):
        assert dropped not in trivy.group(0), dropped
    gate = re.search(r"^SCAN_GATE := .*?(?=^\S)", MAKEFILE, re.MULTILINE | re.DOTALL)
    assert gate is not None
    assert "scripts/ci/image_scan_gate.py" in gate.group(0)
    assert "--exceptions .trivyignore.yaml" in gate.group(0)
    assert "no-fix.txt" in gate.group(0)
    match = re.search(r"^TRIVY_IMAGE \?= (\S+)$", MAKEFILE, re.MULTILINE)
    assert match is not None and PINNED_IMAGE.match(match.group(1))


def test_scan_exceptions_are_time_boxed_third_party_entries() -> None:
    data = yaml.safe_load((REPO / ".trivyignore.yaml").read_text(encoding="utf-8")) or {}
    assert set(data) <= {"vulnerabilities"}
    fields = {"id", "image", "package", "reason", "added", "expires", "countersignature"}
    for entry in data.get("vulnerabilities") or []:
        assert set(entry) == fields, entry
        assert re.fullmatch(r"[a-z0-9][a-z0-9./_-]*@sha256:[0-9a-f]{64}", entry["image"]), entry


# --- release branches: both platforms with the pin check (STUDIO-052, PLT-36) -------------

PINNED = IMAGES["jobs"].get("pinned", {})
RELEASE_BRANCH = (
    "startsWith(github.ref, 'refs/heads/releases/') || startsWith(github.base_ref, 'releases/')"
)


def test_release_branches_and_pull_requests_into_them_build_both_platforms_with_the_pin_check() -> (
    None
):
    assert PINNED, "job 'pinned' is missing"
    assert PINNED["if"] == RELEASE_BRANCH
    _, checkout = next(
        (i, s) for i, s in enumerate(_steps(PINNED)) if "actions/checkout" in str(s.get("uses"))
    )
    # The input revision and its time come from the history (release_images.input_revision).
    assert checkout["with"]["fetch-depth"] == 0
    assert checkout["with"]["persist-credentials"] is False
    assert any("setup-qemu-action" in str(s.get("uses")) for s in _steps(PINNED))
    _, build = _step(PINNED, "Build both platforms with the pin check")
    assert build["id"] == "build"
    assert build["run"].strip() == "make image-build IMAGE_BUILD_FLAGS=--verify-pin"


def test_pull_requests_into_other_branches_keep_the_amd64_build() -> None:
    condition = BUILD["if"]
    assert "needs.discover.outputs.any == 'true'" in condition
    assert "!startsWith(github.ref, 'refs/heads/releases/')" in condition
    assert "!startsWith(github.base_ref, 'releases/')" in condition


def test_the_release_branch_run_writes_the_references_and_manifests_into_the_summary() -> None:
    build_index, _ = _step(PINNED, "Build both platforms with the pin check")
    index, summary = _step(PINNED, "Built references and manifests")
    assert build_index < index
    # Also after a failed pin check: the summary names the digests to pin.
    assert summary["if"] == "${{ !cancelled() && steps.build.outcome != 'skipped' }}"
    assert summary["run"].strip() == 'make image-summary >> "${GITHUB_STEP_SUMMARY}"'


def test_the_release_branch_run_scans_both_platforms_with_the_gate() -> None:
    _, build = _step(PINNED, "Build both platforms with the pin check")
    index, scan = _step(PINNED, "Scan both platforms (fixable high and critical findings fail)")
    assert scan["if"] == "${{ !cancelled() && steps.build.outcome != 'skipped' }}"
    # Also after a failed pin check the scanner is there: both platforms are scanned.
    install_index, install = _step(PINNED, "Install trivy")
    assert install_index < index
    assert install.get("if") == scan["if"]
    command = scan["run"]
    assert "make image-layouts" in command, "one layout per image and platform"
    assert 'trivy image --input "${layout}"' in command and "--format json" in command
    for dropped in ("--ignore-unfixed", "--severity", "--exit-code", "--ignorefile"):
        assert dropped not in command, dropped
    assert "uv run --locked --only-group dev python scripts/ci/image_scan_gate.py" in command
    assert '--platform "${platform}"' in command
    assert "--exceptions .trivyignore.yaml" in command
    assert "--no-fix" in command and "GITHUB_STEP_SUMMARY" in command
    assert 'exit "${status}"' in command
    _, upload = _step(PINNED, "Upload the scan report")
    assert upload["if"] == "always()" and upload["with"]["retention-days"] == 90
    assert upload["with"]["name"] == "image-scan-release-branch"


def test_the_release_branch_run_pushes_nothing_and_holds_no_secret() -> None:
    assert PINNED["permissions"] == {"contents": "read"}
    text = yaml.safe_dump(PINNED)
    for word in ("secrets.", "login-action", "docker login", "push", "cosign"):
        assert word not in text.replace("image-scan", ""), word


def test_each_job_uses_its_own_builder_and_removes_it() -> None:
    for job in (PINNED, BUILD):
        assert "github.run_id" in job["env"]["IMAGE_BUILDER"]
        assert "github.run_attempt" in job["env"]["IMAGE_BUILDER"]
        _, remove = _step(job, "Remove the builder")
        assert "always()" in remove["if"]
        assert 'docker buildx rm "${IMAGE_BUILDER}"' in remove["run"]
    assert "matrix.component" in BUILD["env"]["IMAGE_BUILDER"]


def test_the_release_builds_with_the_pin_check_before_it_pushes() -> None:
    tag_index, _ = _step(BUILD, "Check the release tag")
    index, pinned = _step(BUILD, "Build with the pin check (release)")
    push_index, push = _step(BUILD, "Push the pinned build (release)")
    assert tag_index < index < push_index
    assert pinned["run"].strip() == (
        'make image-build IMAGE_BUILD_FLAGS="--verify-pin --component ${COMPONENT}"'
    )
    assert "scripts/release_images.py push --component" in push["run"]
    assert push["id"] == "push"
    _, checkout = next(
        (i, s) for i, s in enumerate(_steps(BUILD)) if "actions/checkout" in str(s.get("uses"))
    )
    assert checkout["with"]["fetch-depth"] == 0
    # The login happens before the push and after the pin check.
    login_index, _ = _step(BUILD, "Log in to GHCR")
    assert index < login_index < push_index
    # Scan, sign, verify and record name the pushed (= pinned) digest.
    for name in (
        "Image reference",
        "Sign image and attest SBOM",
        "Verify signature and SBOM attestation",
        "Record the digest",
    ):
        _, step = _step(BUILD, name)
        assert step["env"]["DIGEST"] == "${{ steps.push.outputs.digest }}", name
    assert "steps.build.outputs.digest" not in yaml.safe_dump(BUILD)


def test_the_release_attests_and_verifies_the_provenance_beside_the_index() -> None:
    """MFR-05: the reproducible index carries no attestation; the provenance of
    the build is attached with the release key like the SBOM."""
    _, push = _step(BUILD, "Push the pinned build (release)")
    assert push["env"]["BUILDX_METADATA_PROVENANCE"] == "max"
    _, sign = _step(BUILD, "Sign image and attest SBOM")
    assert "--type slsaprovenance" in sign["run"]
    assert "provenance." in sign["run"]
    _, verify = _step(BUILD, "Verify signature and SBOM attestation")
    assert "--type slsaprovenance" in verify["run"]


def _path_filter(pattern: str) -> re.Pattern[str]:
    """The paths filter of GitHub Actions: ``**`` crosses directories, ``*`` does not."""
    parts = re.split(r"(\*\*/?|\*|\?)", pattern)
    regex = "".join(
        ".*" if part in ("**", "**/") else "[^/]*" if part == "*" else "[^/]" if part == "?"
        else re.escape(part)
        for part in parts
    )  # fmt: skip
    return re.compile(regex)


def _filtered(path: str, patterns: list[str]) -> bool:
    return any(_path_filter(pattern).fullmatch(path) for pattern in patterns)


def test_the_path_filter_reads_like_github_actions() -> None:
    assert _filtered("services/gateway/Dockerfile", ["services/**"])
    assert _filtered("vendor/papaia-kit/a/b.py", ["vendor/**"])
    assert not _filtered("services", ["services/**/x"])
    assert not _filtered("docs/a.md", ["*.md"])
    assert _filtered("LICENSE", ["LICENSE"])


def test_every_pull_request_that_changes_an_image_input_or_a_pin_runs_the_pin_check() -> None:
    """A change of any input moves revision and time, so the digests: the pin check must run."""
    paths = _on(IMAGES)["pull_request"]["paths"]
    probes = []
    for entry in release_images.INPUTS:
        probes.append(f"{entry}/any/file.txt" if (REPO / entry).is_dir() else entry)
    probes += [
        "scripts/release_images.py",
        "Makefile",
        "deploy/papaia-addon/docker-compose.yml",
        "deploy/papaia-addon/compose.override.yml",
        "deploy/papaia-addon/extra/docker-compose.dev.yaml",
        "deploy/papaia-addon/.env.example",
    ]
    for compose in release_images.compose_files(REPO):
        probes.append(compose.relative_to(REPO).as_posix())
    missing = [probe for probe in probes if not _filtered(probe, paths)]
    assert not missing, f"no pin check on a pull request that changes {missing}"
