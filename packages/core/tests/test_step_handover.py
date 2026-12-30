"""Confirmations that hand an entry over to a process (ADR-0113): manifest and diff."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from papaia_studio_core.diff import ChangeKind, ReleaseSnapshot, capability_diff
from papaia_studio_core.manifest import ManifestError, manifest_from_mapping

HANDOVER: dict[str, Any] = {
    "step": "done_at",
    "target": "order-done",
    "fields": {"customer": "customer", "done_at": "done_at"},
    "link": {"field": "order_link", "screen": "all"},
}


def _manifest(handover: list[dict[str, Any]], targets: list[str] | None = None) -> dict[str, Any]:
    return {
        "apiVersion": "papaia-studio/v1",
        "kind": "App",
        "metadata": {
            "slug": "orders-app",
            "name": "Orders",
            "team": "drivers",
            "purpose": "Orders",
            "retention_days": 90,
        },
        "spec": {
            "visibility": {"reach": "team", "groups": ["drivers"]},
            "permissions": [
                {"kind": "store", "tables": ["orders"]},
                {"kind": "egress", "channel": "flow", "targets": targets or ["order-done"]},
            ],
            "store": {
                "tables": [
                    {
                        "name": "orders",
                        "columns": [
                            {"name": "customer", "type": "text"},
                            {"name": "accepted_at", "type": "datetime"},
                            {"name": "done_at", "type": "datetime"},
                            {"name": "proof", "type": "attachment"},
                        ],
                        "assignment": {
                            "confirm": ["accepted_at", "done_at", "proof"],
                            "handover": handover,
                        },
                    }
                ]
            },
        },
    }


def test_a_declared_hand_over_is_read() -> None:
    table = manifest_from_mapping(_manifest([HANDOVER])).spec.store.tables[0]
    assert table.assignment is not None
    found = table.assignment.handover_of("done_at")
    assert found is not None
    assert found.target == "order-done"
    assert dict(found.fields) == {"customer": "customer", "done_at": "done_at"}
    assert table.assignment.handover_of("accepted_at") is None


@pytest.mark.parametrize(
    "change",
    [
        {"step": "customer"},  # no confirmation column
        {"step": "proof"},  # the photo of a step, not its time
        {"fields": {"customer": "nothing"}},
        {"fields": {"proof": "proof"}},  # a photo goes by the link
        {"target": "elsewhere"},  # not declared as a flow target
    ],
)
def test_a_hand_over_that_does_not_fit_is_refused(change: dict[str, Any]) -> None:
    with pytest.raises(ManifestError):
        manifest_from_mapping(_manifest([HANDOVER | change]))


def test_one_step_hands_over_once() -> None:
    with pytest.raises(ManifestError):
        manifest_from_mapping(_manifest([HANDOVER, HANDOVER | {"target": "order-done"}]))


def test_a_new_or_changed_hand_over_needs_a_review() -> None:
    before = ReleaseSnapshot(manifest_from_mapping(_manifest([])))
    after = ReleaseSnapshot(manifest_from_mapping(_manifest([HANDOVER])))
    added = [c for c in capability_diff(before, after).changes if c.kind is ChangeKind.HANDOVER]
    assert {c.subject for c in added} == {
        "order-done: (orders.done_at)",
        "order-done:customer (orders.done_at)",
        "order-done:done_at (orders.done_at)",
        "order-done:order_link (orders.done_at)",
    }
    remapped = copy.deepcopy(HANDOVER) | {"fields": {"customer": "accepted_at"}}
    changed = ReleaseSnapshot(manifest_from_mapping(_manifest([remapped])))
    diff = capability_diff(after, changed)
    assert diff.requires_review
    assert any(c.kind is ChangeKind.HANDOVER for c in diff.changes)
