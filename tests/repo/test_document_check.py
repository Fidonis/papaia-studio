"""The test set of the document check: files, cases and scoring fit together (ADR-0103)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "tests" / "document-check"


def _run(*command: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed commands of this repository
        command, capture_output=True, text=True, check=False, cwd=ROOT
    )


def test_cases_and_files_belong_together() -> None:
    result = _run(sys.executable, str(FOLDER / "make.py"), "--check")
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_set_has_every_kind_of_document() -> None:
    cases = json.loads((FOLDER / "cases.json").read_text("utf-8"))
    assert len(cases) >= 20
    assert {c["language"] for c in cases} == {"de", "en"}
    assert {c["format"] for c in cases} == {"jpg", "pdf", "scan"}
    assert {c["look"] for c in cases} >= {"clean", "skewed", "dark", "hand", "worn"}
    assert any(len(c["pages"]) > 1 for c in cases)
    files = {p.name for p in (FOLDER / "files").iterdir()}
    assert files == {c["file"] for c in cases}


def test_the_set_holds_waste_papers_with_every_trouble() -> None:
    cases = json.loads((FOLDER / "cases.json").read_text("utf-8"))
    papers = [c for c in cases if c["kind"] != "note"]
    assert len(papers) >= 12
    assert sum(c["language"] == "en" for c in papers) >= 2
    assert {c["format"] for c in papers} == {"jpg", "pdf", "scan"}
    assert {c["star"] for c in papers} == {"plain", "small", "smudged"}
    assert {c["light"] for c in papers if c["kind"] == "lab"} == {"good", "bad", "undecided"}


def _score(path: Path | str) -> dict[str, str]:
    """The lines of the report, by section and name."""
    result = _run("node", str(FOLDER / "score.mjs"), str(path))
    assert result.returncode == 0, result.stderr
    report, section = {}, ""
    for line in result.stdout.splitlines():
        if not line.startswith("  "):
            section = line.split(",")[0]
        else:
            report[f"{section}: {line[2:28].strip()}"] = line[28:]
    return report


def test_the_rules_alone_miss_nothing_on_the_true_text() -> None:
    report = _score("--truth")
    assert report["delivery notes: misses"].startswith("0 of 17")
    assert report["delivery notes: false alarms"].startswith("2 of 11")
    assert report["waste papers: misses"].startswith("0 of 8")
    assert report["waste papers: false alarms"].startswith("1 of 5")
    assert report["laboratory reports: wrongly good"].startswith("0 of 4")
    assert report["laboratory reports: other wrong results"].startswith("0 of 4")
    assert report["asterisks of waste codes: lost in the text"].startswith("0 of 6")
    assert report["digits: codes misread"].startswith("0 of")


def test_reading_mistakes_are_counted_on_their_own(tmp_path: Path) -> None:
    """Made-up bad readings: a lost and an added asterisk, wrong digits, a missing code."""
    cases = {c["id"]: c for c in json.loads((FOLDER / "cases.json").read_text("utf-8"))}

    def reading(name: str, *swaps: tuple[str, str], **fields: object) -> dict[str, object]:
        case = cases[name]
        pages = "\f".join(case["pages"])
        for old, new in swaps:
            assert old in pages
            pages = pages.replace(old, new)
        values = {**case["fields"], **fields}
        return {
            "pages": pages.split("\f"),
            "complete": True,
            "fields": {
                k: {"status": "not_read" if v is None else "read", "value": v, "in_text": True}
                for k, v in values.items()
            },
            "opinions": {},
        }

    readings = {
        "29-de-waste-asbestos": reading(
            "29-de-waste-asbestos", ("17 06 05*", "17 06 05"), waste_code="17 06 05"
        ),
        "34-de-waste-concrete": reading("34-de-waste-concrete", ("17 01 01", "17 01 01*")),
        "30-de-waste-star-small": reading(
            "30-de-waste-star-small", ("17 05 03*", "17 05 08"), waste_code="17 05 08"
        ),
        "32-de-waste-star-missing": reading(
            "32-de-waste-star-missing", ("17 06 03", "17 06 04"), waste_code="17 06 04"
        ),
        "38-en-waste-consignment": reading("38-en-waste-consignment", ("17 06 01*", "")),
        "02-en-lithium": reading("02-en-lithium", ("UN3480", "UN3490")),
        "45-de-lab-exceeded": reading("45-de-lab-exceeded", ("2.350", "2.35"), lead=235),
    }
    path = tmp_path / "answers.json"
    path.write_text(json.dumps({"readings": {k: [v] for k, v in readings.items()}}), "utf-8")
    report = _score(path)
    lost = report["asterisks of waste codes: lost in the text"]
    assert lost.startswith("2 of 4") and "29-de-waste-asbestos" in lost
    assert "29-de-waste-asbestos" in report["asterisks of waste codes: lost in the field"]
    assert "34-de-waste-concrete" in report["asterisks of waste codes: added"]
    misread = report["digits: codes misread"]
    assert "170503 as 170508" in misread and "3480 as 3490" in misread
    assert "38-en-waste-consignment" in report["digits: codes missing"]
    # 2.350 read as 235 turns "not within the limits" into "good": the worst mistake.
    assert "45-de-lab-exceeded" in report["laboratory reports: wrongly good"]
    # One wrong digit makes another valid, harmless code: no rule can notice that.
    assert "32-de-waste-star-missing" in report["waste papers: misses"]
