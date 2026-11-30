"""Texts outside the catalogues use the glossary terms (STU-30-A4, S-24, S-26).

The text nodes of the console's TSX files, the messages of the gateway and of
the core catalogue (shown in the console), the mail templates and the user and
operator guides under ``docs/guides`` carry no finding of the glossary word
check. Beyond the word check, the German texts
keep three pairs apart that the kit glossary defines (entries 35/36, 45/50,
54/55): "Freigabe" is the decision of a second person and never enabling or
sharing, the building aid is the "Bauhilfe" and never named like the module
Assistant, and the "Datenwege" page is not named like the module Flow.
"""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path

import check_glossary
import pytest
from papaia_kit.ui.words import WordFinding

REPO = Path(__file__).resolve().parents[2]
AREA = "TSX/docs/mails"
GERMAN_GUIDES = sorted((REPO / "docs/guides/de").glob("*.md"))
GATEWAY_MESSAGES = REPO / check_glossary.GATEWAY_TEXTS[0][0]


@cache
def _findings() -> tuple[WordFinding, ...]:
    return tuple(check_glossary.collect(REPO))


def _german_texts() -> list[tuple[str, str]]:
    """``(where, text)`` of the German guides, message catalogues and mail tables."""
    out = [
        (f"{path.relative_to(REPO)}:{n}", line)
        for path in GERMAN_GUIDES
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
    ]
    tables = (*check_glossary.GATEWAY_TEXTS, *check_glossary.CORE_TEXTS, *check_glossary.MAIL_TEXTS)
    for rel, name, layout in tables:
        for lang, line, text in check_glossary.table_texts(REPO, rel, name, layout):
            if lang == "de":
                out.append((f"{rel}:{line}", text))
    return out


def test_tsx_docs_and_mails_have_no_finding() -> None:
    found = [
        f"{f.location} {f.check} {f.message}"
        for f in _findings()
        if check_glossary.area(check_glossary.source_file(f)) == AREA
    ]
    assert found == []


def test_every_area_is_at_zero() -> None:
    assert check_glossary.totals(check_glossary.count(_findings())) == dict.fromkeys(
        check_glossary.AREAS, 0
    )


def test_german_guides_are_read() -> None:
    names = {path.name for path in GERMAN_GUIDES}
    assert {"app-bau.md", "pruefen.md", "verwaltung-quellen.md"} <= names
    assert len(_german_texts()) > 500


# Enabling a function for apps, a model or a target is "freischalten" (as in
# the catalogue's "Anbindungen freischalten"); "freigeben" is the review, for
# example of a function an app version declares.
ENABLING = re.compile(
    r"(?:für\s+Apps|Modell\w*|Ziel)\s+(?:\w+\s+){0,6}(?:nicht\s+)?freigegeben"
    r"|freigegebene[snm]?\s+Modell"
    r"|Freigabe\s+je\s+Funktion",
    re.IGNORECASE,
)
# Sharing is "Teilen" (glossary entry 36).
SHARING = re.compile(r"Freigeben\s+für|Freigabe\s+zurück(?:nehmen|ziehen)", re.IGNORECASE)


@pytest.mark.parametrize(("pattern", "use"), [(ENABLING, "freischalten"), (SHARING, "teilen")])
def test_freigabe_is_only_the_second_persons_decision(pattern: re.Pattern[str], use: str) -> None:
    found = [
        f"{where}: {text.strip()} -> {use}"
        for where, text in _german_texts()
        if pattern.search(text)
    ]
    assert found == []


def test_building_aid_is_not_named_like_the_module_assistant() -> None:
    word = re.compile(r"(?<!\w)(?:Assistent\w*|Assistenz\w*|Bau-?\s*Helfer\w*)", re.IGNORECASE)
    found = [f"{where}: {text.strip()}" for where, text in _german_texts() if word.search(text)]
    assert found == []
    app_building = (REPO / "docs/guides/de/app-bau.md").read_text(encoding="utf-8")
    assert "Bauhilfe" in app_building


def test_data_paths_are_not_named_like_the_module_flow() -> None:
    guide = (REPO / "docs/guides/de/pruefen.md").read_text(encoding="utf-8")
    assert "Workflow" not in guide
    found = [
        f"{where}: {text.strip()}"
        for where, text in _german_texts()
        if re.search(r"Datenfl(?:uss|üsse)", text)
    ]
    assert found == []
