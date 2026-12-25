"""The task for an entry somebody gave to a person (ADR-0104)."""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import text
from test_assistant_apps import TEAM, _approve, _released, manifest_yaml

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.services.subjects import store_schema_name

STORE = """
    store:
      tables:
        - name: orders
          class: internal
          columns: [{name: customer, type: text}, {name: done_at, type: datetime}]
          assignment: {confirm: [done_at], screen: mine}
          grants:
            - {who: {kind: owner}, read: true, assign: true}
            - {who: {kind: audience}, read: true, update: true, rows: involved}
"""


def _manifest(slug: str) -> str:
    document = manifest_yaml(slug).rstrip().replace("purpose: KPIs", "purpose: KPIs\n  retention_days: 90")
    return document + "\n" + "\n".join(line[2:] for line in STORE.strip("\n").splitlines()) + "\n"


async def _tasks(flow: Any, sub: str, groups: tuple[str, ...] = (TEAM,)) -> list[dict[str, Any]]:
    answer = await flow.api.request("GET", "/api/v1/me/tasks", sub, claims={"groups": groups})
    assert answer.status_code == 200, answer.text
    return [t for t in answer.json()["tasks"] if t["kind"] == "assigned_entry"]


async def test_an_entry_is_a_task_until_it_is_confirmed_or_taken_back(
    flow: Any, ctx: AppContext
) -> None:
    await flow.register_view()
    app_id, release = await _released(flow, "orders-app", _manifest("orders-app"))
    await _approve(flow, release["id"])
    assert await _tasks(flow, "u-dora") == []  # nobody opened the app: there is no table yet
    schema = store_schema_name(uuid.UUID(app_id))
    at = "2027-01-04T07:00:00+00:00"
    trail = json.dumps([{"kind": "assigned", "at": at, "by": "u-x", "to": "u-dora"}])
    async with ctx.db.session() as session:
        await session.execute(text(f'CREATE SCHEMA "{schema}"'))
        await session.execute(
            text(
                f'CREATE TABLE "{schema}".orders (id text, _tenant text, customer text, '
                "done_at timestamptz, _assignee_sub text, _trail jsonb, "
                "_created_at timestamptz DEFAULT now())"
            )
        )
        for key, tenant, who, done in (
            ("e-1", "acme", "u-dora", None),
            ("e-2", "acme", "u-dora", "2027-01-04T09:00:00Z"),
            ("e-3", "acme", "u-ben", None),
            ("e-4", "acme", None, None),
            ("e-5", "other", "u-dora", None),
        ):
            await session.execute(
                text(
                    f'INSERT INTO "{schema}".orders VALUES '  # noqa: S608 - test
                    "(:k, :t, 'Secret customer', CAST(CAST(:d AS text) AS timestamptz), :w, "
                    "CAST(:trail AS jsonb))"
                ),
                {"k": key, "t": tenant, "d": done, "w": who, "trail": trail},
            )

    (task,) = await _tasks(flow, "u-dora")
    assert task["id"] == "studio:assigned_entry:e-1"
    assert task["href"] == "/a/orders-app/mine"
    assert task["created_at"].startswith("2027-01-04T07:00:00")
    assert "Secret customer" not in json.dumps(task)
    assert [t["ref"]["entry_id"] for t in await _tasks(flow, "u-ben")] == ["e-3"]
    # Whoever may no longer open the app has no task either.
    assert await _tasks(flow, "u-dora", ("sales",)) == []

    async with ctx.db.session() as session:
        await session.execute(
            text(f'UPDATE "{schema}".orders SET _assignee_sub = NULL WHERE id = \'e-1\'')  # noqa: S608
        )
    assert await _tasks(flow, "u-dora") == []
    summary = await flow.api.request(
        "GET", "/api/v1/me/tasks/summary", "u-ben", claims={"groups": (TEAM,)}
    )
    assert summary.json()["open"] >= 1
