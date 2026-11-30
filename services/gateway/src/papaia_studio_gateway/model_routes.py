"""The class of each model route, read from the platform catalog (STU-04-A3).

In the papaia stack the core publishes the class of every alias of its model
gateway in ``platform/services.json`` (block ``models``); the gateway reads the
file with the kit's reader, which looks at it at most every 30 seconds, so a
lowered class applies within one read interval and without a restart. The
reader keeps the last valid version when the file turns invalid or vanishes;
for a route class that is not good enough, so here any reader error closes
every route until the file is valid again.

Stand-alone (no catalog configured) there is no platform to bound the routes:
Studio's own LLM catalog decides alone, as before.
"""

from __future__ import annotations

from papaia_kit.catalog import ServicesReader

from papaia_studio_core.model_routes import PlatformRoutes, RouteProblem

__all__ = ["ModelRoutes"]


class ModelRoutes:
    """Current route classes of the platform catalog; ``None`` stand-alone."""

    def __init__(self, reader: ServicesReader | None) -> None:
        self._reader = reader

    @property
    def bounded(self) -> bool:
        """Whether a platform catalog bounds the routes."""
        return self._reader is not None

    def current(self) -> PlatformRoutes | None:
        """The routes in force now; closed when the catalog cannot be trusted."""
        reader = self._reader
        if reader is None:
            return None
        catalog = reader.get()
        status = reader.status
        if status.error is not None:
            return PlatformRoutes.closed(RouteProblem.CATALOG_INVALID)
        if catalog is None:
            return PlatformRoutes.closed(RouteProblem.CATALOG_ABSENT)
        return PlatformRoutes.from_catalog(catalog.data)
