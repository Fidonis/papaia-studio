"""Links between an app and papaia Flow, derived from manifest, screens and code."""

from __future__ import annotations

import copy
import json
from typing import Any

from papaia_studio_core.flow_links import flow_links, serves_flow_steps
from papaia_studio_core.manifest import manifest_from_mapping

BASE: dict[str, Any] = {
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
            {
                "kind": "egress",
                "channel": "flow",
                "targets": ["order-done", "order-approval", "leave", "manual"],
            },
        ],
        "store": {
            "tables": [
                {
                    "name": "orders",
                    "class": "personal",
                    "columns": [
                        {"name": "customer", "type": "text"},
                        {"name": "done_at", "type": "datetime"},
                    ],
                    "assignment": {
                        "confirm": ["done_at"],
                        "handover": [
                            {
                                "step": "done_at",
                                "target": "order-done",
                                "fields": {"customer": "customer"},
                                "link": {"field": "order_link", "screen": "mine"},
                            }
                        ],
                    },
                }
            ]
        },
    },
}

SCREENS: dict[str, Any] = {
    "screens": [
        {
            "id": "new",
            "blocks": [
                {
                    "id": "f",
                    "type": "form",
                    "table": "orders",
                    "process": {
                        "target": "order-approval",
                        "fields": [{"name": "kunde", "column": "customer"}],
                        "link": "link",
                    },
                },
                {
                    "id": "w",
                    "type": "workflow",
                    "target": "leave",
                    "fields": [{"name": "days", "label": "Tage", "type": "number"}],
                },
                {"id": "r", "type": "requests", "target": "leave"},
            ],
        }
    ]
}


def _links(screens: dict[str, Any] | None = None, **kw: Any) -> list[dict[str, Any]]:
    manifest = manifest_from_mapping(copy.deepcopy(BASE))
    raw = None if screens is None else json.dumps(screens).encode()
    return [link.to_dict() for link in flow_links(manifest, raw, **kw)]


def test_every_link_of_a_block_app_is_derived() -> None:
    links = _links(SCREENS)
    kinds = [(link["kind"], link["target"], link["direction"]) for link in links]
    assert kinds == [
        ("handover", "order-approval", "app_starts"),
        ("start", "leave", "app_starts"),
        ("runs", "leave", "app_starts"),
        ("step_handover", "order-done", "app_starts"),
        ("assign", None, "flow_uses"),
        ("start", "manual", "app_starts"),
    ]
    handover = links[0]
    assert handover["table"] == "orders"
    assert handover["table_class"] == "personal"
    assert [(f["name"], f["source"], f["column"]) for f in handover["fields"]] == [
        ("kunde", "column", "customer"),
        ("link", "link", None),
    ]
    start = links[1]
    assert start["runs_as"] == "person"
    assert start["reads_runs"] is True
    assert start["fields"] == [{"name": "days", "source": "typed", "column": None, "label": "Tage"}]
    step = links[3]
    assert step["step"] == "done_at"
    assert [f["name"] for f in step["fields"]] == ["customer", "order_link"]
    assign = links[4]
    assert assign["runs_as"] == "run_person"
    assert assign["table"] == "orders"


def test_a_hand_written_app_shows_its_targets_without_fields() -> None:
    links = _links(None)
    starts = [link for link in links if link["kind"] == "start"]
    assert [link["target"] for link in starts] == ["order-approval", "leave", "manual"]
    assert all(link["fields"] == [] for link in starts)


def test_a_broken_screens_file_falls_back_to_the_manifest() -> None:
    manifest = manifest_from_mapping(copy.deepcopy(BASE))
    for raw in (b"\xff", b"[1]", b"{not json"):
        kinds = {link.kind for link in flow_links(manifest, raw)}
        assert kinds == {"step_handover", "assign", "start"}


def test_serving_a_step_is_read_from_the_code() -> None:
    assert serves_flow_steps({"app.js": b"await studio.task.complete({decision: 'approve'})"})
    assert serves_flow_steps({"src/main.ts": b"const t = await studio.task . context ()"})
    assert not serves_flow_steps({"app.js": b"const task = 1; complete()"})
    assert not serves_flow_steps({"README.md": b"task.complete("})
    assert not serves_flow_steps({"vendor/lib.js": b"task.complete("})
    assert not serves_flow_steps(None)
    links = _links(None, serves_steps=True)
    assert links[-1]["kind"] == "task"
    assert links[-1]["direction"] == "flow_uses"
    assert links[-1]["runs_as"] == "assignee"
