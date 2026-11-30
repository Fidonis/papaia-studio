"""Vocabulary shared with the papaia knowledge map (KM-6, ADR-0044).

The platform and the knowledge map classify data on different scales: the
platform enforces eight data classes per tool, view and table; the map reports
a coarse classification and a personal-data flag per source. Each fact has one
leading place (docs/governance/knowledge-map.md): the map leads for model
locations and the coarse classification of a source, the platform for tool,
view and collection classes and for per-app enforcement.

When the platform describes itself to the map (the add-on declaration, KM-1) or
compares a connector with a map entry, it translates through this module. The
mapping is deliberately conservative: a class whose personal-data content is
not known from the class alone (``confidential``, ``professional_secret``)
maps to ``unknown`` rather than ``none``, so the map never shows a source as
free of personal data on the platform's word alone.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final, Literal

from papaia_studio_core.catalog import LlmLocation
from papaia_studio_core.classes import DataClass

__all__ = [
    "CLASS_MAPPING",
    "MapClassification",
    "MapModelLocation",
    "MapPersonalData",
    "map_model_location",
]

#: Coarse classification of the knowledge map.
MapClassification = Literal["public", "internal", "confidential", "strictly_confidential"]
#: Personal-data flag of the knowledge map.
MapPersonalData = Literal["none", "ordinary", "special", "unknown"]
#: Model location vocabulary of the knowledge map.
MapModelLocation = Literal["local", "eu_hosted", "third_country_contracted", "third_country"]

#: ``DataClass -> (classification, personal_data)`` exactly as the table in
#: docs/governance/knowledge-map.md (a test keeps the two equal).
CLASS_MAPPING: Final[Mapping[DataClass, tuple[MapClassification, MapPersonalData]]] = (
    MappingProxyType(
        {
            DataClass.PUBLIC: ("public", "none"),
            DataClass.INTERNAL: ("internal", "none"),
            DataClass.PARTNER_CONTACT: ("internal", "ordinary"),
            DataClass.PERSONAL: ("confidential", "ordinary"),
            DataClass.EMPLOYEE: ("confidential", "ordinary"),
            DataClass.CONFIDENTIAL: ("confidential", "unknown"),
            DataClass.SPECIAL: ("strictly_confidential", "special"),
            DataClass.PROFESSIONAL_SECRET: ("strictly_confidential", "unknown"),
        }
    )
)


def map_model_location(location: LlmLocation, *, processor_agreement: bool) -> MapModelLocation:
    """Knowledge-map location of an LLM backend.

    A third-country backend counts as "contracted" only with a processor
    agreement in place; without one the map must show the plain third-country
    location, because that is what a data protection officer has to assess.
    """
    if location is LlmLocation.LOCAL:
        return "local"
    if location is LlmLocation.EU:
        return "eu_hosted"
    return "third_country_contracted" if processor_agreement else "third_country"
