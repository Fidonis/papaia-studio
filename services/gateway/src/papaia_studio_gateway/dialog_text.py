"""What the shell's confirmation calls things (ADR-0104).

A person who assigns an entry or hands one over reads the labels of the
release's screens instead of technical names, and a title of the stored entry
instead of its id. Labels come from the reviewed release, titles from the row
as the gateway reads it for this person, never from the call. Both are data:
one line of plain text of limited length, without characters that hide or
reorder what follows. The technical names stay in the dialog's request, so the
shell can show them where a label alone could mislead.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final, Literal

from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import ColumnType, StoreTable
from papaia_studio_gateway.controlplane import ScreenLabels

__all__ = [
    "TITLE_LIMIT",
    "DialogWords",
    "Kind",
    "entry_title",
    "plain",
    "readable",
    "title_columns",
]

#: How the shell words a detail that has no label of its own, or shows its value.
Kind = Literal["assignee", "unassigned", "link", "yes", "no", "date", "datetime", "photo"]

TITLE_LIMIT: Final = 120
#: Text columns a title is made of; a second one tells entries of one customer apart.
_TITLE_PARTS: Final = 2
#: What a renderer draws as nothing: ``Default_Ignorable_Code_Point`` of Unicode 16
#: (DerivedCoreProperties.txt), and the braille blank, which only looks like nothing.
_INVISIBLE: Final = re.compile(
    "[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u202a-\u202e"
    "\u2060-\u206f\u2800\u3164\ufe00-\ufe0f\ufeff\uffa0\ufff0-\ufff8"
    "\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0000-\U000e0fff]"
)
_JOINERS: Final = "\u200c\u200d"
_KEYCAP: Final = "\u20e3"
#: Letters from here on may belong to a script that joins them (Arabic, Indic scripts).
_JOINING_SCRIPTS: Final = 0x0600
_TYPES: Final[Mapping[ColumnType, Kind]] = {
    ColumnType.DATE: "date",
    ColumnType.DATETIME: "datetime",
    ColumnType.ATTACHMENT: "photo",
}


def plain(text: str, limit: int = TITLE_LIMIT) -> str:
    """One line without control, invisible or private characters, visibly cut at ``limit``."""
    seen = _INVISIBLE.sub("", text.replace("\u2800", " "))
    kept = "".join(" " if unicodedata.category(c)[0] in "CZ" else c for c in seen)
    line = " ".join(kept.split())
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def _needed(before: str, mark: str, after: str) -> bool:
    """Whether writing needs the invisible ``mark`` here: emoji and joining scripts do."""
    if mark in "\ufe0e\ufe0f":
        return before != "" and (unicodedata.category(before)[0] == "S" or after == _KEYCAP)
    if mark not in _JOINERS or before == "" or after == "":
        return False
    if unicodedata.category(after)[0] == "S":
        return mark == "\u200d" and (unicodedata.category(before)[0] == "S" or before == "\ufe0f")
    return all(
        ord(c) >= _JOINING_SCRIPTS and unicodedata.category(c)[0] in "LM" for c in (before, after)
    )


def readable(text: str) -> str:
    """A value as it is, but with a mark where a character would reorder or hide something."""

    def shown(index: int, char: str) -> str:
        if _INVISIBLE.match(char):
            return (
                char if _needed(text[index - 1 : index], char, text[index + 1 : index + 2]) else "�"
            )
        return "�" if unicodedata.category(char) in {"Cc", "Cs"} and char not in "\n\t" else char

    return "".join(shown(index, char) for index, char in enumerate(text))


def title_columns(table: StoreTable, clearance: DataClass) -> tuple[str, ...]:
    """The text columns this person may read, in the order of the table."""
    return tuple(
        c.name
        for c in table.columns
        if c.type is ColumnType.TEXT and max(c.effective_class, table.class_) <= clearance
    )


def entry_title(table: StoreTable, row: Mapping[str, Any], clearance: DataClass) -> str | None:
    """What the stored ``row`` calls itself: its first filled text columns."""
    parts = [
        text
        for name in title_columns(table, clearance)
        if isinstance(value := row.get(name), str) and (text := plain(value))
    ]
    return plain(" · ".join(parts[:_TITLE_PARTS])) or None


@dataclass(frozen=True, slots=True)
class DialogWords:
    """Labels of the details of one effect, by the name each has in the dialog."""

    #: Name in the dialog -> column of ``table``.
    columns: Mapping[str, str] = field(default_factory=dict)
    #: Details that are no column: whom an entry goes to, the link to it.
    kinds: Mapping[str, Kind] = field(default_factory=dict)
    table: StoreTable | None = None
    labels: ScreenLabels = field(default_factory=ScreenLabels)

    def label(self, name: str) -> str | None:
        """The label of the column behind ``name``."""
        if self.table is None or name not in self.columns:
            return None
        return plain(self.labels.column(self.table.name, self.columns[name])) or None

    def describe(self, name: str, value: Any) -> dict[str, str]:
        """What the shell needs beside name and value: label, kind, text of the value."""
        found: dict[str, str] = {}
        if (label := self.label(name)) is not None:
            found["label"] = label
        kind = self.kinds.get(name)
        if kind is None and self.table is not None and name in self.columns:
            types = {c.name: c.type for c in self.table.columns}
            kind = _TYPES.get(types.get(self.columns[name], ColumnType.TEXT))
        if value is None and kind != "unassigned":
            kind = None
        if isinstance(value, bool):
            kind = "yes" if value else "no"
        if kind is not None:
            found["kind"] = kind
        if isinstance(value, str) and name in self.columns:
            text = plain(self.labels.values.get(self.columns[name], {}).get(value, ""))
            if text and text != value:
                found["text"] = text
        return found
