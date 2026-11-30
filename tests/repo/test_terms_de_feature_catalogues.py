"""German feature catalogues use the glossary terms (STU-30-A4, S-24 no. 5).

The catalogues ``apps/console/src/features/**/i18n/*de.ts`` carry no finding
of the glossary word check any more; ``make check-glossary`` fails on any
finding, so a finding that comes back fails the build.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

import check_glossary
from papaia_kit.ui.words import WordFinding

REPO = Path(__file__).resolve().parents[2]
AREA = "feature catalogues"


@cache
def _findings() -> tuple[WordFinding, ...]:
    return tuple(check_glossary.collect(REPO))


def _is_german_feature_catalogue(file: str) -> bool:
    return check_glossary.area(file) == AREA


def test_area_is_the_german_feature_catalogues() -> None:
    src = check_glossary.CONSOLE_SOURCE
    assert _is_german_feature_catalogue(f"{src}/features/admin/i18n/de.ts")
    assert _is_german_feature_catalogue(f"{src}/features/admin/i18n/suite.de.ts")
    assert _is_german_feature_catalogue(f"{src}/features/builder/simple/i18n/de.ts")
    assert not _is_german_feature_catalogue(f"{src}/features/admin/i18n/en.ts")
    assert not _is_german_feature_catalogue(f"{src}/i18n/de.ts")


def test_german_feature_catalogues_have_no_finding() -> None:
    found = [
        f"{check_glossary.source_file(f)} {f.check} {f.message}"
        for f in _findings()
        if _is_german_feature_catalogue(check_glossary.source_file(f))
    ]
    assert found == []


def test_area_total_is_zero() -> None:
    assert check_glossary.totals(check_glossary.count(_findings()))[AREA] == 0
