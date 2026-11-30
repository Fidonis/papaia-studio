"""Design gate of the console: pk-conform --design of the vendored kit (PLT-83, oberfl 3.8).

The CI job ``design`` serves the console build with the fixed API of the
console smoke server, runs ``pk-conform --design`` of the vendored npm package
over the pages of ``ui/pages.yaml`` in both themes and lets
``scripts/ci/check_design.py`` decide with ``ui/design-known.yaml``. The job
needs no repository secret and checks out no other repository.
"""

from __future__ import annotations

import json
import re
from importlib.resources import files
from pathlib import Path
from typing import Any

import check_design
import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
PAGES = yaml.safe_load((REPO / "ui" / "pages.yaml").read_text(encoding="utf-8"))
KNOWN = REPO / "ui" / "design-known.yaml"
# Only the tickets of this module that rebuild the pages remove a design finding.
REBUILD_TICKETS = {"STUDIO-022", "STUDIO-034"}


def _design_job() -> dict[str, Any]:
    workflow = yaml.safe_load((REPO / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    job: dict[str, Any] = workflow["jobs"]["design"]
    return job


# --- the known list -----------------------------------------------------------


def test_the_checks_are_the_design_checks_of_the_kit() -> None:
    review = (files("papaia_kit") / "_data" / "contract" / "design-review.md").read_text("utf-8")
    assert set(re.findall(r"^\| `([a-z-]+)` \|", review, re.MULTILINE)) == check_design.CHECKS


def test_design_known_is_well_formed() -> None:
    entries = check_design.parse_known(KNOWN.read_text(encoding="utf-8"))
    paths = {row["path"] for row in PAGES["pages"] if "path" in row}
    for entry in entries:
        assert entry.check in check_design.CHECKS
        assert entry.page in paths, f"{entry.page} is not a page of ui/pages.yaml"
        assert entry.ticket in REBUILD_TICKETS, f"{entry.page} {entry.check}: {entry.ticket}"


def test_design_known_is_empty_after_the_page_rebuild() -> None:
    """STUDIO-034 rebuilt every console page from the kit: no design finding is excused."""
    assert check_design.parse_known(KNOWN.read_text(encoding="utf-8")) == []


def test_a11y_known_is_well_formed() -> None:
    text = (REPO / "ui" / "a11y-known.yaml").read_text(encoding="utf-8")
    entries = yaml.safe_load(text) or []
    assert isinstance(entries, list)
    paths = {row["path"] for row in PAGES["pages"] if "path" in row}
    for entry in entries:
        assert set(entry) == {"rule", "page", "ticket", "reason"}
        assert entry["page"] in paths
        assert entry["ticket"] in REBUILD_TICKETS


def test_the_gate_runs_on_every_page_without_a_parameter() -> None:
    expected = [row["path"] for row in PAGES["pages"] if "path" in row and "{" not in row["path"]]
    assert check_design.design_pages(REPO / "ui" / "pages.yaml") == expected
    assert "/apps" in expected
    assert "/build/new" in expected
    assert "/help" in expected
    assert "/_kit/specimen" in expected


@pytest.mark.parametrize(
    "text",
    [
        "- check: font\n  page: /catalog\n  ticket: STUDIO-034\n",  # reason missing
        "- check: font\n  page: /catalog\n  ticket: STUDIO-034\n  reason: short\n",
        "- check: font\n  page: /catalog\n  ticket: STUDIO-034\n  reason: ten chars or more\n"
        "  colour: red\n",
        "- check: font\n  check: font\n",
        "  check: font\n",
        "- check: font\n  page: /catalog\n  ticket: STUDIO-034\n  reason: 'single quoted reason'\n",
        "- check: Font\n  page: /catalog\n  ticket: STUDIO-034\n  reason: ten chars or more\n",
        "- check: font\n  page: /catalog\n  ticket: STUDIO-034\n  reason: ten chars or more\n" * 2,
    ],
)
def test_a_malformed_known_list_is_refused(text: str) -> None:
    with pytest.raises(check_design.KnownListError):
        check_design.parse_known(text)


# --- the gate -------------------------------------------------------------------


def _report(*findings: tuple[str, str], a11y_ok: bool = True) -> dict[str, Any]:
    return {
        "format": "papaia.pk-design/1",
        "status": "fail" if findings or not a11y_ok else "pass",
        "pages": [
            {"page": page, "theme": "light", "viewport": "desktop", "findings": [{"check": c}]}
            for page, c in findings
        ],
        "a11y": {"ok": a11y_ok},
    }


def _known(*entries: tuple[str, str]) -> list[check_design.KnownEntry]:
    return [
        check_design.KnownEntry(check=c, page=p, ticket="STUDIO-034", reason="until the rebuild")
        for c, p in entries
    ]


def test_a_listed_finding_passes() -> None:
    result = check_design.evaluate(_report(("/catalog", "font")), _known(("font", "/catalog")))
    assert result.ok
    assert len(result.listed) == 1


def test_an_unlisted_finding_fails() -> None:
    result = check_design.evaluate(_report(("/catalog", "font")), _known())
    assert not result.ok
    assert result.unlisted == [check_design.Finding("/catalog", "light", "desktop", "font")]


def test_a_stale_entry_fails() -> None:
    result = check_design.evaluate(_report(), _known(("font", "/catalog")))
    assert not result.ok
    assert len(result.stale) == 1


def test_a_placeholder_matches_one_segment() -> None:
    known = _known(("font", "/my-apps/{app_id}"))
    assert check_design.evaluate(_report(("/my-apps/a1", "font")), known).ok
    assert not check_design.evaluate(_report(("/my-apps/a1/versions", "font")), known).ok


def test_a_failed_accessibility_part_fails() -> None:
    assert not check_design.evaluate(_report(a11y_ok=False), []).ok


@pytest.mark.parametrize(
    "doc",
    [
        {},
        {"format": "papaia.pk-design/1", "status": "pass", "pages": {}, "a11y": {"ok": True}},
        {"format": "papaia.pk-design/1", "status": "maybe", "pages": [], "a11y": {"ok": True}},
        {"format": "papaia.pk-design/1", "status": "pass", "pages": [], "a11y": {}},
    ],
)
def test_a_malformed_report_is_refused(doc: dict[str, Any]) -> None:
    with pytest.raises(check_design.ReportError):
        check_design.evaluate(doc, [])


def test_main_reports_without_quoting_values(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = tmp_path / "report.json"
    report.write_text(json.dumps(_report(("/catalog", "font"))), encoding="utf-8")
    known = tmp_path / "known.yaml"
    known.write_text("", encoding="utf-8")
    assert check_design.main(["--report", str(report), "--known", str(known)]) == 1
    assert "/catalog (light, desktop) font: not listed" in capsys.readouterr().err
    known.write_text(
        "- check: font\n  page: /catalog\n  ticket: STUDIO-034\n  reason: until the rebuild\n",
        encoding="utf-8",
    )
    assert check_design.main(["--report", str(report), "--known", str(known)]) == 0
    report.write_text("{not json", encoding="utf-8")
    assert check_design.main(["--report", str(report), "--known", str(known)]) == 2


# --- the CI job -----------------------------------------------------------------


def test_the_design_job_uses_no_secret() -> None:
    job = _design_job()
    text = json.dumps(job)
    assert "secrets." not in text
    assert "github.token" not in text
    assert "GITHUB_TOKEN" not in text
    for step in job["steps"]:
        with_ = step.get("with", {})
        assert "token" not in with_
        assert "repository" not in with_, "the job checks out no other repository"


def test_the_design_job_runs_the_vendored_kit() -> None:
    runs = "\n".join(step.get("run", "") for step in _design_job()["steps"])
    assert "scripts/design-tools.sh" in runs
    assert "scripts/design-check.sh" in runs
    for script in ("design-tools.sh", "design-check.sh"):
        text = (REPO / "scripts" / script).read_text(encoding="utf-8")
        assert "git clone" not in text
        assert "papaia-kit.git" not in text
    tools = (REPO / "scripts" / "design-tools.sh").read_text(encoding="utf-8")
    assert "kit-js.lock" in tools
    assert "npm ci" in tools
    check = (REPO / "scripts" / "design-check.sh").read_text(encoding="utf-8")
    assert "--design" in check
    assert "--themes light,dark" in check
    assert "ui/design-known.yaml" in check


def test_the_peers_of_the_design_tools_are_the_versions_of_the_kit() -> None:
    spec = yaml.safe_load(
        (files("papaia_kit") / "_data" / "contract" / "specimen.yaml").read_text("utf-8")
    )
    pinned = json.loads((REPO / "scripts/design/package.json").read_text(encoding="utf-8"))
    tools = spec["tools"]
    assert pinned["dependencies"] == {
        "axe-core": tools["axe_core"],
        "playwright-core": tools["playwright"],
    }
