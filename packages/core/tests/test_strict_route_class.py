"""A route ceiling is read strictly: an unknown class is no class, never the highest.

``parse_data_class`` turns anything unknown into the highest class. That is
right for the class of *data* (unknown data counts as the most sensitive) and
wrong for the class a *route* is cleared for: there the highest class is the
widest ceiling. :func:`strict_data_class` gives ``None`` instead, and every
reader of a route ceiling (platform catalog, Studio backends from seed,
config-as-code and the stored catalog) closes the route on ``None``.
"""

from __future__ import annotations

from typing import Any

import pytest

from papaia_studio_core.catalog import LlmLocation, LlmModelEntry
from papaia_studio_core.classes import DataClass, parse_data_class, strict_data_class
from papaia_studio_core.model_routes import PlatformRoutes, RouteProblem
from papaia_studio_core.policy import route_llm
from papaia_studio_core.presets import load_preset

UNKNOWN: tuple[Any, ...] = ("bogus", "", "Confidential", " internal", "INTERNAL", None, 3, [])


@pytest.mark.parametrize("member", list(DataClass))
def test_every_name_of_the_scale_is_read(member: DataClass) -> None:
    assert strict_data_class(member.value) is member
    assert strict_data_class(member) is member


@pytest.mark.parametrize("value", UNKNOWN)
def test_an_unknown_value_is_no_class(value: Any) -> None:
    assert strict_data_class(value) is None


@pytest.mark.parametrize("value", ["bogus", ""])
def test_the_lenient_parser_still_rates_unknown_data_highest(value: str) -> None:
    """Data of an unknown class stays the most sensitive (and ``Confidential`` is read
    as ``confidential``), so the lenient parser is unchanged for data classes."""
    assert parse_data_class(value) is DataClass.PROFESSIONAL_SECRET
    assert parse_data_class("Confidential") is DataClass.CONFIDENTIAL


@pytest.mark.parametrize("value", ["bogus", "", "Confidential"])
def test_the_platform_catalog_uses_the_same_strict_reading(value: str) -> None:
    routes = PlatformRoutes.from_catalog({"models": [{"alias": "papaia-chat", "max_class": value}]})
    ceiling = routes.ceiling("papaia-chat")
    assert ceiling.closed
    assert ceiling.problem is RouteProblem.CLASS_UNKNOWN


def test_a_closed_entry_takes_no_request() -> None:
    preset = load_preset()
    closed = LlmModelEntry("default", LlmLocation.LOCAL, DataClass.PUBLIC, closed=True)
    assert route_llm([closed], DataClass.PUBLIC, preset).model is None
