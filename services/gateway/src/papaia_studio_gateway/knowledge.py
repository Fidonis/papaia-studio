"""Builder hint "where is data for your purpose" from the knowledge map (KM-5, ADR-0044).

When ``PAPAIA_STUDIO_KNOWLEDGE_MAP_URL`` names the REST base of a papaia
knowledge-map server and the catalog has a connector whose audience is
``mcp-knowledge-map``, the new-app page can ask where data for a stated
purpose lives:

1. the person's token is exchanged for the map's audience (the connector's
   ``token_exchange`` block and the token-endpoint allowlist are reused), so
   the map filters by the person's own roles;
2. the gateway posts ``{"purpose": ...}`` to ``<map>/api/v1/route`` (3 s);
3. each route the map returns is matched to studio connectors by
   ``knowledge_source``: usable by this person -> ``studio_connector`` with
   the tool scopes they may use; present but not usable -> ``not_connected``
   (no more detail than "ask the administrators"); no connector ->
   ``reference``.

Any failure answers ``{"available": false, "hints": []}``. Neither the purpose
nor the answer is logged; only counts are.

The map's answer is read tolerantly: a list under ``routes``, ``results`` or
``sources`` whose items carry ``source_id`` (or ``id``) and ``system`` (or
``name``). The exact shape belongs to the map server; this reader is the one
place to adapt when it changes.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal

import httpx

from papaia_studio_gateway.controlplane import ConnectorConfig, PolicyBundle

__all__ = ["KNOWLEDGE_MAP_AUDIENCE", "Hint", "KnowledgeHints", "map_routes"]

_LOG = logging.getLogger("papaia_studio.gateway.knowledge")
KNOWLEDGE_MAP_AUDIENCE = "mcp-knowledge-map"
_TIMEOUT = 3.0
_MAX_HINTS = 20


@dataclass(frozen=True, slots=True)
class Hint:
    """One place where data for the purpose lives."""

    source_id: str
    system: str
    kind: Literal["studio_connector", "not_connected", "reference"]
    connector: str | None
    suggested_scopes: tuple[str, ...]

    def to_json(self) -> dict[str, Any]:
        """Wire form (contract section 7, KM-5)."""
        return {
            "source_id": self.source_id,
            "system": self.system,
            "kind": self.kind,
            "connector": self.connector,
            "suggested_scopes": list(self.suggested_scopes),
        }


def _routes(document: Any) -> list[tuple[str, str]]:
    items: Any = None
    if isinstance(document, dict):
        for key in ("routes", "results", "sources"):
            if isinstance(document.get(key), list):
                items = document[key]
                break
    elif isinstance(document, list):
        items = document
    result: list[tuple[str, str]] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        source = item.get("source_id", item.get("id"))
        system = item.get("system", item.get("name", source))
        if isinstance(source, str) and source and isinstance(system, str):
            result.append((source[:128], system[:200]))
    return result[:_MAX_HINTS]


def _usable_scopes(connector: ConnectorConfig, groups: frozenset[str]) -> tuple[str, ...]:
    scopes = []
    for tool in connector.tools:
        if not tool.required_groups or groups & set(tool.required_groups):
            scopes.append(f"tool:{connector.id}/{tool.name}:{tool.max_access.value}")
    return tuple(sorted(scopes))


def map_routes(document: Any, bundle: PolicyBundle, groups: frozenset[str]) -> list[Hint]:
    """Match the map's routes to the tenant's connectors for one person."""
    hints: list[Hint] = []
    for source_id, system in _routes(document):
        matching = [c for c in bundle.connectors if c.knowledge_source == source_id]
        active = [c for c in matching if c.state == "active"]
        usable = [(c, _usable_scopes(c, groups)) for c in active]
        usable = [(c, s) for c, s in usable if s]
        if usable:
            connector, scopes = usable[0]
            hints.append(Hint(source_id, system, "studio_connector", connector.id, scopes))
        elif matching:
            hints.append(Hint(source_id, system, "not_connected", None, ()))
        else:
            hints.append(Hint(source_id, system, "reference", None, ()))
    return hints


class KnowledgeHints:
    """Asks the knowledge map with the person's exchanged token."""

    def __init__(self, http: httpx.AsyncClient, base_url: str | None) -> None:
        self._http = http
        self._base = base_url.rstrip("/") if base_url else None

    @property
    def configured(self) -> bool:
        """Whether a map URL is set."""
        return self._base is not None

    @staticmethod
    def map_connector(bundle: PolicyBundle) -> ConnectorConfig | None:
        """The active connector for the map (audience ``mcp-knowledge-map``)."""
        return next(
            (
                c
                for c in bundle.connectors
                if c.state == "active"
                and c.audience == KNOWLEDGE_MAP_AUDIENCE
                and c.token_exchange is not None
            ),
            None,
        )

    async def hints(
        self,
        purpose: str,
        *,
        bundle: PolicyBundle,
        groups: frozenset[str],
        token: Callable[[ConnectorConfig], Awaitable[str]],
    ) -> dict[str, Any]:
        """The hint answer; never raises."""
        unavailable: dict[str, Any] = {"available": False, "hints": []}
        connector = self.map_connector(bundle)
        if self._base is None or connector is None:
            return unavailable
        try:
            bearer = await token(connector)
            response = await self._http.post(
                f"{self._base}/api/v1/route",
                json={"purpose": purpose},
                headers={"Authorization": f"Bearer {bearer}", "Accept": "application/json"},
                timeout=_TIMEOUT,
                follow_redirects=False,
            )
            if response.status_code != 200:  # noqa: PLR2004
                _LOG.info("knowledge map refused", extra={"status": response.status_code})
                return unavailable
            hints = map_routes(response.json(), bundle, groups)
        except Exception as exc:  # noqa: BLE001 - every failure means "no hints"
            _LOG.info("knowledge map unavailable", extra={"error_type": type(exc).__name__})
            return unavailable
        _LOG.info("knowledge hints", extra={"hints": len(hints)})
        return {"available": True, "hints": [h.to_json() for h in hints]}
