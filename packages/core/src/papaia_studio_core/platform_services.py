"""Adapter on the kit's platform catalog (S-03, ADR-0070).

The core renders ``platform/services.json`` (``papaia.platform-services/1``)
from every add-on's declaration. The schema, the checks and the entry hash
belong to the kit (``papaia_kit.catalog``); Studio keeps no copy of them.
This module turns a checked entry into what Studio needs: an *offered*
connection with its origin ``platform:<provider>/<id>@<version>`` and its
functions (operations with effect and data class). An entry grants nothing:
connecting one creates a connector proposal that a second administrator and
the data owner approve; tools are pinned afterwards as for every connector.

This module is pure: reading the bytes through the kit, the ``origin``
notation that ties a connector to its entry, and the connector proposal.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Final

from papaia_kit.catalog import (
    MAX_BYTES,
    SERVICES_FORMAT,
    CatalogError,
    Entry,
    content_hash,
    parse_services,
)

from papaia_studio_core.classes import DataClass
from papaia_studio_core.model_routes import PlatformRoutes
from papaia_studio_core.write_actions import actions_from_operations

#: Fields of an entry that say nothing about what it offers: whether its add-on
#: runs and which callers the core approved. The core changes both on its own.
_OPERATING_FIELDS: Final = ("state", "azp")

#: Studio's own provider name in the catalog: its entries describe Studio (the builder
#: server ``studio.builder``, the personal-area API) and are never offered as sources.
OWN_PROVIDER: Final = "papaia-studio"

#: Why an entry cannot become a connection: stable code and English sentence. The console
#: shows the code in the interface language (``adminArea.sources.reasons``).
REASONS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "own_entry": "Studio's own entry; it is no source for Studio's apps.",
        "not_mcp": "Only MCP servers become connections; this entry offers a different kind.",
        "stopped": "The add-on is stopped.",
        "no_person": "The server accepts no person token.",
        "no_address": "The entry names no address or audience.",
    }
)

__all__ = [
    "FORMAT",
    "MAX_BYTES",
    "OWN_PROVIDER",
    "REASONS",
    "OfferedEvent",
    "OfferedFunction",
    "OfferedService",
    "PlatformCatalogue",
    "approval_hash",
    "connector_proposal",
    "is_source_target",
    "load_catalogue",
    "origin_matches",
    "parse_origin",
    "platform_auth_problem",
    "service_from_entry",
]

FORMAT: Final = SERVICES_FORMAT
_PROVIDER = r"(?:core:)?[a-z0-9][a-z0-9_-]{0,63}"
_ENTRY = r"[a-z0-9][a-z0-9._-]{0,127}"
_ORIGIN = re.compile(
    rf"^platform:(?P<provider>{_PROVIDER})/(?P<id>{_ENTRY})"
    r"(?:@(?P<version>[A-Za-z0-9._+-]{1,40}))?$"
)
_TARGET = re.compile(rf"^platform:{_PROVIDER}(?:/{_ENTRY})?$")


@dataclass(frozen=True, slots=True)
class OfferedFunction:
    """One declared operation: what it does to data and the highest class it handles."""

    name: str
    title: dict[str, str]
    effect: str
    data_class: DataClass


@dataclass(frozen=True, slots=True)
class OfferedEvent:
    """One declared event."""

    name: str
    title: dict[str, str]
    data_class: DataClass


@dataclass(frozen=True, slots=True)
class OfferedService:
    """One catalog entry, as the consumer needs it."""

    id: str
    provider: str
    version: str
    kind: str
    state: str | None
    title: dict[str, str]
    address: str | None
    audience: str | None
    identity: tuple[str, ...]
    functions: tuple[OfferedFunction, ...]
    events: tuple[OfferedEvent, ...]
    content_hash: str
    #: The entry exactly as rendered (for display and change detection).
    raw: dict[str, Any]

    @property
    def approval_hash(self) -> str:
        """What an administrator decided on; equal while only ``state`` or ``azp`` moves."""
        return approval_hash(self.raw)

    @property
    def origin(self) -> str:
        """``platform:<provider>/<id>@<version>``: stored on connectors made from this entry."""
        return f"platform:{self.provider}/{self.id}@{self.version}"

    @property
    def operations(self) -> tuple[OfferedFunction, ...]:
        """The functions under the contract's name."""
        return self.functions

    @property
    def max_class(self) -> DataClass | None:
        """Highest data class any function declares."""
        classes = [f.data_class for f in self.functions]
        return max(classes, key=lambda c: c.rank) if classes else None

    @property
    def reason_code(self) -> str | None:
        """Why the entry cannot become a connection: a key of :data:`REASONS`, or ``None``."""
        if self.provider == OWN_PROVIDER:
            return "own_entry"
        if self.kind != "mcp":
            return "not_mcp"
        if self.state == "stopped":
            return "stopped"
        if "person" not in self.identity:
            return "no_person"
        if self.address is None or self.audience is None:
            return "no_address"
        return None

    @property
    def reason(self) -> str | None:
        """The reason as an English sentence; the console translates :attr:`reason_code`."""
        code = self.reason_code
        return None if code is None else REASONS[code]

    @property
    def connectable(self) -> bool:
        """Only running MCP servers that accept a person's exchanged token become connectors."""
        return self.reason_code is None


@dataclass(frozen=True, slots=True)
class PlatformCatalogue:
    """A checked catalog."""

    generated_at: str
    services: tuple[OfferedService, ...]
    #: Class of every model route (block ``models``); modules take it only from here.
    routes: PlatformRoutes = PlatformRoutes()


def approval_hash(entry: Mapping[str, Any]) -> str:
    """Hash of what an entry offers: the kit's entry hash without ``state`` and ``azp``.

    ``content_hash`` covers the whole entry, so every stop or start of an
    add-on and every approved caller moves it. This value is the one the
    kit's own ``approval_hash`` is defined as; it computes from a stored entry
    as well, so rows written earlier need no migration.
    """
    return content_hash({k: v for k, v in entry.items() if k not in _OPERATING_FIELDS})


def _text(value: Any) -> dict[str, str]:
    return {str(k): str(v) for k, v in dict(value).items()}


def service_from_entry(raw: Mapping[str, Any]) -> OfferedService:
    """An entry stored from a checked catalog (no check here)."""
    return OfferedService(
        id=str(raw["id"]),
        provider=str(raw["provider"]),
        version=str(raw["version"]),
        kind=str(raw["kind"]),
        state=raw.get("state"),
        title=_text(raw["title"]),
        address=raw.get("address"),
        audience=raw.get("audience"),
        identity=tuple(raw.get("identity") or ()),
        functions=tuple(
            OfferedFunction(
                name=str(op["name"]),
                title=_text(op["title"]),
                effect=str(op["effect"]),
                data_class=DataClass(op["data_class_max"]),
            )
            for op in raw.get("operations") or ()
        ),
        events=tuple(
            OfferedEvent(
                name=str(ev["name"]),
                title=_text(ev["title"]),
                data_class=DataClass(ev["data_class_max"]),
            )
            for ev in raw.get("events") or ()
        ),
        content_hash=str(raw["content_hash"]),
        raw=_thaw(raw),
    )


def _thaw(value: Any) -> Any:
    """Plain JSON values from the kit's read-only views (for storage)."""
    if isinstance(value, Mapping):
        return {str(k): _thaw(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_thaw(v) for v in value]
    return value


def _service(entry: Entry) -> OfferedService:
    return service_from_entry(entry.data)


def load_catalogue(data: bytes) -> PlatformCatalogue:
    """Check a rendered file with the kit. Raises ``ValueError`` naming place and rule."""
    try:
        catalog = parse_services(data)
    except CatalogError as exc:
        raise ValueError(str(exc)) from None
    services = tuple(_service(entry) for entry in catalog.entries.values())
    return PlatformCatalogue(
        catalog.generated_at, services, PlatformRoutes.from_catalog(catalog.data)
    )


def parse_origin(origin: str | None) -> tuple[str, str, str | None] | None:
    """``(provider, id, version)`` of a platform origin; ``None`` for anything else."""
    if not origin:
        return None
    match = _ORIGIN.fullmatch(origin)
    if match is None:
        return None
    return match["provider"], match["id"], match["version"]


def platform_auth_problem(
    origin: str | None, auth_mode: str, exchange_kind: str | None
) -> str | None:
    """The field that keeps a platform connection from reading as the person; ``None``: fine.

    A connector connected from the platform catalog reads only with the
    acting person's token exchanged in the core realm (RFC 8693, one audience
    per token; STU-02). A minted gateway token, a passed-through session token
    or another issuer's flow would let the source decide on someone other than
    the person, so the control plane refuses such a connector and the gateway
    refuses every call to one. Connectors registered by hand are not affected.
    """
    if parse_origin(origin) is None:
        return None
    if auth_mode != "token_exchange":
        return "auth_mode"
    if exchange_kind != "rfc8693":
        return "token_exchange.kind"
    return None


def is_source_target(target: str) -> bool:
    """Whether ``target`` is a valid ``source`` kill-switch target."""
    return _TARGET.fullmatch(target) is not None


def origin_matches(target: str, origin: str | None) -> bool:
    """Whether a ``source`` kill switch on ``target`` covers a connector of ``origin``.

    ``platform:paperless`` covers every entry of the add-on,
    ``platform:paperless/paperless.documents`` that entry in every version.
    A profile of the core is a provider like an add-on: ``platform:core:rag``.
    """
    parsed = parse_origin(origin)
    if parsed is None or not is_source_target(target):
        return False
    provider, entry, _version = parsed
    return target in (f"platform:{provider}", f"platform:{provider}/{entry}")


def connector_proposal(
    service: OfferedService,
    *,
    name: str,
    token_endpoint: str,
    client_id: str,
    client_secret_ref: str,
    data_owner: str,
) -> dict[str, Any]:
    """A connector document (control-plane ``ConnectorIn`` fields) for one entry.

    Tools are deliberately absent: they are pinned with their classes after
    the connector was approved. Raises ``ValueError`` for entries that cannot
    be connected.
    """
    if not service.connectable or service.audience is None or service.address is None:
        raise ValueError("this service cannot be connected")
    body: dict[str, Any] = {
        "name": name,
        "url": service.address,
        "transport": "streamable_http",
        "auth_mode": "token_exchange",
        "audience": service.audience,
        "location": "local",
        "processor_agreement": True,
        "token_exchange": {
            "kind": "rfc8693",
            "token_endpoint": token_endpoint,
            "client_id": client_id,
            "client_secret_ref": client_secret_ref,
            "audience": service.audience,
        },
        "context_assertion": "send",
        "origin": service.origin,
        "data_owner": data_owner,
    }
    body["knowledge_source"] = service.id
    # Writing functions carry their title and object argument into the shell's
    # confirmation (S-04 no. 3); pinning them for apps stays a separate step.
    actions = actions_from_operations(service.raw.get("operations") or ())
    if actions:
        body["write_actions"] = actions
    return body
