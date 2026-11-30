"""The pull request run holds every required check and nothing that needs a live stack.

Required checks per pull request (PLT-38-A1, STU-28-A1): lint, types, tests,
wording, licenses of every locked dependency, the static suite of the
contract package, the secret scan over the full history, the skip register
and the title check. Tests that can only pass against a running environment
(rights proof, mail and identity overlays, the MS SQL test server) are not
part of it; they run on the pairing level (PLT-38-A3, TS-11).
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / ".github" / "workflows"
MAKEFILE = (REPO / "Makefile").read_text(encoding="utf-8")

# Steps that start or need a running stack. None of them may run for a pull request.
LIVE_STACK = re.compile(
    r"docker compose\b[^\n]*\bup\b"
    r"|rights-proof"
    r"|PAPAIA_STUDIO_E2E_(?:RIGHTS_PROOF|ENTRA|MAIL|BASE_URL)"
    r"|PAPAIA_STUDIO_TEST_MSSQL_DSN"
    r"|--project=full-stack"
    r"|tests/smoke/"
)


def _workflow(name: str) -> dict[Any, Any]:
    data: dict[Any, Any] = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    return data


def _triggers(workflow: dict[Any, Any]) -> set[str]:
    # YAML 1.1 reads the bare key `on` as the boolean true.
    on = workflow.get("on", workflow.get(True))
    if isinstance(on, str):
        return {on}
    if isinstance(on, list):
        return set(on)
    return set(on or {})


def _runs_for_pull_requests(job: dict[str, Any]) -> bool:
    condition = str(job.get("if", ""))
    return "github.event_name != 'pull_request'" not in condition


def _pull_request_jobs() -> Iterator[tuple[str, str, dict[str, Any]]]:
    for path in sorted(WORKFLOWS.glob("*.yml")):
        workflow = _workflow(path.name)
        if "pull_request" not in _triggers(workflow):
            continue
        for name, job in workflow["jobs"].items():
            if _runs_for_pull_requests(job):
                yield path.name, name, job


def _script(job: dict[str, Any]) -> str:
    return "\n".join(str(step.get("run", "")) for step in job.get("steps", []))


def _pull_request_script() -> str:
    return "\n".join(_script(job) for _, _, job in _pull_request_jobs())


def _make_target(name: str) -> str:
    match = re.search(rf"^{re.escape(name)}:.*?(?=^\S|\Z)", MAKEFILE, re.MULTILINE | re.DOTALL)
    assert match is not None, f"make target {name} is missing"
    return match.group(0)


def test_pull_request_checks_wording_with_the_contract_package() -> None:
    assert "scripts/ci/kit_words.py" in _pull_request_script()


def test_pull_request_runs_the_glossary_word_check_with_a_current_export() -> None:
    script = _pull_request_script()
    assert "node scripts/i18n/export.mjs --check" in script
    assert "scripts/ci/check_glossary.py" in script
    assert "node --test scripts/i18n/export.test.mjs" in script


def test_make_check_glossary_checks_the_export_and_the_baseline() -> None:
    target = _make_target("check-glossary")
    assert "node scripts/i18n/export.mjs --check" in target
    assert "scripts/ci/check_glossary.py" in target
    assert "node --test scripts/i18n/export.test.mjs" in _make_target("test-i18n")
    assert "test-i18n" in _make_target("test").splitlines()[0]


def test_pull_request_checks_licenses_of_both_lock_files() -> None:
    script = _pull_request_script()
    command = re.search(r"papaia-kit licenses check[^\n]*", script)
    assert command is not None, "no license check in the pull request run"
    assert "--python-project ." in command.group(0)
    assert "--npm-lock package-lock.json" in command.group(0)
    # The shared policy of the vendored kit decides; a local policy file would
    # bypass it (PLT-40-A1, exceptions only in license-exceptions.toml).
    assert "--policy" not in command.group(0)
    assert "--policy" not in _make_target("check-licenses")


def test_pull_request_checks_the_project_license() -> None:
    # MIT everywhere: LICENSE, metadata, chart, image labels, SPDX headers (ADR-0083).
    assert "scripts/ci/license_check.py" in _pull_request_script()
    assert "scripts/ci/license_check.py" in _make_target("check-project-license")


def test_dependency_review_comment_names_the_project_license() -> None:
    ci = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
    assert "distributing papaia Studio under MIT" in ci


def test_pull_request_runs_the_static_suite_over_every_server_member() -> None:
    script = _pull_request_script()
    command = re.search(r"papaia-kit conformance static[^\n]*(?:\n\s+[^\n]*)*", script)
    assert command is not None, "no static suite in the pull request run"
    for member in ("services/control-plane", "services/gateway", "services/app-host"):
        assert member in command.group(0), member


def test_pull_request_checks_the_skip_register() -> None:
    assert "scripts/ci/skip_register.py" in _pull_request_script()


def test_pull_request_runs_the_repository_tests() -> None:
    assert re.search(r"pytest tests/repo\b", _pull_request_script())


def test_secret_scan_reads_the_full_history_on_every_pull_request() -> None:
    workflow = _workflow("security.yml")
    assert "pull_request" in _triggers(workflow)
    job = workflow["jobs"]["gitleaks"]
    checkout = job["steps"][0]
    assert checkout["with"]["fetch-depth"] == 0
    assert "gitleaks git" in _script(job)


def test_pull_request_title_is_checked() -> None:
    job = _workflow("ci.yml")["jobs"]["pr-title"]
    assert any("action-semantic-pull-request" in str(s.get("uses", "")) for s in job["steps"])


def test_no_pull_request_job_needs_a_live_stack() -> None:
    offending = [
        f"{workflow}:{name}"
        for workflow, name, job in _pull_request_jobs()
        if LIVE_STACK.search(_script(job))
    ]
    assert offending == []


def test_pull_request_python_run_deselects_pairing_tests() -> None:
    job = _workflow("ci.yml")["jobs"]["python"]
    assert re.search(r"pytest [^\n]*-m \"not pairing\"", _script(job).replace("\n", " "))
    assert '-m "not pairing"' in _make_target("test-py")


def test_pairing_tests_have_their_own_target() -> None:
    assert "-m pairing" in _make_target("test-pairing")


def test_pairing_marker_is_registered() -> None:
    config = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    markers = config["tool"]["pytest"]["ini_options"].get("markers", [])
    assert any(marker.startswith("pairing:") for marker in markers)


def test_make_lint_runs_the_repository_checks() -> None:
    lint = _make_target("lint").splitlines()[0]
    for target in (
        "check-words",
        "check-glossary",
        "check-licenses",
        "check-project-license",
        "check-static",
        "check-skips",
    ):
        assert target in lint, target


def test_make_test_runs_the_repository_tests() -> None:
    assert "test-repo" in _make_target("test").splitlines()[0]
