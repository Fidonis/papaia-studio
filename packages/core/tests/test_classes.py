"""Data class ordering and lenient parsing."""

from __future__ import annotations

import pytest

from papaia_studio_core.classes import DataClass, max_class, parse_data_class


def test_order_is_by_sensitivity_not_alphabet() -> None:
    assert DataClass.ordered() == (
        DataClass.PUBLIC,
        DataClass.INTERNAL,
        DataClass.PARTNER_CONTACT,
        DataClass.PERSONAL,
        DataClass.EMPLOYEE,
        DataClass.CONFIDENTIAL,
        DataClass.SPECIAL,
        DataClass.PROFESSIONAL_SECRET,
    )
    assert DataClass.EMPLOYEE > DataClass.INTERNAL  # alphabetically it would be smaller
    assert DataClass.PUBLIC <= DataClass.PUBLIC
    assert DataClass.SPECIAL >= DataClass.CONFIDENTIAL
    assert sorted([DataClass.SPECIAL, DataClass.PUBLIC]) == [DataClass.PUBLIC, DataClass.SPECIAL]


def test_string_compatibility_and_hashing() -> None:
    assert DataClass.PUBLIC.value == "public"
    assert str(DataClass.PUBLIC) == "public"
    mapping: dict[str, int] = {DataClass.PUBLIC: 1}
    assert mapping["public"] == 1


def test_comparison_with_other_types_is_not_supported() -> None:
    with pytest.raises(TypeError):
        _ = DataClass.PUBLIC < "zzz"
    with pytest.raises(TypeError):
        _ = DataClass.PUBLIC > 1
    with pytest.raises(TypeError):
        _ = DataClass.PUBLIC <= 1
    with pytest.raises(TypeError):
        _ = DataClass.PUBLIC >= 1


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("public", DataClass.PUBLIC),
        (" Personal ", DataClass.PERSONAL),
        (DataClass.SPECIAL, DataClass.SPECIAL),
        ("secret", DataClass.PROFESSIONAL_SECRET),
        ("", DataClass.PROFESSIONAL_SECRET),
        (None, DataClass.PROFESSIONAL_SECRET),
        (3, DataClass.PROFESSIONAL_SECRET),
    ],
)
def test_unknown_classes_are_treated_as_highest(raw: object, expected: DataClass) -> None:
    assert parse_data_class(raw) is expected


def test_max_class() -> None:
    assert max_class([]) is DataClass.PUBLIC
    assert (
        max_class([DataClass.INTERNAL, DataClass.EMPLOYEE, DataClass.PERSONAL])
        is DataClass.EMPLOYEE
    )
    assert max_class([DataClass.PUBLIC], default=DataClass.INTERNAL) is DataClass.INTERNAL
    assert DataClass.highest() is DataClass.PROFESSIONAL_SECRET
    assert DataClass.CONFIDENTIAL.rank == 5
