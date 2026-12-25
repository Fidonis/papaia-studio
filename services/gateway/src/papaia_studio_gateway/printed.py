"""What a copied text confirms: numbers, dates, times and words as they are printed (ADR-0103).

The text comes from a model or a person and may be up to 96,000 characters long,
so it is taken apart once, in time linear to its length: no pattern here has two
unbounded parts next to each other. Afterwards every field is a lookup.

A value is confirmed only when the text shows it in one way. What can be read
in two ways (``2.350``, ``02/12/2026``, ``1 250``) confirms neither: the person
gets a note and compares, which costs a glance. A wrong confirmation costs more.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Final, Literal

__all__ = ["PrintedText"]

Mark = Literal[",", "."]

_WIDE_GAP: Final = re.compile(r"\t\s*|\s{2,}")
#: A number, or numbers in groups with one space between them.
_NUMBER: Final = re.compile(r"(?<![\d.,'’])\d+(?:[.,'’]\d+)*")
_SPACED: Final = re.compile(r"[1-9]\d{0,2}(?: \d{3})+(?:[.,]\d+)?")
_MINUS: Final = "-−–"

_ISO_DATE: Final = re.compile(r"(?<!\d)(\d{4}) ?([./-]) ?(\d{1,2}) ?\2 ?(\d{1,2})(?!\d)")
_DOTTED_DATE: Final = re.compile(r"(?<![\d.])(\d{1,2}) ?\. ?(\d{1,2}) ?\. ?(\d{4}|\d{2})(?!\.?\d)")
_SLASHED_DATE: Final = re.compile(
    r"(?<![\d/-])(\d{1,2}) ?([/-]) ?(\d{1,2}) ?\2 ?(\d{4}|\d{2})(?![/-]?\d)"
)
_DAY_MONTH: Final = re.compile(
    r"(?<!\d)(\d{1,2})(?:\.|st|nd|rd|th)? ?([a-zäé]{3,9})\.?,? ?(\d{4}|\d{2})(?!\d)", re.IGNORECASE
)
_MONTH_DAY: Final = re.compile(
    r"(?<![a-zäé])([a-zäé]{3,9})\.? ?(\d{1,2})(?:\.|st|nd|rd|th)?,? ?(\d{4}|\d{2})(?!\d)",
    re.IGNORECASE,
)
_TIME: Final = re.compile(
    r"(?<![\d:.,])(\d{1,2})"
    r"(?::(\d{2})(?::\d{2})?(?: ?([ap])\.?m\b)?|(?:\.(\d{2}))? ?uhr\b)(?![\d:])",
    re.IGNORECASE,
)
_MONTHS: Final[dict[str, int]] = {
    name: number
    for number, names in enumerate(
        (
            "jan januar jän jänner january",
            "feb februar feber february",
            "mar mär mrz märz march",
            "apr april",
            "may mai",
            "jun juni june",
            "jul juli july",
            "aug august",
            "sep sept september",
            "oct okt oktober october",
            "nov november",
            "dec dez dezember december",
        ),
        start=1,
    )
    for name in names.split()
}

#: Words, numbers with their separators, and the marks that change what they mean.
_WORD: Final = re.compile(r"\d+(?:[.,]\d+)*|[^\W\d_]+|[*%‰<>≤≥/]")
_SHORT_VALUE: Final = 5
_SHORT_WORD: Final = 2
_CENTURY: Final = 100
_NOON: Final = 12


class PrintedText:
    """A copied text, taken apart once."""

    def __init__(self, text: str) -> None:
        # A wide gap is a column of a table: numbers on its sides do not belong together.
        self._lines = [_WIDE_GAP.sub(" | ", line.strip()) for line in text.splitlines()]
        self._numbers = self._read_numbers()
        self._dates = self._read_dates()
        self._times = self._read_times()
        words = _words(text)
        self._exact, self._folded = _joined(words, fold=False), _joined(words, fold=True)

    def has_number(self, value: float) -> bool:
        """``value`` is printed, with its sign, and cannot mean another number."""
        return float(value) in self._numbers

    def has_date(self, day: date) -> bool:
        """``day`` is printed, and day and month cannot be swapped."""
        return day in self._dates

    def has_moment(self, moment: datetime) -> bool:
        """The day is printed and so is the time."""
        return moment.date() in self._dates and (moment.hour, moment.minute) in self._times

    def has_words(self, value: str) -> bool:
        """The words of ``value`` stand together; upper and lower case count in units."""
        words = _words(value)
        if not any(w[0].isalnum() for w in words):
            return False
        short = sum(len(w) for w in words) <= _SHORT_VALUE
        text = self._exact if short else self._folded
        wanted = _joined(words, fold=not short)
        at = text.find(wanted)
        while at >= 0:
            if _stands_alone(words, text, at, at + len(wanted)):
                return True
            at = text.find(wanted, at + 1)
        return False

    # ---------------------------------------------------------------- numbers
    def _read_numbers(self) -> set[float]:
        printed: list[str] = []
        for line in self._lines:
            grouped = [m.span() for m in _SPACED.finditer(line) if _own_group(line, m)]
            g = 0
            for match in _NUMBER.finditer(line):
                while g < len(grouped) and grouped[g][1] <= match.start():
                    g += 1
                if g < len(grouped) and grouped[g][0] <= match.start():
                    continue  # "1 250": one number or two
                sign = _sign(line, match.start(), match.end())
                if sign is not None:
                    printed.append(sign + re.sub("['’]", "", match[0]))
        mark = _decimal_mark([p.lstrip("-") for p in printed])
        found = {_number(p, mark) for p in set(printed)}
        return {n for n in found if n is not None}

    # ------------------------------------------------------------------ dates
    def _read_dates(self) -> set[date]:
        found: set[date] = set()
        swappable: list[tuple[int, int, str]] = []
        british = american = False
        for line in self._lines:
            for m in _ISO_DATE.finditer(line):
                found |= _days(m[1], int(m[3]), int(m[4]))
            for m in _DOTTED_DATE.finditer(line):
                days = _days(m[3], int(m[2]), int(m[1]))
                found |= days
                british = british or bool(days)
            for m in _DAY_MONTH.finditer(line):
                found |= _days(m[3], _MONTHS.get(m[2].lower(), 0), int(m[1]))
            for m in _MONTH_DAY.finditer(line):
                found |= _days(m[3], _MONTHS.get(m[1].lower(), 0), int(m[2]))
            for m in _SLASHED_DATE.finditer(line):
                a, b, year = int(m[1]), int(m[3]), m[4]
                day_first, month_first = _days(year, b, a), _days(year, a, b)
                if day_first and month_first and a != b:
                    swappable.append((a, b, year))
                    continue
                found |= day_first | month_first
                if len(year) == 4 and a != b:  # noqa: PLR2004 - 10-20-30 may be a telephone number
                    british, american = british or bool(day_first), american or bool(month_first)
        if british != american:
            for a, b, year in swappable:
                found |= _days(year, b, a) if british else _days(year, a, b)
        return found

    def _read_times(self) -> set[tuple[int, int]]:
        found: set[tuple[int, int]] = set()
        for line in self._lines:
            for m in _TIME.finditer(line):
                hour, minute = int(m[1]), int(m[2] or m[4] or 0)
                if m[3] is not None and hour <= _NOON:
                    hour = hour % _NOON + (_NOON if m[3].lower() == "p" else 0)
                found.add((hour, minute))
        return found


# -------------------------------------------------------------------- numbers
def _own_group(line: str, match: re.Match[str]) -> bool:
    """Whether the spaced group is no part of a longer row of digits (``17 05 040 12``)."""
    before, after = line[: match.start()][-1:], line[match.end() : match.end() + 1]
    return not (before.isalnum() or before in tuple(".,") or after.isdigit())


def _sign(line: str, start: int, end: int) -> str | None:
    """``""`` or ``"-"``; ``None`` when the sign is unclear or the number is only a bound."""
    before = line[max(0, start - 3) : start]
    if before.rstrip()[-1:] in tuple("<>≤≥"):
        return None  # below a limit of detection: no value
    if line[end : end + 1] in tuple(_MINUS) and not line[end + 1 : end + 2].isalnum():
        return None  # "5-" may be a negative amount
    if before[-1:] in tuple(_MINUS):
        lead = before[:-1][-1:]
        if lead == "" or lead in tuple(" (|:="):
            return "-"
        return ""  # "10-20", "PB-1001"
    if before[-1:] == " " and before.rstrip()[-1:] in tuple(_MINUS):
        # A dash in front of a line is a bullet; anywhere else it may be a sign.
        return "" if line[: start - 1].strip() in tuple(_MINUS) else None
    return ""


def _decimal_mark(printed: list[str]) -> Mark | None:
    """How this document writes decimals; ``None`` when it does not show it or shows both.

    ``2.350`` is 2350 in one document and 2.35 in another; only the other numbers tell.
    """

    def some(mark: str, group: str) -> bool:
        m, g = re.escape(mark), re.escape(group)
        pattern = re.compile(
            rf"0{m}\d+|\d+{m}(?:\d{{1,2}}|\d{{4,}})|\d{{1,3}}(?:{g}\d{{3}})+{m}\d+"
        )
        return any(pattern.fullmatch(p) for p in printed)

    comma, point = some(",", "."), some(".", ",")
    return None if comma == point else "," if comma else "."


def _number(printed: str, mark: Mark | None) -> float | None:
    digits = printed.lstrip("-")
    read: dict[str, float] = {}
    for thousands, decimal in ((".", ","), (",", ".")):
        t, d = re.escape(thousands), re.escape(decimal)
        if re.fullmatch(rf"(?:\d+|[1-9]\d{{0,2}}(?:{t}\d{{3}})+)(?:{d}\d+)?", digits):
            read[decimal] = float(digits.replace(thousands, "").replace(decimal, "."))
    if len(set(read.values())) > 1:
        value = None if mark is None else read[mark]
    else:
        value = next(iter(read.values()), None)
    return None if value is None else -value if printed.startswith("-") else value


# ---------------------------------------------------------------------- dates
def _days(year: str, month: int, day: int) -> set[date]:
    """The day, or nothing when there is none; two digits may mean two centuries."""
    years = [int(year)] if len(year) == 4 else [1900 + int(year), 2000 + int(year)]  # noqa: PLR2004
    found: set[date] = set()
    for y in years:
        try:
            found.add(date(y, month, day))
        except ValueError:
            continue
    return found


# ---------------------------------------------------------------------- words
def _words(text: str) -> list[str]:
    # Two characters for micro look the same.
    return _WORD.findall(text.replace("μ", "µ"))


def _joined(words: list[str], *, fold: bool) -> str:
    """The words with a line break around each. A short word after a number is a unit: ``Mg``
    is a million grams and ``mg`` a thousandth of one, so its case always counts."""
    kept: list[str] = []
    number = False
    for word in words:
        unit = number and len(word) <= _SHORT_WORD
        kept.append(word if unit or not fold else word.casefold())
        number = word[0].isdigit()
    return "\n" + "\n".join(kept) + "\n"


def _stands_alone(words: list[str], text: str, start: int, end: int) -> bool:
    """Whether nothing next to the words changes what they mean: ``<``, ``*`` or half a unit."""
    before, after = text[max(0, start - 1) : start], text[end : end + 1]
    if before in tuple("<>≤≥") or after in tuple("*%‰"):
        return False
    if len(words) > 2:  # noqa: PLR2004 - "5 mg" and "mg", not a name that ends in "AG"
        return True
    first, last = words[0], words[-1]
    return not (
        (before == "/" and first.isalpha() and len(first) <= _SHORT_WORD)
        or (after == "/" and last.isalpha() and len(last) <= _SHORT_WORD)
    )
