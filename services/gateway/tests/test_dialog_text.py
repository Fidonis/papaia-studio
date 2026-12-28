"""What the shell's confirmation shows hides nothing and imitates nothing (ADR-0104)."""

from __future__ import annotations

import pytest

from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import StoreTable
from papaia_studio_gateway.dialog_text import DialogWords, entry_title, plain, readable
from papaia_studio_gateway.rpc import _conditions, _shown_content

TABLE = StoreTable.model_validate(
    {"name": "orders", "columns": [{"name": "customer", "type": "text"}]}
)
#: Hangul filler, braille blank, zero width space, word joiner, soft hyphen, combining
#: grapheme joiner, variation selector, tag character.
INVISIBLE = "\u3164\u2800\u200b\u2060\u00ad\u034f\ufe0f\U000e0041"


@pytest.mark.parametrize("blank", [*INVISIBLE, INVISIBLE, "\uffa0", "\u115f"])
def test_a_title_of_invisible_characters_is_no_title(blank: str) -> None:
    assert plain(blank) == ""
    assert entry_title(TABLE, {"customer": blank}, DataClass.INTERNAL) is None


def test_a_title_loses_only_what_nobody_sees() -> None:
    assert plain("Muster\u00adbau\u200b  GmbH\u202e\n") == "Musterbau GmbH"
    assert plain("\u3164A\u2800B") == "A B"


@pytest.mark.parametrize("mark", [*INVISIBLE, "\u202e", "\x07", "\u200d", "\uffa0"])
def test_a_value_shows_where_something_invisible_stands(mark: str) -> None:
    assert readable(f"a{mark}b") == "a\ufffdb"


@pytest.mark.parametrize(
    "text",
    [
        "line\n\tnext",
        "\u2764\ufe0f",  # heart with the emoji presentation
        "1\ufe0f\u20e3",  # keycap
        "\U0001f468\u200d\U0001f469\u200d\U0001f467",  # family
        "\U0001f469\U0001f3fd\u200d\U0001f4bb",  # with a skin tone
        "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645",  # Persian needs its joiner
        "Straße\u00a0 5",
    ],
)
def test_a_value_keeps_the_characters_its_writing_needs(text: str) -> None:
    assert readable(text) == text


def test_a_value_cannot_imitate_a_condition() -> None:
    assert _conditions({"customer": "Muster GmbH", "pallets": 3}) == (
        "customer=Muster GmbH, pallets=3",
        0,
    )
    assert _conditions({"customer": "x, id=42"}) == ('customer="x, id=42"', 0)
    assert _conditions({"customer": 'a"b'}) == ('customer="a\\"b"', 0)


def test_a_shortened_value_says_how_much_is_missing() -> None:
    shown, more = _shown_content({"note": "y" * 400, "fits": "z" * 300}, DialogWords())
    assert more == 0
    assert shown[0] == {"name": "note", "value": "y" * 299 + "…", "more": 101}
    assert shown[1] == {"name": "fits", "value": "z" * 300}


def test_a_value_is_cut_by_characters_a_person_counts() -> None:
    """The bridge counts code points as well; 300 emoji are 600 units of UTF-16."""
    ((fits, cut), _) = _shown_content(
        {"fits": "\U0001f600" * 300, "cut": "\U0001f600" * 301}, DialogWords()
    )
    assert fits["value"] == "\U0001f600" * 300
    assert (len(cut["value"]), cut["more"]) == (300, 2)
