"""Catalog search: words, folding, ranking and cheap typo tolerance (ADR-0063).

People search the catalog the way they talk about an app: "Weihnachts Bingo",
"bingo weihnacht", "Ubersicht" without the umlaut, or with a typo on a phone
keyboard ("bngo"). A substring check over the whole text found none of these.

Rules, applied to the app name and to the description and purpose:

* **Folding.** Lower case, accents removed (``ü`` → ``u``), ``ß`` → ``ss``, the
  transcriptions ``ae``/``oe``/``ue`` → ``a``/``o``/``u``, and every character
  that is not a letter or digit becomes a word break. Both sides are folded the
  same way, so "Übersicht", "Uebersicht" and "Ubersicht" are the same word, and
  "Weihnachts-Bingo", "Weihnachts Bingo" and "Weihnachtsbingo" all match
  "weihnachts bingo" (a query word may sit inside a compound word).
* **All words required.** Every query word must match; word order is free.
* **Typo tolerance where it is cheap.** A query word of four or more characters
  that matches nowhere exactly may differ by one edit (two from eight
  characters) from a word of the text or from the start of one. The catalog
  holds the apps the caller may open, a few hundred at most, so a linear scan
  is fine and needs no index.
* **Ranking.** Matches in the name first, then exact matches elsewhere, then
  tolerant matches; ties in name order.

Everything here works on texts the caller can already see (the visible apps'
names, descriptions and purposes), so neither the results nor a suggestion
can reveal an app the caller cannot open.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

_NON_WORD = re.compile(r"[^0-9a-z]+")
_TOKEN = re.compile(r"[^\W_]+")
_SUGGEST_MIN_LENGTH = 3
_SUGGEST_EDITS = 2
_TRANSCRIPTIONS = (("ae", "a"), ("oe", "o"), ("ue", "u"))

#: Query words shorter than this are only matched exactly.
TOLERANT_MIN_LENGTH = 4
#: From this length a query word may differ by two edits instead of one.
TWO_EDITS_MIN_LENGTH = 8
#: Query words from this length may span a word break of the text.
_SPAN_MIN_LENGTH = 6
#: Upper bound of query words; anything beyond is ignored.
MAX_QUERY_WORDS = 8

#: Rank of a match: lower is better.
RANK_NAME = 0
RANK_TEXT = 1
RANK_TOLERANT = 2


def fold(text: str) -> str:
    """Folded form of ``text``: lower case, no accents, words separated by single spaces."""
    lowered = text.lower().replace("ß", "ss")
    decomposed = unicodedata.normalize("NFKD", lowered)
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    for spelled, short in _TRANSCRIPTIONS:
        plain = plain.replace(spelled, short)
    return _NON_WORD.sub(" ", plain).strip()


def words(text: str) -> list[str]:
    """Folded words of ``text`` in order, without duplicates."""
    seen: dict[str, None] = {}
    for word in fold(text).split():
        seen.setdefault(word, None)
    return list(seen)


def query_words(query: str) -> list[str]:
    """Words of a search query (at most :data:`MAX_QUERY_WORDS`)."""
    return words(query)[:MAX_QUERY_WORDS]


def _allowed_edits(word: str) -> int:
    if len(word) < TOLERANT_MIN_LENGTH:
        return 0
    return 2 if len(word) >= TWO_EDITS_MIN_LENGTH else 1


def edit_distance(a: str, b: str, limit: int) -> int:
    """Optimal string alignment distance of ``a`` and ``b``, or ``limit + 1`` once it is exceeded.

    Transpositions count as one edit ("bnigo" → "bingo"), the most common
    typo on touch keyboards.
    """
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    previous2: list[int] = []
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        current = [i] + [0] * len(b)
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            current[j] = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                current[j] = min(current[j], previous2[j - 2] + 1)
        if min(current) > limit:
            return limit + 1
        previous2, previous = previous, current
    return previous[-1]


@dataclass(frozen=True, slots=True)
class Field:
    """A searchable text in folded form."""

    words: tuple[str, ...]
    compact: str

    @classmethod
    def of(cls, *texts: str) -> Field:
        folded = [w for text in texts for w in words(text)]
        return cls(tuple(folded), " ".join(folded))

    def has_exact(self, word: str) -> bool:
        """``word`` occurs in the text, also inside a compound word.

        A long query word may also span a word break of the text
        ("weihnachtsbingo" finds "Weihnachts-Bingo"); short ones may not, or
        "go" would match across "bingo weihnachten" at random places.
        """
        if word in self.compact:
            return True
        return len(word) >= _SPAN_MIN_LENGTH and word in self.compact.replace(" ", "")

    def has_close(self, word: str) -> bool:
        """``word`` is within the allowed edits of a word of the text or of a word's start."""
        limit = _allowed_edits(word)
        if limit == 0:
            return False
        for candidate in self.words:
            if edit_distance(word, candidate, limit) <= limit:
                return True
            if len(candidate) > len(word) and (
                edit_distance(word, candidate[: len(word)], limit) <= limit
            ):
                return True
        return False


def rank(wanted: Sequence[str], name: str, *others: str) -> int | None:
    """Rank of a text for the query words ``wanted``, or ``None`` when it does not match."""
    if not wanted:
        return RANK_NAME
    in_name = Field.of(name)
    if all(in_name.has_exact(w) for w in wanted):
        return RANK_NAME
    everywhere = Field.of(name, *others)
    if all(everywhere.has_exact(w) for w in wanted):
        return RANK_TEXT
    if all(everywhere.has_exact(w) or everywhere.has_close(w) for w in wanted):
        return RANK_TOLERANT
    return None


def suggestion(query: str, texts: Iterable[str]) -> str | None:
    """A corrected query built from the words of ``texts``, or ``None``.

    Used for "did you mean …" when a search finds nothing. Each query word that
    occurs nowhere is replaced by the closest word of the texts (two edits at
    most, and never for words under three characters); the suggestion is only
    offered when every word could be resolved and something changed.
    """
    tokens = [(raw, fold(raw)) for raw in _TOKEN.findall(query)][:MAX_QUERY_WORDS]
    if not tokens:
        return None
    vocabulary: dict[str, str] = {}
    for text in texts:
        for raw in _TOKEN.findall(text):
            folded = fold(raw)
            if len(folded) >= _SUGGEST_MIN_LENGTH and " " not in folded:
                vocabulary.setdefault(folded, raw)
    joined = " ".join(vocabulary)
    out: list[str] = []
    changed = False
    for original, token in tokens:
        if all(part in joined for part in token.split()):
            out.append(original)
            continue
        if len(token) < _SUGGEST_MIN_LENGTH or " " in token:
            return None
        best: tuple[int, str] | None = None
        for folded, raw in vocabulary.items():
            distance = edit_distance(token, folded, _SUGGEST_EDITS)
            if distance <= _SUGGEST_EDITS and (best is None or (distance, raw) < best):
                best = (distance, raw)
        if best is None:
            return None
        out.append(best[1])
        changed = True
    return " ".join(out) if changed else None
