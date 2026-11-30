"""Inventory records ``papaia.inventory/1`` and the deputy rule (GV-16..GV-18, S-14 Nr. 4).

Studio serves its part of the platform inventory: one item per app with
owner, deputy, last approval, the catalogue entries it uses with their widest
effect, the highest data class, sharing, days of creation, last use and last
confirmation, and computed flags. The document carries no content (no rows,
no source code, no free text beyond the app title).

The format, the checksum and the sort order are the kit's
(``papaia_kit/_data/contract/inventory.md``); every document is validated
against the kit schema before it leaves the service, so a field the schema
does not know is refused instead of served.

Effects of a manifest: a tool permission has the effect of its access
(``read``, ``write``, ``delete``), an egress permission is ``send`` and a
view is ``read``. Apps whose effects include ``write``, ``send`` or
``delete`` need a deputy before they can be submitted (GV-18).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from datetime import date, timedelta
from functools import cache
from typing import Any, Final

from jsonschema import Draft202012Validator
from papaia_kit import schemas_dir

from papaia_studio_core.manifest import (
    EgressPermission,
    Manifest,
    ToolPermission,
    ViewPermission,
)

__all__ = [
    "CONFIRMATION_DAYS",
    "DEPUTY_REQUIRED_CODE",
    "INVENTORY_FORMAT",
    "MUTATING_EFFECTS",
    "UNUSED_DAYS",
    "InventoryError",
    "catalog_entries",
    "effects",
    "inventory_document",
    "inventory_flags",
    "inventory_state",
    "needs_deputy",
    "validate_inventory",
]

INVENTORY_FORMAT: Final = "papaia.inventory/1"
#: Module error code of ``deputy_required`` (S-14 Nr. 4).
DEPUTY_REQUIRED_CODE: Final = "STUDIO-DEPUTY-001"
#: Effects that need a deputy before submission (GV-18).
MUTATING_EFFECTS: Final = frozenset({"write", "send", "delete"})
#: A confirmation is due this many days after the last one (12 months, GV-20).
CONFIRMATION_DAYS: Final = 365
#: An object is flagged unused after this many days without use (GV-20).
UNUSED_DAYS: Final = 180

#: Widest effect first (kit contract: delete, send, write, check, read).
_EFFECT_ORDER: Final = ("delete", "send", "write", "check", "read")


class InventoryError(ValueError):
    """A document that does not follow ``papaia.inventory/1``."""


@cache
def _validator() -> Draft202012Validator:
    schema = json.loads((schemas_dir() / "inventory.v1.schema.json").read_text("utf-8"))
    return Draft202012Validator(schema)


def validate_inventory(document: Mapping[str, Any]) -> None:
    """Raise :class:`InventoryError` unless ``document`` matches the kit schema."""
    errors = sorted(_validator().iter_errors(document), key=lambda e: list(e.absolute_path))
    if errors:
        where = "/".join(str(p) for p in errors[0].absolute_path) or "(root)"
        raise InventoryError(f"inventory document invalid at {where}: {errors[0].message}")


def _entries(manifest: Manifest) -> dict[str, tuple[set[str], set[str]]]:
    """``{catalog_id: (operations, effects)}`` of the permissions."""
    found: dict[str, tuple[set[str], set[str]]] = {}
    for permission in manifest.spec.permissions:
        if isinstance(permission, ToolPermission):
            key, operations, effect = (
                permission.connector,
                set(permission.tools),
                permission.access.value,
            )
        elif isinstance(permission, EgressPermission):
            key, operations, effect = permission.channel.value, {"send"}, "send"
        elif isinstance(permission, ViewPermission):
            key, operations, effect = permission.view, {"read"}, "read"
        else:
            continue
        ops, kinds = found.setdefault(key, (set(), set()))
        ops.update(operations)
        kinds.add(effect)
    return found


def effects(manifest: Manifest) -> frozenset[str]:
    """Every effect the manifest declares."""
    return frozenset(e for _, kinds in _entries(manifest).values() for e in kinds)


def needs_deputy(manifest: Manifest) -> bool:
    """Whether the app writes, sends or deletes (GV-18)."""
    return bool(effects(manifest) & MUTATING_EFFECTS)


def catalog_entries(manifest: Manifest) -> list[dict[str, Any]]:
    """``{catalog_id, operations[], effect}`` per entry, widest effect, sorted by id."""
    result = []
    for key in sorted(found := _entries(manifest)):
        operations, kinds = found[key]
        widest = next(e for e in _EFFECT_ORDER if e in kinds)
        result.append({"catalog_id": key, "operations": sorted(operations), "effect": widest})
    return result


def inventory_state(app_state: str, reach: str, *, released: bool) -> str:
    """Inventory state of a Studio app (``entwurf`` ... ``stillgelegt``)."""
    if app_state == "archived":
        return "stillgelegt"
    if app_state in {"frozen", "killed"}:
        return "angehalten"
    if not released:
        return "entwurf"
    return "privat" if reach == "private" else "freigegeben"


def inventory_flags(  # noqa: PLR0913 - one argument per fact
    *,
    today: date,
    owner_active: bool,
    deputy_sub: str | None,
    last_used: date | None,
    created: date,
    confirmed: date | None,
) -> list[str]:
    """Computed flags, sorted (``confirmation_due``, ``deputy_missing``, ...)."""
    flags = set()
    if today - (confirmed or created) > timedelta(days=CONFIRMATION_DAYS):
        flags.add("confirmation_due")
    if deputy_sub is None:
        flags.add("deputy_missing")
    if not owner_active:
        flags.add("owner_inactive")
    if today - (last_used or created) > timedelta(days=UNUSED_DAYS):
        flags.add("unused_180d")
    return sorted(flags)


def _canonical(body: Mapping[str, Any]) -> bytes:
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def inventory_document(
    items: Iterable[Mapping[str, Any]],
    *,
    generated_on: date,
    sources: Iterable[tuple[str, str]] = (("studio", "erreichbar"),),
) -> dict[str, Any]:
    """A validated ``papaia.inventory/1`` document with checksum, items sorted by id."""
    body: dict[str, Any] = {
        "format": INVENTORY_FORMAT,
        "generated_on": generated_on.isoformat(),
        "sources": [{"module": module, "status": status} for module, status in sorted(sources)],
        "items": sorted((dict(i) for i in items), key=lambda i: str(i.get("id", "")).encode()),
    }
    body["checksum"] = "sha256:" + hashlib.sha256(_canonical(body)).hexdigest()
    validate_inventory(body)
    return body
