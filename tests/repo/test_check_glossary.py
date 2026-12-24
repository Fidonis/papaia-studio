"""Glossary word check without exceptions (scripts/ci/check_glossary.py, STU-30-A4).

A small module tree in ``tmp_path`` carries every source the check reads: the
catalog export, the glossary map, the gateway message table, the two mail
tables and a German guide. The tree has no finding, so it passes; each test
seeds one outdated term. There is no baseline file: any finding fails.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import check_glossary
import pytest
from papaia_kit.ui.words import InputError, WordFinding

REPO = Path(__file__).resolve().parents[2]
# Outdated terms of the kit glossary (replaced by "Not-Aus" / "Emergency stop").
OLD_DE = "Notabschaltung"
OLD_EN = "kill switch"
# The exception list that STUDIO-039 introduced and this check no longer reads.
FORMER_BASELINE = "ui/words-known.yaml"
CLEAN_DE = {"i18n:base.kill": "Not-Aus auslösen", "i18n:base.ok": "Gespeichert"}
MANDATORY = (
    "module_title",
    "mein_bereich",
    "sprache",
    "erscheinungsbild",
    "hilfe",
    "abmelden",
    "uebersicht",
    "verwaltung",
    "einstellungen",
    "aufgabe",
    "audit_log",
    "not_aus",
    "anbindung",
    "benachrichtigung",
)

GATEWAY = """\
_TEXTS = {
    "killed": ("The app is switched off.", "Die App ist abgeschaltet."),
}
_REASON_TEXTS = {
    "budget": ("The budget is used up.", "Das Budget ist aufgebraucht."),
}
"""
CORE = """\
_POLICY = {
    "killed": ("The function is switched off.", "Die Funktion ist abgeschaltet."),
}
_FIX = {
    "inline": (("Move the script", "Skript verschieben"), ("It moves.", "Es wird verschoben.")),
}
_PRESET_INVALID = ("This rule set is invalid.", "Dieses Regelwerk ist ungültig.")
_CHECK = {}
_CONFIG = {}
_REVIEW = {}
_BUILDER_CLIENTS = {}
_PRESET_FLOORS = {}
_PRESET_HELP = {}
_FALLBACK = {"en": "It failed.", "de": "Es ging nicht."}
"""
MAILS = """\
_TEXTS = {
    "de": {"subject": "Aufgabe: Prüfung {app}"},
    "en": {"subject": "Task: Review {app}"},
}
"""


def _entries(texts: dict[str, str]) -> str:
    rows = [{"key": key, "text": text, "kind": "text"} for key, text in sorted(texts.items())]
    return json.dumps(rows, ensure_ascii=False, indent=2) + "\n"


def _write(root: Path, rel: str, body: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def _module(root: Path, *, de: dict[str, str] | None = None) -> Path:
    """A module tree whose texts use the glossary terms only."""
    subprocess.run(["git", "init", "-q", str(root)], check=True)  # noqa: S603, S607
    de = de or CLEAN_DE
    en = {key: "Stopped" for key in de}
    _write(root, "i18n/export/de.json", _entries(de))
    _write(root, "i18n/export/en.json", _entries(en))
    places = "\n".join(f"  {place}: nicht vorhanden" for place in MANDATORY)
    _write(root, "i18n/glossary-map.yaml", f"version: 1\nmodule: studio\nmap:\n{places}\n")
    for rel, _, _ in check_glossary.GATEWAY_TEXTS:
        _write(root, rel, GATEWAY)
    for rel, _, _ in check_glossary.MAIL_TEXTS:
        _write(root, rel, MAILS)
    for rel, _, _ in check_glossary.CORE_TEXTS:
        _write(root, rel, CORE)
    _write(root, "apps/console/src/features/x/Page.tsx", "export const P = () => <p>Not-Aus</p>;\n")
    _write(root, "docs/guides/de/start.md", "# Start\n\nSo melden Sie sich an.\n")
    _write(root, "docs/adr/0001-terms.md", f"# Terms\n\nThe {OLD_EN} is renamed.\n")
    return root


def _run(root: Path, *args: str) -> int:
    return check_glossary.main(["--root", str(root), *args])


def test_clean_module_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _module(tmp_path)
    assert check_glossary.collect(root) == []
    assert _run(root) == 0
    assert "0 finding(s)" in capsys.readouterr().out


def test_repository_has_no_finding() -> None:
    found = [f"{f.location} {f.check} {f.message}" for f in check_glossary.collect(REPO)]
    assert found == []
    assert _run(REPO) == 0


def test_repository_has_no_baseline_file() -> None:
    assert not (REPO / FORMER_BASELINE).exists()
    assert not hasattr(check_glossary, "BASELINE")
    assert "words-known" not in (REPO / "Makefile").read_text(encoding="utf-8")
    assert "glossary-lower" not in (REPO / "Makefile").read_text(encoding="utf-8")


def test_lower_option_is_gone(tmp_path: Path) -> None:
    root = _module(tmp_path)
    with pytest.raises(SystemExit) as exc:
        _run(root, "--lower")
    assert exc.value.code == 2


@pytest.mark.parametrize(
    ("rel", "body", "file"),
    [
        (
            "i18n/export/de.json",
            _entries({**CLEAN_DE, "i18n:base.ok": f"{OLD_DE} anzeigen"}),
            "apps/console/src/i18n/de.ts",
        ),
        (
            "apps/console/src/features/x/Page.tsx",
            f"export const P = () => <p>{OLD_DE} auslösen</p>;\n",
            "apps/console/src/features/x/Page.tsx",
        ),
        ("docs/guides/de/start.md", f"# Start\n\nDie {OLD_DE} stoppt alles.\n", None),
        (check_glossary.MAIL_TEXTS[0][0], MAILS.replace("Prüfung", OLD_DE), None),
        (check_glossary.MAIL_TEXTS[1][0], MAILS.replace("Prüfung", OLD_DE), None),
        (check_glossary.GATEWAY_TEXTS[0][0], GATEWAY.replace("abgeschaltet", OLD_DE), None),
        (check_glossary.CORE_TEXTS[0][0], CORE.replace("ist abgeschaltet", f"hat {OLD_DE}"), None),
        (check_glossary.CORE_TEXTS[0][0], CORE.replace("Es wird", f"{OLD_DE} wird"), None),
        (check_glossary.CORE_TEXTS[0][0], CORE.replace("ist ungültig", f"hat {OLD_DE}"), None),
    ],
    ids=[
        "catalogue",
        "tsx",
        "docs",
        "mail",
        "digest-mail",
        "gateway",
        "core-message",
        "core-fix",
        "core-constant",
    ],
)
def test_seeded_outdated_term_fails(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    rel: str,
    body: str,
    file: str | None,
) -> None:
    root = _module(tmp_path)
    _write(root, rel, body)
    found = check_glossary.count(check_glossary.collect(root))
    assert found == {check_glossary.Row(file or rel, "W1", OLD_DE): 1}
    assert _run(root) == 1
    err = capsys.readouterr().err
    assert f"{file or rel}" in err
    assert OLD_DE in err


def test_former_baseline_file_excuses_nothing(tmp_path: Path) -> None:
    root = _module(tmp_path)
    _write(root, "docs/guides/de/start.md", f"# Start\n\nDie {OLD_DE} stoppt alles.\n")
    _write(
        root,
        FORMER_BASELINE,
        "version: 1\nrows:\n"
        f"- {{file: docs/guides/de/start.md, rule: W1, term: {OLD_DE}, count: 1}}\n",
    )
    assert _run(root) == 1


def test_code_in_an_indented_fence_is_not_text(tmp_path: Path) -> None:
    root = _module(tmp_path)
    guide = (
        '# Start\n\n- Add a page:\n\n  ```tsx\n  const kill = "kill switch";\n  ```\n\n'
        "  It is mounted.\n"
    )
    _write(root, "docs/guides/pages.md", guide)
    assert _run(root) == 0
    _write(root, "docs/guides/pages.md", guide.replace("It is mounted.", f"The {OLD_EN} stops."))
    found = check_glossary.count(check_glossary.collect(root))
    assert found == {check_glossary.Row("docs/guides/pages.md", "W1", OLD_EN): 1}


def test_engineering_docs_are_not_user_texts(tmp_path: Path) -> None:
    root = _module(tmp_path)
    _write(root, "docs/architecture/x.md", f"The {OLD_EN} stops every app.\n")
    assert _run(root) == 0


@pytest.mark.parametrize(
    ("location", "file"),
    [
        ("i18n/export/de.json#i18n:base.common.save", "apps/console/src/i18n/de.ts"),
        ("i18n/export/en.json#i18n/user:userArea.x", "apps/console/src/i18n/user.en.ts"),
        (
            "i18n/export/de.json#features/admin/i18n:adminArea.kill.title",
            "apps/console/src/features/admin/i18n/de.ts",
        ),
        (
            "i18n/export/en.json#features/admin/i18n/suite:suiteAdmin.x",
            "apps/console/src/features/admin/i18n/suite.en.ts",
        ),
        ("i18n/glossary-map.yaml#not_aus", "i18n/glossary-map.yaml"),
        ("docs/guides/de/pruefen.md:12", "docs/guides/de/pruefen.md"),
    ],
)
def test_source_file_of_a_finding(location: str, file: str) -> None:
    finding = WordFinding("W1", "ui", location, "de", "x", None, (), "m")
    assert check_glossary.source_file(finding) == file


def test_areas_split_the_summary() -> None:
    assert check_glossary.area("apps/console/src/i18n/release02.de.ts") == "top-level catalogues"
    assert check_glossary.area("apps/console/src/features/tour/i18n/de.ts") == "feature catalogues"
    assert check_glossary.area("apps/console/src/features/tour/i18n/en.ts") == "English"
    assert check_glossary.area("apps/console/src/i18n/en.ts") == "English"
    assert check_glossary.area("apps/console/src/App.tsx") == "TSX/docs/mails"
    assert check_glossary.area("docs/guides/de/pruefen.md") == "TSX/docs/mails"


def test_text_table_with_a_computed_value_is_an_input_error(tmp_path: Path) -> None:
    root = _module(tmp_path)
    _write(root, check_glossary.MAIL_TEXTS[0][0], '_TEXTS = {"de": {"a": "x" + y}, "en": {}}\n')
    with pytest.raises(InputError, match="non-literal"):
        check_glossary.collect(root)


def test_core_texts_are_read_in_both_languages(tmp_path: Path) -> None:
    root = _module(tmp_path)
    rel, _, _ = check_glossary.CORE_TEXTS[0]
    texts = {
        (lang, text)
        for name_layout in check_glossary.CORE_TEXTS
        for lang, _, text in check_glossary.table_texts(root, rel, *name_layout[1:])
    }
    assert ("en", "It moves.") in texts
    assert ("de", "Es wird verschoben.") in texts
    assert ("en", "Move the script") in texts
    assert ("de", "Dieses Regelwerk ist ungültig.") in texts


def test_core_catalogue_tables_are_all_checked() -> None:
    rel = check_glossary.CORE_TEXTS[0][0]
    source = (REPO / rel).read_text(encoding="utf-8")
    tables = {name for _, name, _ in check_glossary.CORE_TEXTS}
    defined = set(re.findall(r"^(_[A-Z_]+)(?::[^=\n]+)? = [({]", source, re.MULTILINE))
    assert defined == tables


def test_missing_text_table_is_an_input_error(tmp_path: Path) -> None:
    root = _module(tmp_path)
    _write(root, check_glossary.GATEWAY_TEXTS[0][0], "TEXTS = {}\n")
    assert _run(root) == 2
