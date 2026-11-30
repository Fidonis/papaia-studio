"""Class of each model route, taken from the platform catalog (STU-04, PLT-06).

The core publishes every alias of its model gateway in the block ``models`` of
``platform/services.json`` (``papaia.platform-services/1``) with the highest
data class the route is cleared for (``max_class``). Modules take the class of
a route only from there; Studio's own LLM catalog can lower it, never raise it:

    effective class = min(class of the Studio backend, catalog class of its route)

Everything this module cannot read with certainty closes the route instead of
falling back to the backend's own class: a missing or invalid catalog, a
missing or empty ``models`` block, a route the block does not list, an entry
without ``max_class`` and a class that is not exactly a name of the scale
(``Confidential``, ``""`` and ``bogus`` are not). A closed route takes no
request at all, not even public data. When the block lists an alias twice, the
lower class counts.

The module is pure: the gateway feeds it the checked catalog of the kit's
reader, the control plane the catalog it mirrors every 30 seconds.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from papaia_studio_core.classes import DataClass, strict_data_class

__all__ = [
    "PlatformRoutes",
    "RouteCeiling",
    "RouteProblem",
]


class RouteProblem(StrEnum):
    """Why a route is closed. Written to logs and shown to administrators."""

    #: The catalog file is configured but not there.
    CATALOG_ABSENT = "catalog_absent"
    #: The catalog file failed the kit's checks (schema, size, JSON).
    CATALOG_INVALID = "catalog_invalid"
    #: The catalog has no ``models`` block.
    MODELS_MISSING = "models_missing"
    #: The ``models`` block is empty (no gateway profile, or not rendered yet).
    MODELS_EMPTY = "models_empty"
    #: The block does not list the route.
    ROUTE_MISSING = "route_missing"
    #: The route's entry has no ``max_class``.
    CLASS_MISSING = "class_missing"
    #: The route's ``max_class`` is not exactly a name of the scale.
    CLASS_UNKNOWN = "class_unknown"


@dataclass(frozen=True, slots=True)
class RouteCeiling:
    """The catalog class of one route, or why the route is closed."""

    route: str
    catalog_class: DataClass | None
    problem: RouteProblem | None = None

    @property
    def closed(self) -> bool:
        """Whether the route takes no request at all."""
        return self.catalog_class is None

    def bound(self, backend_class: DataClass) -> DataClass | None:
        """The effective class of a backend on this route; ``None``: closed."""
        if self.catalog_class is None:
            return None
        return min(backend_class, self.catalog_class)


@dataclass(frozen=True, slots=True)
class PlatformRoutes:
    """The routes of one catalog version (or the reason none can be used)."""

    classes: Mapping[str, DataClass] = field(default_factory=lambda: MappingProxyType({}))
    #: Routes listed with an unusable entry.
    broken: Mapping[str, RouteProblem] = field(default_factory=lambda: MappingProxyType({}))
    #: Set when the whole catalog is unusable: every route is closed.
    problem: RouteProblem | None = None

    @classmethod
    def closed(cls, problem: RouteProblem) -> PlatformRoutes:
        """No route can be used."""
        return cls(problem=problem)

    @classmethod
    def from_catalog(cls, document: Mapping[str, Any] | None) -> PlatformRoutes:
        """The routes of a catalog document already checked by the kit."""
        if document is None:
            return cls.closed(RouteProblem.CATALOG_ABSENT)
        if "models" not in document:
            return cls.closed(RouteProblem.MODELS_MISSING)
        models = document["models"]
        if isinstance(models, str | bytes) or not isinstance(models, list | tuple):
            return cls.closed(RouteProblem.CATALOG_INVALID)
        if not models:
            return cls.closed(RouteProblem.MODELS_EMPTY)
        classes: dict[str, DataClass] = {}
        broken: dict[str, RouteProblem] = {}
        for item in models:
            if not isinstance(item, Mapping) or not isinstance(item.get("alias"), str):
                return cls.closed(RouteProblem.CATALOG_INVALID)
            alias: str = item["alias"]
            parsed = _strict_class(item)
            if isinstance(parsed, RouteProblem):
                broken[alias] = parsed
                continue
            known = classes.get(alias)
            classes[alias] = parsed if known is None else min(known, parsed)
        for alias in broken:
            classes.pop(alias, None)
        return cls(MappingProxyType(classes), MappingProxyType(broken))

    def ceiling(self, route: str) -> RouteCeiling:
        """The catalog class of ``route``; closed for anything not certain."""
        if self.problem is not None:
            return RouteCeiling(route, None, self.problem)
        if route in self.broken:
            return RouteCeiling(route, None, self.broken[route])
        catalog_class = self.classes.get(route)
        if catalog_class is None:
            return RouteCeiling(route, None, RouteProblem.ROUTE_MISSING)
        return RouteCeiling(route, catalog_class)


def _strict_class(item: Mapping[str, Any]) -> DataClass | RouteProblem:
    """``max_class`` of one entry: exactly a name of the scale, nothing else."""
    if "max_class" not in item or item["max_class"] is None:
        return RouteProblem.CLASS_MISSING
    parsed = strict_data_class(item["max_class"])
    return RouteProblem.CLASS_UNKNOWN if parsed is None else parsed
