"""Catalog search rules (ADR-0063): folding, all words, ranking, typo tolerance, suggestions."""

from __future__ import annotations

import pytest

from papaia_studio_control_plane.services import search


@pytest.mark.parametrize(
    ("text", "folded"),
    [
        ("Übersicht", "ubersicht"),
        ("Uebersicht", "ubersicht"),
        ("Straße", "strasse"),
        ("Weihnachts-Bingo", "weihnachts bingo"),
        ("  Café   Créme!", "cafe creme"),
    ],
)
def test_fold(text: str, folded: str) -> None:
    assert search.fold(text) == folded


def test_query_words_are_unique_and_bounded() -> None:
    assert search.query_words("Bingo bingo BINGO") == ["bingo"]
    assert len(search.query_words(" ".join(f"w{i}" for i in range(20)))) == search.MAX_QUERY_WORDS


@pytest.mark.parametrize(
    "query",
    [
        "Bingo",
        "Weihnachts Bingo",
        "bingo weihnacht",
        "weihnachtsbingo",
        "WEIHNACHTS-BINGO",
    ],
)
def test_word_order_compounds_and_case(query: str) -> None:
    assert search.rank(search.query_words(query), "Weihnachts-Bingo") == search.RANK_NAME


def test_umlauts_with_and_without_transcription() -> None:
    for query in ("Übersicht", "Uebersicht", "ubersicht"):
        assert search.rank(search.query_words(query), "Urlaubsübersicht") == search.RANK_NAME


def test_every_word_is_required() -> None:
    assert search.rank(search.query_words("bingo urlaub"), "Weihnachts-Bingo") is None


def test_name_hits_rank_before_description_hits() -> None:
    wanted = search.query_words("rechnung")
    assert search.rank(wanted, "Rechnungsfreigabe", "") == search.RANK_NAME
    assert search.rank(wanted, "Freigaben", "Prüft jede Rechnung") == search.RANK_TEXT


def test_typos_are_tolerated_for_longer_words_only() -> None:
    assert search.rank(search.query_words("bngo"), "Weihnachts-Bingo") == search.RANK_TOLERANT
    assert search.rank(search.query_words("bnigo"), "Bingo") == search.RANK_TOLERANT
    assert search.rank(search.query_words("weihnahctsfeier"), "Weihnachtsfeier am Freitag") == (
        search.RANK_TOLERANT
    )
    # three letters: exact only, otherwise nearly everything would match
    assert search.rank(search.query_words("bng"), "Bingo") is None
    # one edit too many
    assert search.rank(search.query_words("bxxgo"), "Bingo") is None


def test_short_words_do_not_span_word_breaks() -> None:
    assert search.rank(search.query_words("ow"), "Bingo Weihnachten") is None


def test_empty_query_matches_everything() -> None:
    assert search.rank([], "anything") == search.RANK_NAME


def test_edit_distance_stops_at_the_limit() -> None:
    assert search.edit_distance("bingo", "bingo", 1) == 0
    assert search.edit_distance("bingo", "bnigo", 1) == 1
    assert search.edit_distance("bingo", "banjo", 1) == 2  # noqa: PLR2004
    assert search.edit_distance("a", "abcdef", 2) == 3  # noqa: PLR2004


def test_suggestion_replaces_unknown_words() -> None:
    texts = ["Weihnachts-Bingo", "Urlaubsantrag für das Team"]
    assert search.suggestion("Urlaubsantrg", texts) == "Urlaubsantrag"
    assert search.suggestion("Bingo Weihnahcts", texts) == "Bingo Weihnachts"


def test_no_suggestion_when_nothing_changes_or_nothing_fits() -> None:
    texts = ["Weihnachts-Bingo"]
    assert search.suggestion("Bingo", texts) is None
    assert search.suggestion("Steuererklärung", texts) is None
    assert search.suggestion("xy", texts) is None
    assert search.suggestion("   ", texts) is None
