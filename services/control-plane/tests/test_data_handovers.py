"""Data handovers: received once per person and key, checked against Data, drafted once (S-15)."""

from __future__ import annotations

import base64
import json
import uuid
from typing import Any

from sqlalchemy import select, text

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import TrailEvent
from papaia_studio_core.handover import CONTRACT_VERSION, draft_screens, validate_handover

INTERNAL = {"Authorization": "Bearer " + "i" * 40}
KEY = "6f1c2a8e-2b0d-4c51-9a63-3c1b7d2f4e10"


def handover_object(**changes: Any) -> dict[str, Any]:
    document: dict[str, Any] = {
        "contract_version": CONTRACT_VERSION,
        "idempotency_key": KEY,
        "title": "Auftragswert nach Region",
        "analysis": {"id": "nach-region", "version": 3},
        "dataset": {"id": "auftraege", "version": 2},
        "metrics": [{"id": "auftragswert", "version": 1}],
        "charts": [
            {
                "kind": "balken",
                "metric": {"id": "auftragswert", "version": 1},
                "dimensions": ["region"],
            },
            {"kind": "kachel", "metric": {"id": "auftragswert", "version": 1}},
        ],
        "data_class": "internal",
        "review_status": "geprueft",
        "return_url": "https://data.example.com/analyses/nach-region/versions/3",
    }
    document.update(changes)
    return document


async def receive(flow: Any, sub: str = "u-alice", **changes: Any) -> Any:
    return await flow.api.client.post(
        "/internal/v1/handovers",
        params={"tenant": "acme"},
        json={"object": handover_object(**changes)},
        headers={**INTERNAL, **flow.api.as_(sub, **flow.author_claims(sub))},
    )


async def internal(flow: Any, path: str, sub: str = "u-alice", body: Any = None) -> Any:
    method = "GET" if body is None else "POST"
    return await flow.api.client.request(
        method,
        f"/internal/v1/handovers/{path}",
        params={"tenant": "acme"},
        json=body,
        headers={**INTERNAL, **flow.api.as_(sub, **flow.author_claims(sub))},
    )


def b64(content: str) -> str:
    return base64.b64encode(content.encode("utf-8")).decode("ascii")


def draft_files(screens: dict[str, Any] | None = None) -> list[dict[str, str]]:
    screens = screens or draft_screens(validate_handover(handover_object()))
    return [
        {"path": "app.screens.json", "content_base64": b64(json.dumps(screens))},
        {"path": "index.html", "content_base64": b64("<!doctype html><title>x</title>")},
    ]


async def make_draft(flow: Any, handover_id: str, sub: str = "u-alice", files: Any = None) -> Any:
    return await flow.api.request(
        "POST",
        f"/api/v1/handovers/{handover_id}:draft",
        sub,
        claims=flow.author_claims(sub),
        json={
            "slug": "auftragswert-nach-region",
            "name": "Auftragswert nach Region",
            "team": "controlling",
            "files": files if files is not None else draft_files(),
        },
    )


async def trail(ctx: AppContext, prefix: str) -> list[TrailEvent]:
    async with ctx.db.session() as session:
        rows = (await session.execute(select(TrailEvent).order_by(TrailEvent.seq))).scalars()
        return [r for r in rows if r.event_type.startswith(prefix)]


def data_of(event: TrailEvent) -> dict[str, Any]:
    data: dict[str, Any] = event.body["data"]
    return data


# -- received ----------------------------------------------------------------------------


async def test_a_handover_is_stored_once_per_person_and_key(flow: Any, ctx: AppContext) -> None:
    await flow.touch("u-alice", **flow.author_claims("u-alice"))
    first = await receive(flow)
    assert first.status_code == 201, first.text
    second = await receive(flow)
    assert second.status_code == 200, second.text
    doc = first.json()
    assert second.json() == {**doc, "created": False}
    assert doc["state"] == "received"
    assert doc["object"] == handover_object()
    uuid.UUID(doc["draft_id"])
    # The same key from another person is another handover.
    await flow.touch("u-bob", **flow.author_claims("u-bob"))
    other = await receive(flow, "u-bob")
    assert other.status_code == 201
    assert other.json()["id"] != doc["id"]
    events = await trail(ctx, "data_handover.")
    assert [e.event_type for e in events] == ["data_handover.received"] * 2
    assert data_of(events[0])["analysis"] == "nach-region@3"
    assert "correlation_id" in data_of(events[0])
    assert "data.example.com" not in json.dumps(events[0].body)


async def test_foreign_version_is_refused_and_nothing_stored(flow: Any, ctx: AppContext) -> None:
    await flow.touch("u-alice", **flow.author_claims("u-alice"))
    response = await receive(flow, contract_version="papaia.data-handover/2")
    assert response.status_code == 422
    assert response.json()["code"] == "STUDIO-HANDOVER-001"
    rows = await receive(flow, rows=[[1]])
    assert rows.status_code == 422
    async with ctx.db.session() as session:
        count = (await session.execute(text("SELECT count(*) FROM data_handovers"))).scalar_one()
    assert count == 0


async def test_a_handover_needs_the_internal_caller_and_a_person(flow: Any) -> None:
    no_secret = await flow.api.client.post(
        "/internal/v1/handovers",
        params={"tenant": "acme"},
        json={"object": handover_object()},
        headers=flow.api.as_("u-alice", **flow.author_claims("u-alice")),
    )
    assert no_secret.status_code == 401
    no_person = await flow.api.client.post(
        "/internal/v1/handovers",
        params={"tenant": "acme"},
        json={"object": handover_object()},
        headers=INTERNAL,
    )
    assert no_person.status_code == 401


# -- checked / refused ---------------------------------------------------------------------


async def test_only_the_receiving_person_reads_and_checks_it(flow: Any) -> None:
    await flow.touch("u-alice", **flow.author_claims("u-alice"))
    handover_id = (await receive(flow)).json()["id"]
    assert (await internal(flow, handover_id, "u-mallory")).status_code == 404
    assert (await internal(flow, f"{handover_id}:checked", "u-mallory", {})).status_code == 404
    assert (await internal(flow, handover_id)).json()["state"] == "received"
    checked = await internal(flow, f"{handover_id}:checked", body={})
    assert checked.status_code == 200
    assert checked.json()["state"] == "checked"


async def test_a_refusal_by_data_creates_no_draft(flow: Any, ctx: AppContext) -> None:
    await flow.touch("u-alice", **flow.author_claims("u-alice"))
    handover_id = (await receive(flow)).json()["id"]
    refused = await internal(flow, f"{handover_id}:refused", body={"code": "STUDIO-DATA-003"})
    assert refused.status_code == 200
    assert (refused.json()["state"], refused.json()["refusal_code"]) == (
        "refused",
        "STUDIO-DATA-003",
    )
    bad = await internal(flow, f"{handover_id}:refused", body={"code": "<script>"})
    assert bad.status_code == 422
    response = await make_draft(flow, handover_id)
    assert response.status_code == 409
    assert response.json()["code"] == "handover_not_checked"
    assert [e.event_type for e in await trail(ctx, "data_handover.")] == [
        "data_handover.received",
        "data_handover.refused",
    ]


# -- drafted --------------------------------------------------------------------------------


async def checked_handover(flow: Any) -> dict[str, Any]:
    await flow.touch("u-alice", **flow.author_claims("u-alice"))
    doc = (await receive(flow)).json()
    assert (await internal(flow, f"{doc['id']}:checked", body={})).status_code == 200
    return dict(doc)


async def test_the_draft_is_a_private_app_with_the_reserved_id(flow: Any, ctx: AppContext) -> None:
    doc = await checked_handover(flow)
    response = await make_draft(flow, doc["id"])
    assert response.status_code == 201, response.text
    app = response.json()
    assert app["id"] == doc["draft_id"]
    assert app["reach"] == "private"
    # Again: the same app, never a second one.
    again = await make_draft(flow, doc["id"])
    assert again.status_code == 200
    assert again.json()["id"] == app["id"]
    mine = await flow.api.request("GET", "/api/v1/apps", "u-alice", claims=flow.author_claims())
    assert [a["id"] for a in mine.json()["items"]] == [app["id"]]
    assert (await internal(flow, doc["id"])).json()["state"] == "drafted"
    events = [e.event_type for e in await trail(ctx, "data_handover.")]
    assert events == [
        "data_handover.received",
        "data_handover.checked",
        "data_handover.drafted",
    ]


async def test_the_draft_keeps_exactly_the_bindings_of_the_handover(flow: Any) -> None:
    doc = await checked_handover(flow)
    screens = draft_screens(validate_handover(handover_object()))
    screens["sources"]["m1"]["metric"]["version"] = 2
    changed = await make_draft(flow, doc["id"], files=draft_files(screens))
    assert changed.status_code == 422
    assert changed.json()["code"] == "handover_bindings_changed"
    missing = await make_draft(flow, doc["id"], files=draft_files()[1:])
    assert missing.status_code == 422


async def test_someone_else_cannot_draft_it(flow: Any) -> None:
    doc = await checked_handover(flow)
    await flow.touch("u-mallory", **flow.author_claims("u-mallory"))
    assert (await make_draft(flow, doc["id"], "u-mallory")).status_code == 404


async def test_the_banner_shows_where_the_draft_came_from(flow: Any) -> None:
    doc = await checked_handover(flow)
    app_id = (await make_draft(flow, doc["id"])).json()["id"]
    response = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/handover", "u-alice", claims=flow.author_claims()
    )
    assert response.status_code == 200, response.text
    assert response.json() == {
        "title": "Auftragswert nach Region",
        "dataset": {"id": "auftraege", "version": 2},
        "analysis": {"id": "nach-region", "version": 3},
        "metrics": 1,
        "return_url": "https://data.example.com/analyses/nach-region/versions/3",
        "from": "data:analysis:nach-region~3",
        "bindings": [
            {"source": "m1", "metric": {"id": "auftragswert", "version": 1}},
            {"source": "m2", "metric": {"id": "auftragswert", "version": 1}},
        ],
    }
    await flow.touch("u-mallory", **flow.author_claims("u-mallory"))
    foreign = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app_id}/handover",
        "u-mallory",
        claims=flow.author_claims("u-mallory"),
    )
    assert foreign.status_code == 404
    plain = await flow.create_app("plain-app")
    none = await flow.api.request(
        "GET", f"/api/v1/apps/{plain['id']}/handover", "u-alice", claims=flow.author_claims()
    )
    assert none.status_code == 404


# -- runtime bindings of a release (S-16) ---------------------------------------------------


async def test_a_release_names_the_data_metrics_its_screens_bind(flow: Any) -> None:
    """The gateway reads only the metric versions the release binds (S-16 Nr. 1)."""
    app = await flow.create_app("auftragswert")
    screens = draft_screens(validate_handover(handover_object()))
    screens["sources"]["orders"] = {"kind": "table", "table": "orders"}
    screens["tables"] = [
        {
            "name": "orders",
            "label": "Aufträge",
            "columns": [{"name": "region", "type": "text", "label": "Region"}],
        }
    ]
    await flow.commit(app["id"], {"app.screens.json": json.dumps(screens)})
    release = (await flow.request_release(app["id"])).json()
    response = await flow.api.client.get(
        "/internal/v1/releases/resolve",
        params={"tenant": "acme", "slug": "auftragswert", "release": release["id"]},
        headers={**INTERNAL, **flow.api.as_(flow.AUTHOR, **flow.author_claims())},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data_metrics"] == [
        {"metric": {"id": "auftragswert", "version": 1}, "dimensions": ["region"], "filters": []},
        {"metric": {"id": "auftragswert", "version": 1}, "dimensions": [], "filters": []},
    ]
    # The shell's confirmations use the labels of the screens (ADR-0104).
    assert response.json()["labels"] == {
        "tables": {"orders": {"label": "Aufträge", "columns": {"region": "Region"}}},
        "values": {},
    }


async def test_a_release_without_screens_binds_no_data_metric(flow: Any) -> None:
    app = await flow.create_app("rechner")
    release = (await flow.request_release(app["id"])).json()
    response = await flow.api.client.get(
        "/internal/v1/releases/resolve",
        params={"tenant": "acme", "slug": "rechner", "release": release["id"]},
        headers={**INTERNAL, **flow.api.as_(flow.AUTHOR, **flow.author_claims())},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data_metrics"] == []
    assert response.json()["labels"] == {"tables": {}, "values": {}}
