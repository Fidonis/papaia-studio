"""Inventory records ``papaia.inventory/1`` (GV-16, S-14 Nr. 4) and the deputy rule (GV-18)."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import pytest
import yaml
from papaia_kit import contract_dir

from papaia_studio_core.inventory import (
    INVENTORY_FORMAT,
    MUTATING_EFFECTS,
    InventoryError,
    catalog_entries,
    effects,
    inventory_document,
    inventory_flags,
    inventory_state,
    needs_deputy,
    validate_inventory,
)
from papaia_studio_core.manifest import load_manifest


def _manifest(permissions: list[dict[str, Any]]) -> Any:
    return load_manifest(
        yaml.safe_dump(
            {
                "apiVersion": "papaia-studio/v1",
                "kind": "App",
                "metadata": {"slug": "orders", "name": "Orders", "team": "sales", "purpose": "x"},
                "spec": {
                    "runtime": "static",
                    "entry": "index.html",
                    "visibility": {"reach": "private"},
                    "permissions": permissions,
                },
            }
        )
    )


def _item(**extra: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": "studio:app:3f1c2b7e-0000-4000-8000-000000000001",
        "kind": "app",
        "module": "studio",
        "title": "Orders",
        "version": "1",
        "state": "privat",
        "owner_sub": "u-alice",
        "shared_with": {"groups": [], "persons": 0},
        "catalog_entries": [],
        "max_data_class": "internal",
        "service_accounts": [],
        "created_at": "2026-11-01",
        "flags": [],
    }
    item.update(extra)
    return item


def test_checksum_and_order_follow_the_kit_example() -> None:
    """Same canonical JSON and checksum as the kit's example (conformance)."""
    example = json.loads((contract_dir() / "examples" / "inventory.v1.json").read_text("utf-8"))
    rebuilt = inventory_document(
        reversed(example["items"]),
        generated_on=date.fromisoformat(example["generated_on"]),
        sources=[(s["module"], s["status"]) for s in example["sources"]],
    )
    assert rebuilt == example


def test_document_validates_against_the_kit_schema() -> None:
    document = inventory_document([_item()], generated_on=date(2026, 11, 23))
    assert document["format"] == INVENTORY_FORMAT
    assert document["sources"] == [{"module": "studio", "status": "erreichbar"}]
    validate_inventory(document)


def test_unknown_fields_and_content_are_rejected() -> None:
    with pytest.raises(InventoryError):
        inventory_document([_item(rows=[{"amount": 1}])], generated_on=date(2026, 11, 23))
    with pytest.raises(InventoryError):
        inventory_document([_item(approver_sub="u-carol")], generated_on=date(2026, 11, 23))


def test_effects_cover_tools_and_egress() -> None:
    manifest = _manifest(
        [
            {"kind": "tool", "connector": "crm", "tools": ["list_orders"]},
            {"kind": "tool", "connector": "crm", "tools": ["update_order"], "access": "write"},
            {"kind": "tool", "connector": "files", "tools": ["remove"], "access": "delete"},
            {"kind": "egress", "channel": "mail", "targets": ["sales"]},
            {"kind": "view", "view": "open-orders"},
        ]
    )
    assert effects(manifest) == {"read", "write", "delete", "send"}
    assert needs_deputy(manifest)
    assert catalog_entries(manifest) == [
        {"catalog_id": "crm", "operations": ["list_orders", "update_order"], "effect": "write"},
        {"catalog_id": "files", "operations": ["remove"], "effect": "delete"},
        {"catalog_id": "mail", "operations": ["send"], "effect": "send"},
        {"catalog_id": "open-orders", "operations": ["read"], "effect": "read"},
    ]


def test_reading_apps_need_no_deputy() -> None:
    manifest = _manifest([{"kind": "view", "view": "open-orders"}])
    assert not needs_deputy(manifest)
    assert not effects(manifest) & MUTATING_EFFECTS


@pytest.mark.parametrize(
    ("app_state", "reach", "released", "expected"),
    [
        ("draft", "private", False, "entwurf"),
        ("in_review", "team", False, "entwurf"),
        ("released", "private", True, "privat"),
        ("released", "team", True, "freigegeben"),
        ("frozen", "team", True, "angehalten"),
        ("killed", "team", True, "angehalten"),
        ("archived", "team", True, "stillgelegt"),
    ],
)
def test_state_mapping(app_state: str, reach: str, released: bool, expected: str) -> None:
    assert inventory_state(app_state, reach, released=released) == expected


def test_flags() -> None:
    today = date(2026, 11, 23)
    assert inventory_flags(
        today=today,
        owner_active=False,
        deputy_sub=None,
        last_used=date(2026, 5, 1),
        created=date(2025, 1, 1),
        confirmed=date(2025, 10, 1),
    ) == ["confirmation_due", "deputy_missing", "owner_inactive", "unused_180d"]
    assert (
        inventory_flags(
            today=today,
            owner_active=True,
            deputy_sub="u-bob",
            last_used=date(2026, 11, 20),
            created=date(2026, 11, 1),
            confirmed=None,
        )
        == []
    )
    # Never used since creation more than 180 days ago counts as unused.
    assert inventory_flags(
        today=today,
        owner_active=True,
        deputy_sub=None,
        last_used=None,
        created=date(2026, 1, 1),
        confirmed=None,
    ) == ["deputy_missing", "unused_180d"]
