"""scripts/ci/image_scan_gate.py: fixable findings block, the rest is reported (PLT-36-A4).

The gate reads the complete Trivy JSON report of one image and one platform.
A CRITICAL or HIGH finding with a fixed version fails it unless a digest-scoped,
time-boxed third-party entry covers it; a CRITICAL or HIGH finding without a
fix passes and is listed in ``no-fix.txt``, the output and the step summary.
The seeded reports under ``fixtures/image-scan`` are the ones the CI self test
runs (``scripts/ci/scan-gate-self-test.sh``).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import image_scan_gate as gate
import pytest
import yaml
from release_check import OWN_PREFIX

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "tests" / "repo" / "fixtures" / "image-scan"
FIXABLE = FIXTURES / "seed-fixable.json"
NO_FIX = FIXTURES / "seed-no-fix.json"
MULTI_FIXABLE = FIXTURES / "seed-multi-version-fixable.json"
MULTI_MEDIUM = FIXTURES / "seed-multi-version-medium.json"
SELF_TEST = REPO / "scripts" / "ci" / "scan-gate-self-test.sh"

PG_REPO = "docker.io/library/postgres"
PG_DIGEST = "sha256:" + "ab" * 32
PG_PINNED = f"{PG_REPO}:16.16-alpine@{PG_DIGEST}"
SOCAT_REPO = "docker.io/alpine/socat"
SOCAT_DIGEST = "sha256:" + "cd" * 32
SOCAT_PINNED = f"{SOCAT_REPO}:1.8.1.3@{SOCAT_DIGEST}"
OWN_IMAGE = "ghcr.io/fidonis/papaia-studio-gateway:0.2.0"
TODAY = date.today()
BASH = shutil.which("bash") or "/bin/bash"


def _entry(**changes: Any) -> dict[str, Any]:
    added = TODAY - timedelta(days=1)
    entry: dict[str, Any] = {
        "id": "CVE-2099-10002",
        "image": f"{PG_REPO}@{PG_DIGEST}",
        "package": "seedlib-high",
        "reason": "Distribution fix available, upstream image not rebuilt yet.",
        "added": added.isoformat(),
        "expires": (added + timedelta(days=14)).isoformat(),
        "countersignature": "pending",
    }
    entry.update(changes)
    return {key: value for key, value in entry.items() if value is not None}


def _root(tmp_path: Path, entries: list[dict[str, Any]] | None = None) -> Path:
    root = tmp_path / "root"
    addon = root / "deploy" / "papaia-addon"
    addon.mkdir(parents=True)
    compose = {
        "services": {
            "postgres": {"image": f"${{PAPAIA_STUDIO_POSTGRES_IMAGE:-{PG_PINNED}}}"},
            "socat": {"image": f"${{PAPAIA_STUDIO_SOCAT_IMAGE:-{SOCAT_PINNED}}}"},
            "gateway": {"image": f"${{PAPAIA_STUDIO_GATEWAY_IMAGE:-{OWN_IMAGE}}}"},
        }
    }
    (addon / "docker-compose.yml").write_text(yaml.safe_dump(compose), encoding="utf-8")
    (root / ".trivyignore.yaml").write_text(
        yaml.safe_dump({"vulnerabilities": entries or []}), encoding="utf-8"
    )
    return root


def _gate(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    report: Path,
    image: str = "example.invalid/seed:1",
    entries: list[dict[str, Any]] | None = None,
    *,
    extra: tuple[str, ...] = (),
) -> tuple[int, str, list[str], str]:
    root = _root(tmp_path, entries)
    no_fix = tmp_path / "out" / "no-fix.txt"
    summary = tmp_path / "out" / "summary.md"
    code = gate.main(
        [
            "--root",
            str(root),
            "--report",
            str(report),
            "--image",
            image,
            "--platform",
            "linux/amd64",
            "--exceptions",
            str(root / ".trivyignore.yaml"),
            "--no-fix",
            str(no_fix),
            "--summary",
            str(summary),
            *extra,
        ]
    )
    captured = capsys.readouterr()
    lines = no_fix.read_text(encoding="utf-8").splitlines() if no_fix.exists() else []
    text = summary.read_text(encoding="utf-8") if summary.exists() else ""
    return code, captured.out + captured.err, lines, text


def _report(tmp_path: Path, *vulns: dict[str, Any]) -> Path:
    path = tmp_path / "report.json"
    path.write_text(
        json.dumps(
            {"SchemaVersion": 2, "Results": [{"Target": "t", "Vulnerabilities": list(vulns)}]}
        ),
        encoding="utf-8",
    )
    return path


def _vuln(vid: str, package: str, severity: str, fixed: str | None) -> dict[str, Any]:
    vuln = {
        "VulnerabilityID": vid,
        "PkgName": package,
        "InstalledVersion": "1.0",
        "Severity": severity,
    }
    if fixed is not None:
        vuln["FixedVersion"] = fixed
    return vuln


# --- seeded reports ---------------------------------------------------------


def test_fixable_critical_and_high_fail_and_are_named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, no_fix, summary = _gate(tmp_path, capsys, FIXABLE)
    assert code == 1
    for vid, package in (
        ("CVE-2099-10001", "seedlib-critical"),
        ("CVE-2099-10002", "seedlib-high"),
    ):
        assert any(vid in line and package in line and "FAIL" in line for line in out.splitlines())
    assert "CVE-2099-10003" not in out.replace("medium 1", ""), "medium is counted, not listed"
    assert no_fix == []
    assert "| example.invalid/seed:1 | linux/amd64 | 2 | 0 | 0 | 1 | 0 | 0 |" in summary


def test_findings_without_a_fix_pass_and_are_listed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, no_fix, summary = _gate(tmp_path, capsys, NO_FIX)
    assert code == 0
    assert no_fix == [
        "example.invalid/seed:1 linux/amd64 CVE-2099-20001 seedlib-critical 1.0.0-1 CRITICAL",
        "example.invalid/seed:1 linux/amd64 CVE-2099-20002 seedlib-high 2.0.0-1 HIGH",
    ]
    for vid in ("CVE-2099-20001", "CVE-2099-20002"):
        assert sum(vid in line and "NO FIX" in line for line in out.splitlines()) == 1
    assert "CVE-2099-20003" not in no_fix[0] + no_fix[1]
    assert "| example.invalid/seed:1 | linux/amd64 | 0 | 0 | 2 | 0 | 1 | 0 |" in summary


def test_titles_and_descriptions_are_never_printed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for report in (FIXABLE, NO_FIX):
        _, out, no_fix, summary = _gate(tmp_path / report.stem, capsys, report)
        assert "seeded title" not in out + "\n".join(no_fix) + summary
        assert "seeded description" not in out + summary


def test_reports_of_several_platforms_append(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _root(tmp_path)
    out_dir = tmp_path / "out"
    for platform in ("linux/amd64", "linux/arm64"):
        gate.main(
            [
                "--root", str(root), "--report", str(NO_FIX), "--image", "example.invalid/seed:1",
                "--platform", platform, "--exceptions", str(root / ".trivyignore.yaml"),
                "--no-fix", str(out_dir / "no-fix.txt"), "--summary", str(out_dir / "summary.md"),
            ]
        )  # fmt: skip
    capsys.readouterr()
    lines = (out_dir / "no-fix.txt").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 4 and sum("linux/arm64" in line for line in lines) == 2
    summary = (out_dir / "summary.md").read_text(encoding="utf-8")
    assert summary.count("| Image | Platform |") == 1, "one table header per summary"
    assert summary.count("| example.invalid/seed:1 |") == 2


def test_duplicate_findings_are_one_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    vuln = _vuln("CVE-2099-30001", "seedlib", "HIGH", None)
    code, _, no_fix, _ = _gate(tmp_path, capsys, _report(tmp_path, vuln, dict(vuln)))
    assert code == 0 and len(no_fix) == 1


# --- fixed versions as Trivy writes them ------------------------------------
# For language packages (Go stdlib, pip, npm, GHSA advisories) Trivy writes
# every fixed release line into one FixedVersion, separated by ", ".


def test_a_high_finding_fixed_in_several_versions_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, no_fix, summary = _gate(tmp_path, capsys, MULTI_FIXABLE)
    assert code == 1
    fail = [line for line in out.splitlines() if "FAIL" in line]
    assert len(fail) == 1
    assert fail[0].endswith("HIGH CVE-2099-40001 stdlib v1.24.4 fixed in 1.24.13,1.25.7")
    assert "GHSA-seed-40aa-40bb" not in out, "medium is counted, not listed"
    assert no_fix == []
    assert "| example.invalid/seed:1 | linux/amd64 | 1 | 0 | 0 | 1 | 0 | 0 |" in summary


def test_medium_and_low_findings_fixed_in_several_versions_are_only_counted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, no_fix, summary = _gate(tmp_path, capsys, MULTI_MEDIUM)
    assert code == 0, out
    assert no_fix == ["example.invalid/seed:1 linux/amd64 CVE-2099-40004 seedlib-high 2.0.0-1 HIGH"]
    assert "medium 1, low 1, unknown 0" in out
    assert "| example.invalid/seed:1 | linux/amd64 | 0 | 0 | 1 | 1 | 1 | 0 |" in summary


def test_an_entry_waives_a_finding_fixed_in_several_versions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = _entry(id="CVE-2099-40001", package="stdlib")
    code, out, _, _ = _gate(tmp_path, capsys, MULTI_FIXABLE, PG_PINNED, [entry])
    assert code == 0, out
    assert "EXCEPTED HIGH CVE-2099-40001 stdlib v1.24.4 fixed in 1.24.13,1.25.7" in out


@pytest.mark.parametrize(
    "fixed",
    [
        "1.24.13, 1.25.7\n::error::injected",
        "1.24.13,\n1.25.7",
        "1.24.13, ::error::injected",
        "1.24.13, 1.25::7",
        "1.25::7",
        "1.24.13,, 1.25.7",
        "1.24.13, ",
        ", 1.25.7",
        "1.24.13,  1.25.7",
        "1.24.13 1.25.7",
        "1.24.13,\t1.25.7",
        "1.24.13, 1.25.7\u0007",
        ", ".join(["1.0"] * 40),
        "1." + "9" * 300,
    ],
)
@pytest.mark.parametrize("field", ["FixedVersion", "InstalledVersion"])
@pytest.mark.parametrize("severity", ["MEDIUM", "HIGH"])
def test_malformed_version_lists_fail_closed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], fixed: str, field: str, severity: str
) -> None:
    vuln = _vuln("CVE-2099-40005", "stdlib", severity, "1.24.13")
    vuln[field] = fixed
    code, out, _, _ = _gate(tmp_path, capsys, _report(tmp_path, vuln))
    assert code == 2, out
    assert "::error::injected" not in out


# --- third-party exceptions -------------------------------------------------


def test_fourteen_day_entry_waives_exactly_its_fixable_finding(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _, summary = _gate(tmp_path, capsys, FIXABLE, PG_PINNED, [_entry()])
    assert code == 1, "the CRITICAL finding is not covered"
    assert any("EXCEPTED" in line and "CVE-2099-10002" in line for line in out.splitlines())
    assert any("FAIL" in line and "CVE-2099-10001" in line for line in out.splitlines())
    assert not any("FAIL" in line and "CVE-2099-10002" in line for line in out.splitlines())
    assert f"| {PG_PINNED} | linux/amd64 | 1 | 1 | 0 |" in summary


def test_entries_for_every_fixable_finding_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entries = [_entry(), _entry(id="CVE-2099-10001", package="seedlib-critical")]
    code, out, _, _ = _gate(tmp_path, capsys, FIXABLE, PG_PINNED, entries)
    assert code == 0, out


def test_a_release_refuses_an_entry_without_countersignature(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for index, signature in enumerate(("pending", " Pending ")):
        code, out, _, _ = _gate(
            tmp_path / str(index), capsys, FIXABLE, PG_PINNED,
            [_entry(id="CVE-2099-10001", package="seedlib-critical", countersignature=signature),
             _entry(countersignature=signature)],
            extra=("--release",),
        )  # fmt: skip
        assert code == 1
        assert out.count("REFUSED") == 2 and "countersignature" in out
        assert sum("FAIL" in line for line in out.splitlines()) == 2, "nothing is waived"


def test_a_release_accepts_countersigned_entries(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    signed = "J. Doe 2026-11-25"
    entries = [
        _entry(id="CVE-2099-10001", package="seedlib-critical", countersignature=signed),
        _entry(countersignature=signed),
    ]
    code, out, _, _ = _gate(tmp_path, capsys, FIXABLE, PG_PINNED, entries, extra=("--release",))
    assert code == 0, out
    assert "countersignature: signed" in out


def test_fifteen_day_entry_is_refused_and_waives_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    added = TODAY - timedelta(days=1)
    entry = _entry(expires=(added + timedelta(days=15)).isoformat())
    code, out, _, _ = _gate(tmp_path, capsys, FIXABLE, PG_PINNED, [entry])
    assert code == 1
    assert "14 days" in out
    assert not any("EXCEPTED" in line for line in out.splitlines())


def test_entry_without_a_digest_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = _entry(image=f"{PG_REPO}:16.16-alpine")
    code, out, _, _ = _gate(tmp_path, capsys, NO_FIX, PG_PINNED, [entry])
    assert code == 1, "a refused entry fails the run even without a fixable finding"
    assert "sha256" in out


def test_entry_for_another_digest_waives_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = _entry(image=f"{SOCAT_REPO}@{SOCAT_DIGEST}")
    code, out, _, _ = _gate(tmp_path, capsys, FIXABLE, PG_PINNED, [entry])
    assert code == 1
    assert not any("EXCEPTED" in line for line in out.splitlines())
    assert any("FAIL" in line and "CVE-2099-10002" in line for line in out.splitlines())


def test_entry_for_a_digest_that_is_no_longer_pinned_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    stale = f"{PG_REPO}@sha256:" + "ef" * 32
    code, out, _, _ = _gate(
        tmp_path,
        capsys,
        FIXABLE,
        f"{PG_REPO}:16.15-alpine@sha256:{'ef' * 32}",
        [_entry(image=stale)],
    )
    assert code == 1
    assert "not pinned" in out
    assert not any("EXCEPTED" in line for line in out.splitlines())


def test_expired_entry_fails_the_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    entry = _entry(added="2020-01-01", expires="2020-01-10")
    code, out, _, _ = _gate(tmp_path, capsys, NO_FIX, PG_PINNED, [entry])
    assert code == 1
    assert "expired" in out


def test_entry_added_in_the_future_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    added = TODAY + timedelta(days=3)
    entry = _entry(added=added.isoformat(), expires=(added + timedelta(days=14)).isoformat())
    code, out, _, _ = _gate(tmp_path, capsys, FIXABLE, PG_PINNED, [entry])
    assert code == 1 and "future" in out


def test_own_images_take_no_exception(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    own = f"ghcr.io/fidonis/papaia-studio-gateway@{PG_DIGEST}"
    code, out, _, _ = _gate(
        tmp_path,
        capsys,
        FIXABLE,
        f"ghcr.io/fidonis/papaia-studio-gateway:0.2.0@{PG_DIGEST}",
        [_entry(image=own)],
    )
    assert code == 1
    assert "own image" in out
    assert not any("EXCEPTED" in line for line in out.splitlines())


def test_entry_covering_a_finding_without_a_fix_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = _entry(id="CVE-2099-20002", package="seedlib-high")
    code, out, no_fix, _ = _gate(tmp_path, capsys, NO_FIX, PG_PINNED, [entry])
    assert code == 1
    assert "without a fix" in out
    assert any("CVE-2099-20002" in line for line in no_fix), "the report still lists it"


@pytest.mark.parametrize(
    "change",
    [
        {"unexpected": "field"},
        {"countersignature": None},
        {"reason": ""},
        {"package": None},
        {"id": "not an id"},
        {"added": "25.11.2026"},
    ],
)
def test_malformed_entries_are_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], change: dict[str, Any]
) -> None:
    code, out, _, _ = _gate(tmp_path, capsys, FIXABLE, PG_PINNED, [_entry(**change)])
    assert code == 1
    assert not any("EXCEPTED" in line for line in out.splitlines())


def test_unknown_top_level_keys_of_the_exception_file_are_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _root(tmp_path)
    (root / ".trivyignore.yaml").write_text("misconfigurations: []\n", encoding="utf-8")
    code = gate.main(
        ["--root", str(root), "--report", str(NO_FIX), "--image", "example.invalid/seed:1",
         "--platform", "linux/amd64", "--exceptions", str(root / ".trivyignore.yaml"),
         "--no-fix", str(tmp_path / "no-fix.txt")]
    )  # fmt: skip
    assert code == 2


# --- input validation -------------------------------------------------------


@pytest.mark.parametrize(
    "report",
    [
        "not json",
        json.dumps([]),
        json.dumps({"SchemaVersion": 1, "Results": []}),
        json.dumps({"SchemaVersion": 2, "Results": {}}),
        json.dumps({"SchemaVersion": 2, "Results": [{"Vulnerabilities": [{"PkgName": "x"}]}]}),
        json.dumps(
            {
                "SchemaVersion": 2,
                "Results": [
                    {
                        "Vulnerabilities": [
                            {
                                "VulnerabilityID": "CVE-2099-1",
                                "PkgName": "x\n::error::injected",
                                "InstalledVersion": "1",
                                "Severity": "HIGH",
                            }
                        ]
                    }
                ],
            }
        ),
        json.dumps(
            {
                "SchemaVersion": 2,
                "Results": [
                    {
                        "Vulnerabilities": [
                            {
                                "VulnerabilityID": "CVE-2099-1",
                                "PkgName": "x",
                                "InstalledVersion": "1",
                                "Severity": "SEVERE",
                            }
                        ]
                    }
                ],
            }
        ),
    ],
)
def test_malformed_reports_fail_closed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], report: str
) -> None:
    path = tmp_path / "bad.json"
    path.write_text(report, encoding="utf-8")
    code, out, _, _ = _gate(tmp_path, capsys, path)
    assert code == 2
    assert "::error::injected" not in out


@pytest.mark.parametrize("image", ["", "UPPER/case:1", "a b", "x:1@sha256:short", "x;rm"])
def test_malformed_image_references_are_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], image: str
) -> None:
    code, _, _, _ = _gate(tmp_path, capsys, NO_FIX, image)
    assert code == 2


def test_an_empty_report_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "empty.json"
    path.write_text(json.dumps({"SchemaVersion": 2}), encoding="utf-8")
    code, _, no_fix, summary = _gate(tmp_path, capsys, path)
    assert code == 0 and no_fix == []
    assert "| 0 | 0 | 0 | 0 | 0 | 0 |" in summary


# --- the real tree and the CI self test -------------------------------------


def test_the_real_exception_file_is_valid() -> None:
    entries, refusals = gate.load_exceptions(
        REPO / ".trivyignore.yaml", gate.pinned_third_party(REPO), TODAY
    )
    assert refusals == []
    for entry in entries:
        assert not entry.image.startswith(OWN_PREFIX)


def test_the_ci_self_test_passes_with_the_real_gate() -> None:
    env = dict(os.environ, PATH=f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}")
    result = subprocess.run(  # noqa: S603 - repository script, fixed arguments
        [BASH, str(SELF_TEST)], cwd=REPO, env=env, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_ci_self_test_notices_a_gate_that_stopped_gating(tmp_path: Path) -> None:
    # A copy of the tree whose gate passes everything: the self test must fail.
    (tmp_path / "scripts" / "ci").mkdir(parents=True)
    shutil.copy(SELF_TEST, tmp_path / "scripts" / "ci" / SELF_TEST.name)
    (tmp_path / "scripts" / "ci" / "image_scan_gate.py").write_text(
        "import sys\nsys.exit(0)\n", encoding="utf-8"
    )
    shutil.copytree(FIXTURES, tmp_path / "tests" / "repo" / "fixtures" / "image-scan")
    shutil.copy(REPO / ".trivyignore.yaml", tmp_path / ".trivyignore.yaml")
    env = dict(os.environ, PATH=f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}")
    result = subprocess.run(  # noqa: S603 - copied repository script, fixed arguments
        [BASH, str(tmp_path / "scripts" / "ci" / SELF_TEST.name)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "stopped gating" in result.stdout + result.stderr


def test_the_rule_and_the_monthly_review_are_documented() -> None:
    release = (REPO / "docs" / "operations" / "release.md").read_text(encoding="utf-8")
    for text in (
        "no-fix.txt",
        "image-scan-<component>",
        "GITHUB_STEP_SUMMARY",
        "14 days",
        "### Monthly review",
        "| Date | Run | Without fix per image | Actions |",
        "first working day",
    ):
        assert text in release, text
    header = (REPO / ".trivyignore.yaml").read_text(encoding="utf-8").split("\nvulnerabilities")[0]
    assert "docs/operations/release.md" in header and "Monthly review" in header
    assert "14 days" in header
