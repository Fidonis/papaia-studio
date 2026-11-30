"""Write actions of connector functions (S-04 no. 1 and 3, STU-03, PLT-72)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import ValidationError

from papaia_studio_core.manifest import Access
from papaia_studio_core.platform_services import connector_proposal, load_catalogue
from papaia_studio_core.write_actions import (
    MAX_WRITE_ACTIONS,
    WriteAction,
    WriteClass,
    actions_from_operations,
    parse_write_actions,
    required_access,
)

from .test_platform_services import _example, probe_entry


@pytest.mark.parametrize(
    ("declaration", "expected"),
    [
        ({"effect": "delete"}, WriteClass.FINAL),
        ({"effect": "write", "undo": "remove_tag"}, WriteClass.REVERSIBLE),
        ({"effect": "write"}, WriteClass.AFFECTS_OTHERS),
        ({"effect": "send"}, WriteClass.AFFECTS_OTHERS),
    ],
)
def test_every_write_action_has_exactly_one_class(
    declaration: dict[str, Any], expected: WriteClass
) -> None:
    """PLT-59-A1: no writing action is unclassified."""
    assert WriteAction.model_validate(declaration).write_class is expected


def test_a_delete_is_final_and_declares_no_undo() -> None:
    with pytest.raises(ValidationError):
        WriteAction.model_validate({"effect": "delete", "undo": "restore"})


@pytest.mark.parametrize(
    ("effect", "access"),
    [
        ("read", Access.READ),
        ("check", Access.READ),
        ("write", Access.WRITE),
        ("send", Access.WRITE),
        ("delete", Access.DELETE),
    ],
)
def test_the_effect_decides_the_access_apps_need(effect: str, access: Access) -> None:
    assert required_access(effect) is access


def test_declarations_are_checked_at_the_boundary() -> None:
    with pytest.raises(ValidationError):
        parse_write_actions({"t": {"effect": "write", "colour": "red"}})
    with pytest.raises(ValidationError):
        parse_write_actions({"t": {"effect": "write", "resource": "a b"}})
    with pytest.raises(ValueError, match="at most"):
        parse_write_actions({f"t{i}": {"effect": "write"} for i in range(MAX_WRITE_ACTIONS + 1)})
    assert parse_write_actions(None) == {}


def test_titles_fall_back_to_german_then_english_then_the_tool() -> None:
    action = WriteAction.model_validate({"effect": "write", "title": {"en": "Set tag"}})
    assert action.display_title("de", "set_tag") == "Set tag"
    assert (
        WriteAction.model_validate({"effect": "write"}).display_title("de", "set_tag") == "set_tag"
    )


def test_the_catalog_names_writing_functions_and_their_object() -> None:
    operations = probe_entry("probe.items")["operations"]
    actions = actions_from_operations(operations)
    assert actions == {
        "probe_write": {
            "effect": "write",
            "title": {"de": "probe_write", "en": "probe_write"},
            "resource": "item_id",
        },
        "probe_delete": {
            "effect": "delete",
            "title": {"de": "probe_delete", "en": "probe_delete"},
            "resource": "item_id",
        },
    }


def test_a_proposal_carries_the_write_actions_of_its_entry() -> None:
    document = _example()
    document["services"].append(probe_entry("probe.items"))
    services = load_catalogue(json.dumps(document).encode("utf-8")).services
    service = next(s for s in services if s.id == "probe.items")
    body = connector_proposal(
        service,
        name="probe",
        token_endpoint="https://auth.example.test/token",
        client_id="papaia-studio-gateway",
        client_secret_ref="env:PAPAIA_STUDIO_OIDC_CLIENT_SECRET",
        data_owner="group:probe-admin",
    )
    assert set(body["write_actions"]) == {"probe_write", "probe_delete"}
    assert "tools" not in body  # pinning, and with it the release for apps, stays separate
