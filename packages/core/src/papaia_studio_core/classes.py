"""Data classes (spec section 5.1).

Data classes form a fixed, totally ordered scale. Every governance rule that
compares sensitivity (risk tiers, LLM routing, export rules, qualification
ceilings) goes through this module, so the ordering is defined exactly once.

The enum values are the lowercase wire names used in manifests, catalogs and
presets. Ordering is by sensitivity, *not* alphabetical: the comparison
operators of :class:`str` are overridden accordingly.
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum
from typing import Any

__all__ = [
    "DataClass",
    "max_class",
    "parse_data_class",
    "strict_data_class",
]


class DataClass(StrEnum):
    """Ordered data classification.

    ``public < internal < partner_contact < personal < employee < confidential
    < special < professional_secret``.

    ``employee`` covers personal data of employees (works council relevant),
    ``special`` is GDPR Art. 9 data and ``professional_secret`` data protected
    by section 203 of the German Criminal Code.
    """

    PUBLIC = "public"
    INTERNAL = "internal"
    PARTNER_CONTACT = "partner_contact"
    PERSONAL = "personal"
    EMPLOYEE = "employee"
    CONFIDENTIAL = "confidential"
    SPECIAL = "special"
    PROFESSIONAL_SECRET = "professional_secret"  # noqa: S105 - identifier, not a credential

    @property
    def rank(self) -> int:
        """Position on the sensitivity scale (0 = least sensitive)."""
        return _RANK[self]

    @classmethod
    def highest(cls) -> DataClass:
        """The most sensitive class; used whenever a class is unknown."""
        return cls.PROFESSIONAL_SECRET

    @classmethod
    def ordered(cls) -> tuple[DataClass, ...]:
        """All classes from least to most sensitive."""
        return _ORDERED

    # StrEnum inherits lexicographic comparison from str, which would order
    # "employee" before "internal". Sensitivity ordering is what every caller
    # means, so the rich comparisons are redefined. Equality and hashing stay
    # string based, which keeps ``DataClass.PUBLIC == "public"`` true.
    def __lt__(self, other: object) -> bool:
        return self.rank < _require_same(other).rank

    def __le__(self, other: object) -> bool:
        return self.rank <= _require_same(other).rank

    def __gt__(self, other: object) -> bool:
        return self.rank > _require_same(other).rank

    def __ge__(self, other: object) -> bool:
        return self.rank >= _require_same(other).rank

    __hash__ = StrEnum.__hash__


def _require_same(other: object) -> DataClass:
    """Reject ordering against other types.

    Returning ``NotImplemented`` would make Python fall back to the reflected
    ``str`` comparison, silently ordering alphabetically.
    """
    if not isinstance(other, DataClass):
        raise TypeError(f"cannot order DataClass against {type(other).__name__}")
    return other


_ORDERED: tuple[DataClass, ...] = tuple(DataClass)
_RANK: dict[DataClass, int] = {member: index for index, member in enumerate(_ORDERED)}


def parse_data_class(value: Any) -> DataClass:
    """Parse a data class name leniently but safely.

    Catalog entries and claims come from external systems. Rather than failing
    open, anything that is not a known class name (wrong type, typo, a class
    from a newer spec version) is treated as the highest class, as required by
    spec section 5.1. Matching ignores surrounding whitespace and case.
    """
    if isinstance(value, DataClass):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        for member in _ORDERED:
            if member.value == normalized:
                return member
    return DataClass.highest()


def strict_data_class(value: Any) -> DataClass | None:
    """Parse a class name exactly; ``None`` for anything else.

    For the class a *route* is cleared for, the lenient reading of
    :func:`parse_data_class` fails open: the highest class is the widest
    ceiling. A route ceiling is therefore read with this function, and ``None``
    closes the route. Only the exact lower-case wire names count; ``bogus``,
    ``""``, ``Confidential`` and surrounding whitespace do not.
    """
    if isinstance(value, DataClass):
        return value
    if not isinstance(value, str):
        return None
    for member in _ORDERED:
        if member.value == value:
            return member
    return None


def max_class(classes: Iterable[DataClass], default: DataClass = DataClass.PUBLIC) -> DataClass:
    """Return the most sensitive class in ``classes`` (``default`` if empty)."""
    result = default
    for item in classes:
        result = max(result, item)
    return result
