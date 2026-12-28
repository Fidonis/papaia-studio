"""Data-subject requests with four eyes and a deletion journal; catalog pins and drift."""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

from sqlalchemy import func, select, text, update

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import PrincipalRecord, SubjectRequest
from papaia_studio_control_plane.services.catalog import schema_hash
from papaia_studio_control_plane.services.subjects import store_schema_name

PRIVACY = {"roles": ("privacy_coordinator",)}
INTERNAL = {"Authorization": "Bearer " + "i" * 40}
STORE_MANIFEST = """\
apiVersion: papaia-studio/v1
kind: App
metadata:
  {slug: contacts, name: Contacts, team: controlling, purpose: Contact list, retention_days: 365}
spec:
  runtime: static
  entry: index.html
  visibility: {reach: private}
  permissions: []
  store:
    tables:
      - name: people
        class: personal
        columns:
          - {name: email, type: text, personal: true}
          - {name: note, type: text}
"""


async def _store(ctx: AppContext, app_id: str) -> str:
    """Create the app store table the gateway would create; returns the schema."""
    # Schema names come from store_schema_name (a parsed UUID), never from input.
    schema = store_schema_name(uuid.UUID(app_id))
    async with ctx.db.session() as session:
        await session.execute(text(f'CREATE SCHEMA "{schema}"'))
        await session.execute(
            text(f'CREATE TABLE "{schema}".people (id text primary key, email text, note text)')
        )
        await session.execute(
            text(f'INSERT INTO "{schema}".people VALUES (:a, :b, :c), (:d, :e, :f)'),  # noqa: S608
            {
                "a": "r1",
                "b": "jane@example.test",
                "c": "a",
                "d": "r2",
                "e": "max@example.test",
                "f": "b",
            },
        )
    return schema


async def _rows(ctx: AppContext, schema: str) -> list[str]:
    async with ctx.db.session() as session:
        result = await session.execute(
            text(f'SELECT id FROM "{schema}".people ORDER BY id')  # noqa: S608
        )
        return [str(v) for v in result.scalars()]


async def _approve_all(flow: Any, release: dict[str, Any]) -> None:
    """Approve every required role with a distinct, qualified person."""
    if release["status"] != "pending_review":
        return
    for index, role in enumerate(release["risk"]["required_approver_roles"]):
        sub = f"u-approver-{index}"
        claims = {"roles": (role,), "qual": "Q4", "person": f"p-approver-{index}"}
        await flow.touch(sub, **claims)
        review = await flow.review_of(release["id"], sub, **claims)
        response = await flow.api.request(
            "POST",
            f"/api/v1/reviews/{review['id']}:approve",
            sub,
            claims=claims,
            json={"role": role},
        )
        assert response.status_code == 200, response.text


async def test_erasure_needs_second_person_and_is_journaled(flow: Any, ctx: AppContext) -> None:
    app = await flow.create_app("contacts")
    await flow.commit(app["id"], {"papaia-studio.yaml": STORE_MANIFEST})
    released = await flow.request_release(app["id"])
    assert released.status_code == 201, released.text
    await _approve_all(flow, released.json())

    schema = await flow.api.client.get(
        f"/internal/v1/tenants/acme/apps/{app['id']}/store-schema", headers=INTERNAL
    )
    assert schema.status_code == 200, schema.text
    assert schema.json()["tables"][0]["class"] == "personal"

    schema_name = await _store(ctx, app["id"])
    found = await flow.api.request(
        "POST",
        "/api/v1/subjects/search",
        "u-priv1",
        claims=PRIVACY,
        json={"reference": "DSR-2026-001", "identifiers": ["jane@example.test"]},
    )
    assert found.status_code == 201, found.text
    request = found.json()
    assert request["results"][0]["row_keys"] == ["r1"]
    assert "jane@example.test" not in found.text  # identifiers are not echoed

    erase = await flow.api.request(
        "POST",
        "/api/v1/subjects/erase",
        "u-priv1",
        claims=PRIVACY,
        json={"request_id": request["id"]},
    )
    assert erase.status_code == 200, erase.text
    same = await flow.api.request(
        "POST",
        f"/api/v1/subjects/requests/{request['id']}:approve-erasure",
        "u-priv1",
        claims=PRIVACY,
    )
    assert same.status_code == 403
    approved = await flow.api.request(
        "POST",
        f"/api/v1/subjects/requests/{request['id']}:approve-erasure",
        "u-priv2",
        claims=PRIVACY,
    )
    assert approved.status_code == 200, approved.text
    assert await _rows(ctx, schema_name) == ["r2"]

    # A backup restore brings the row back; re-applying the journal removes it again.
    async with ctx.db.session() as session:
        await session.execute(
            text(f'INSERT INTO "{schema_name}".people VALUES (:a, :b, :c)'),  # noqa: S608
            {"a": "r1", "b": "jane@example.test", "c": "a"},
        )
    reapplied = await flow.api.request(
        "POST", "/api/v1/subjects/journal:reapply", "u-priv1", claims=PRIVACY
    )
    assert reapplied.status_code == 200, reapplied.text
    assert reapplied.json() == {"rows_deleted": 1}


async def test_search_covers_columns_dropped_by_later_releases(flow: Any, ctx: AppContext) -> None:
    """Forward-only store migrations keep dropped columns; Art. 15 must still find them."""
    app = await flow.create_app("contacts")
    await flow.commit(app["id"], {"papaia-studio.yaml": STORE_MANIFEST})
    first = await flow.request_release(app["id"])
    assert first.status_code == 201, first.text
    await _approve_all(flow, first.json())
    without_email = STORE_MANIFEST.replace(
        "- {name: email, type: text, personal: true}", "- {name: phone, type: text, personal: true}"
    )
    await flow.commit(app["id"], {"papaia-studio.yaml": without_email})
    second = await flow.request_release(app["id"])
    assert second.status_code == 201, second.text
    await _approve_all(flow, second.json())

    await _store(ctx, app["id"])  # table still has the dropped ``email`` column
    found = await flow.api.request(
        "POST",
        "/api/v1/subjects/search",
        "u-priv1",
        claims=PRIVACY,
        json={"reference": "DSR-2026-002", "identifiers": ["max@example.test"]},
    )
    assert found.status_code == 201, found.text
    assert found.json()["results"][0]["row_keys"] == ["r2"]


async def test_subject_search_requires_role(api: Any, ctx: AppContext) -> None:
    response = await api.request(
        "POST",
        "/api/v1/subjects/search",
        "u-alice",
        json={"reference": "DSR-1", "identifiers": ["x"]},
    )
    assert response.status_code == 403
    # The refused search left nothing behind: no request, no trail entry.
    async with ctx.db.session() as session:
        types = [e.event_type async for e in ctx.trail.iter_events(session, "acme")]
        stored = (await session.execute(select(func.count()).select_from(SubjectRequest))).scalar()
    assert not [t for t in types if t.startswith("subject.")], types
    assert stored == 0


async def test_connector_audiences_are_unique_and_not_reserved(api: Any) -> None:
    admin = {"roles": ("connector_admin",)}

    async def put(name: str, audience: str) -> Any:
        return await api.create_catalog_entry(
            f"/api/v1/connectors/{name}",
            "u-cadm",
            admin,
            {
                "name": name,
                "url": "https://crm.example.test/mcp",
                "auth_mode": "gateway_sts",
                "audience": audience,
            },
        )

    for reserved in ("control-plane", "Control-Plane", "https://gateway.test", "gateway"):
        response = await put("evil", reserved)
        assert response.status_code == 422, reserved
        assert response.json()["code"] == "audience_reserved"
    assert (await put("crm", "crm")).status_code == 200
    assert (await put("crm", "crm")).status_code == 200  # idempotent update
    clash = await put("erp", "crm")
    assert clash.status_code == 422
    assert clash.json()["code"] == "audience_in_use"


async def test_tool_pins_and_drift(api: Any) -> None:
    admin = {"roles": ("connector_admin",)}
    connector = await api.create_catalog_entry(
        "/api/v1/connectors/crm",
        "u-cadm",
        admin,
        {
            "name": "crm",
            "url": "https://crm.example.test/mcp",
            "auth_mode": "gateway_sts",
            "audience": "crm",
        },
    )
    assert connector.status_code == 200, connector.text
    schema = {"type": "object", "properties": {"q": {"type": "string"}}}
    pinned = await api.pin_tools(
        "crm",
        "u-cadm",
        admin,
        [{"name": "customers", "data_class": "personal", "input_schema": schema}],
    )
    assert pinned.status_code == 200, pinned.text
    changed = {
        "type": "object",
        "properties": {"q": {"type": "string"}, "all": {"type": "boolean"}},
    }
    pin = pinned.json()[0]["schema_hash"]
    assert pin == schema_hash("customers", schema)
    report = {
        "tenant": "acme",
        "connector": "crm",
        "tool": "customers",
        "pinned_hash": pin,
        "observed_hash": schema_hash("customers", changed),
    }
    before = (await api.client.get("/internal/v1/killswitch/version", headers=INTERNAL)).json()
    observed = await api.client.post("/internal/v1/drift-reports", headers=INTERNAL, json=report)
    assert observed.status_code == 200, observed.text
    assert observed.json() == {"newly_drifted": True}
    again = await api.client.post("/internal/v1/drift-reports", headers=INTERNAL, json=report)
    assert again.json() == {"newly_drifted": False}
    after = (await api.client.get("/internal/v1/killswitch/version", headers=INTERNAL)).json()
    assert after["policy_version"] > before["policy_version"]
    # Drift reports are catalog internals (administrators and compliance readers).
    assert (await api.request("GET", "/api/v1/connectors/crm/drift", "u-alice")).status_code == 403
    drift = await api.request("GET", "/api/v1/connectors/crm/drift", "u-cadm", claims=admin)
    assert drift.json()["drifted"] == ["customers"]
    bundle = await api.client.get(
        "/internal/v1/policy-bundle", params={"tenant": "acme"}, headers=INTERNAL
    )
    assert bundle.status_code == 200, bundle.text
    tool = bundle.json()["connectors"][0]["tools"][0]
    assert tool == {
        "name": "customers",
        "data_class": "personal",
        "max_access": "read",
        "required_groups": [],
        "input_properties": ["q"],
    }


async def test_weakening_a_tool_needs_a_data_owner_and_hides_internals(api: Any) -> None:  # noqa: PLR0915
    """Class downgrade, dropped groups or broader access need four eyes (A23/RF-12)."""
    admin = {"roles": ("connector_admin",)}
    await api.create_catalog_entry(
        "/api/v1/connectors/hr",
        "u-cadm",
        admin,
        {
            "name": "hr",
            "url": "https://hr.example.test/mcp",
            "auth_mode": "gateway_sts",
            "audience": "hr",
        },
    )

    async def pin(**fields: Any) -> Any:
        tool = {"name": "staff", "data_class": "employee", "required_groups": ["hr"], **fields}
        return await api.request(
            "PUT", "/api/v1/connectors/hr/tools", "u-cadm", claims=admin, json={"tools": [tool]}
        )

    first = await api.pin_tools(
        "hr",
        "u-cadm",
        admin,
        [{"name": "staff", "data_class": "employee", "required_groups": ["hr"]}],
    )
    assert first.status_code == 200, first.text
    weakenings: tuple[dict[str, Any], ...] = (
        {"data_class": "internal"},
        {"required_groups": []},
        {"access": "write"},
    )
    for weaker in weakenings:
        response = await pin(**weaker)
        assert response.status_code == 200, response.text
        tool = response.json()[0]
        # Still in force: the original protection.
        assert (tool["data_class"], tool["required_groups"], tool["access"]) == (
            "employee",
            ["hr"],
            "read",
        )
        assert tool["pending_change"] is not None
    # Stricter changes apply immediately and clear a pending proposal.
    stricter = await pin(data_class="special")
    assert stricter.json()[0]["data_class"] == "special"
    assert stricter.json()[0]["pending_change"] is None

    await pin(data_class="internal")
    owner = {"roles": ("data_owner",)}
    # The data owner sees what changes and who proposed it, by name (F2).
    changes = await api.request("GET", "/api/v1/tool-changes", "u-owner", claims=owner)
    assert changes.status_code == 200, changes.text
    (change,) = changes.json()
    assert change["connector"] == "hr" and change["tool"] == "staff"
    assert change["current"]["data_class"] == "special"
    assert change["proposed"]["data_class"] == "internal"
    assert change["proposed"]["required_groups"] == ["hr"]
    assert change["mine"] is False
    assert "u-cadm" not in changes.text
    own = await api.request("GET", "/api/v1/tool-changes", "u-cadm", claims=admin)
    assert own.status_code == 200 and own.json()[0]["mine"] is True
    builder = await api.request("GET", "/api/v1/tool-changes", "u-alice")
    assert builder.status_code == 403
    tasks = await api.request("GET", "/api/v1/me/tasks", "u-owner", claims=owner)
    (task,) = [t for t in tasks.json()["tasks"] if t["kind"] == "tool_change"]
    assert task["href"] == "/admin/tool-changes" and task["subject"] == "hr/staff"
    path = "/api/v1/connectors/hr/tools/staff:approve-change"
    assert (await api.request("POST", path, "u-cadm", claims=admin)).status_code == 403
    same = await api.request(
        "POST", path, "u-cadm", claims={"roles": ("data_owner", "connector_admin")}
    )
    assert same.status_code == 403
    approved = await api.request("POST", path, "u-owner", claims=owner)
    assert approved.status_code == 200, approved.text
    assert approved.json()["data_class"] == "internal"
    assert (await api.request("POST", path, "u-owner", claims=owner)).status_code == 409
    after = await api.request("GET", "/api/v1/tool-changes", "u-owner", claims=owner)
    assert after.json() == []
    tasks = await api.request("GET", "/api/v1/me/tasks", "u-owner", claims=owner)
    assert [t for t in tasks.json()["tasks"] if t["kind"] == "tool_change"] == []

    # Builders see neither connector internals nor tools of groups they lack.
    listed = await api.request("GET", "/api/v1/connectors", "u-alice")
    hr = next(c for c in listed.json() if c["name"] == "hr")
    assert hr["url"] == "" and hr["audience"] == "" and hr["config"] == {}
    tools = await api.request("GET", "/api/v1/connectors/hr/tools", "u-alice")
    assert tools.json() == []
    member = await api.request(
        "GET", "/api/v1/connectors/hr/tools", "u-alice", claims={"groups": ("hr",)}
    )
    assert [t["name"] for t in member.json()] == ["staff"]


async def test_legacy_passthrough_is_refused_for_personal_tools(api: Any) -> None:
    admin = {"roles": ("connector_admin",)}
    await api.create_catalog_entry(
        "/api/v1/connectors/old",
        "u-cadm",
        admin,
        {
            "name": "old",
            "url": "https://old.example.test",
            "auth_mode": "legacy_passthrough",
            "audience": "old",
        },
    )
    response = await api.request(
        "PUT",
        "/api/v1/connectors/old/tools",
        "u-cadm",
        claims=admin,
        json={"tools": [{"name": "customers", "data_class": "personal"}]},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "legacy_passthrough_forbidden"


async def test_legacy_passthrough_is_refused_for_the_workflow_module(api: Any) -> None:
    admin = {"roles": ("connector_admin",)}
    body = {
        "name": "flow",
        "url": "https://flow.example.test/mcp/use",
        "auth_mode": "legacy_passthrough",
        "audience": "flow",
    }
    response = await api.request(
        "PUT", "/api/v1/connectors/flow", "u-cadm", claims=admin, json=body
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "connector.passthrough_to_flow_refused"
    other = await api.request(
        "PUT",
        "/api/v1/connectors/flow",
        "u-cadm",
        claims=admin,
        json=body | {"url": "https://flow.example.test/mcp/usage"},
    )
    assert other.status_code != 422, other.text


async def test_legacy_tool_inventory(api: Any) -> None:
    await api.request("GET", "/api/v1/me", "u-owner")
    created = await api.request(
        "POST",
        "/api/v1/legacy-tools",
        "u-owner",
        json={
            "name": "Budget.xlsx",
            "kind": "spreadsheet",
            "location": "share://finance/budget",
            "team": "finance",
            "accountable": "u-owner",
            "data_class": "internal",
        },
    )
    assert created.status_code == 201, created.text
    decommission = await api.request(
        "PATCH",
        f"/api/v1/legacy-tools/{created.json()['id']}",
        "u-owner",
        json={"status": "decommissioned"},
    )
    assert decommission.status_code == 422
    inventory = await api.request(
        "GET", "/api/v1/inventory", "u-inv", claims={"roles": ("inventory_admin",)}
    )
    assert any(row.get("name") == "Budget.xlsx" for row in inventory.json()), inventory.text


WRITER_MANIFEST = (
    STORE_MANIFEST.replace("contacts", "loans")
    + """\
      - name: notes
        class: internal
        columns:
          - {name: body, type: text}
"""
)


async def _written_store(ctx: AppContext, app_id: str) -> str:
    """Tables as the gateway creates them, with the person who created each row."""
    schema = store_schema_name(uuid.UUID(app_id))
    async with ctx.db.session() as session:
        await session.execute(text(f'CREATE SCHEMA "{schema}"'))
        for table, field in (("people", "email"), ("notes", "body")):
            await session.execute(
                text(f'CREATE TABLE "{schema}".{table} (id text, {field} text, _owner_sub text)')
            )
        for table, key, value, owner in (
            ("people", "p1", "Alice@Example.test", "u-alice"),
            ("people", "p2", "max@example.test", "u-alice"),
            ("people", "p3", None, "u-bob"),
            ("notes", "n1", "Order paper", "u-alice"),
            ("notes", "n2", "u-alice called", "u-bob"),
        ):
            await session.execute(
                text(f'INSERT INTO "{schema}".{table} VALUES (:k, :v, :o)'),  # noqa: S608
                {"k": key, "v": value, "o": owner},
            )
    return schema


async def test_entries_a_person_wrote_are_counted_copied_and_not_called_deleted(
    flow: Any, ctx: AppContext
) -> None:
    await flow.touch("u-priv1", **PRIVACY, name="Petra Privacy")
    app = await flow.create_app("loans")
    await flow.commit(app["id"], {"papaia-studio.yaml": WRITER_MANIFEST})
    released = await flow.request_release(app["id"])
    assert released.status_code == 201, released.text
    await _approve_all(flow, released.json())
    schema = await _written_store(ctx, app["id"])
    async with ctx.db.session() as session:
        await session.execute(
            update(PrincipalRecord)
            .where(PrincipalRecord.sub == flow.AUTHOR)
            .values(user_name="alice@example.test", display_name="Alice Author")
        )
    fresh = {**flow.author_claims(), "auth_time": int(time.time())}
    mine = await flow.api.request("GET", "/api/v1/me/data", flow.AUTHOR, claims=fresh)
    # Her address in capitals, the entry she made about somebody else, and her note.
    assert [(r["table_label"], r["rows"]) for r in mine.json()["store_rows"]] == [
        ("notes", 1),
        ("people", 2),
    ]

    async def ask(kind: str) -> dict[str, Any]:
        created = await flow.api.request(
            "POST",
            "/api/v1/me/data/requests",
            flow.AUTHOR,
            claims=fresh,
            json={"kind": kind, "note": "I leave in June"},
        )
        assert created.status_code == 201, created.text
        found = await flow.api.request(
            "GET",
            f"/api/v1/subjects/requests/{created.json()['id']}",
            "u-priv1",
            claims=PRIVACY,
        )
        return dict(found.json())

    copy = await ask("access")
    assert (copy["person_name"], copy["note"]) == ("Alice Author", "I leave in June")
    listed = await flow.api.request("GET", "/api/v1/subjects/requests", "u-priv1", claims=PRIVACY)
    (summary,) = listed.json()
    assert sorted((m["table"], m["rows"], m["written"]) for m in summary["matches"]) == [
        ("notes", 1, True),
        ("people", 1, False),
        ("people", 1, True),
    ]

    async def act(request_id: str, action: str, sub: str = "u-priv1") -> Any:
        claims = {**PRIVACY, "auth_time": int(time.time())}
        done = await flow.api.request(
            "POST", f"/api/v1/subjects/requests/{request_id}:{action}", sub, claims=claims
        )
        assert done.status_code == 200, done.text
        return done.json()

    await act(copy["id"], "approve-export")
    exported = await flow.api.request(
        "GET",
        f"/api/v1/subjects/requests/{copy['id']}/export",
        "u-priv1",
        claims={**PRIVACY, "auth_time": int(time.time())},
    )
    tables = [(t["table"], len(t["rows"])) for t in exported.json()]
    assert sorted(tables) == [
        ("apps_responsible_for", 1),
        ("notes", 1),
        ("people", 1),
        ("people", 1),
        ("profile", 1),
    ]
    (profile,) = [t["rows"][0] for t in exported.json() if t["table"] == "profile"]
    assert profile["display_name"] == "Alice Author"

    erasure = await ask("erasure")
    await act(erasure["id"], "approve-erasure")
    done = await flow.api.request(
        "GET", f"/api/v1/subjects/requests/{erasure['id']}", "u-priv2", claims=PRIVACY
    )
    assert done.json()["completed_at"] is not None
    assert done.json()["approved_by_name"] == "Petra Privacy"
    # What names her is gone; what she only wrote is the app's record and stays, as the page says.
    assert await _rows(ctx, schema) == ["p2", "p3"]
    async with ctx.db.session() as session:
        left = await session.execute(text(f'SELECT id FROM "{schema}".notes ORDER BY id'))  # noqa: S608
        assert list(left.scalars()) == ["n1", "n2"]
        (event,) = [
            e
            async for e in ctx.trail.iter_events(session, "acme")
            if e.event_type == "subject.erased"
        ]
    assert (event.body["data"]["rows"], event.body["data"]["tables"]) == (1, 1)


async def test_entries_assigned_to_a_person_are_found_and_copied_without_other_names(
    flow: Any, ctx: AppContext
) -> None:
    """ADR-0104: now, before, and what they confirmed; an erasure leaves the app's records."""
    await flow.touch("u-priv1", **PRIVACY, name="Petra Privacy")
    app = await flow.create_app("loans")
    await flow.commit(app["id"], {"papaia-studio.yaml": WRITER_MANIFEST})
    released = await flow.request_release(app["id"])
    await _approve_all(flow, released.json())
    schema = store_schema_name(uuid.UUID(app["id"]))
    at = "2027-01-04T07:00:00+00:00"
    given = {"kind": "assigned", "at": at, "by": "u-dora", "to": flow.AUTHOR}
    done = {"kind": "confirmed", "at": at, "by": flow.AUTHOR, "columns": ["body"]}
    other = {"kind": "assigned", "at": at, "by": "u-dora", "to": "u-bob"}
    async with ctx.db.session() as session:
        await session.execute(text(f'CREATE SCHEMA "{schema}"'))
        await session.execute(
            text(
                f'CREATE TABLE "{schema}".notes (id text, body text, _owner_sub text, '
                "_assignee_sub text, _trail jsonb)"
            )
        )
        for key, assignee, trail in (
            ("now", flow.AUTHOR, [given, done]),
            ("before", "u-bob", [given, other]),
            ("others", "u-bob", [other]),
            ("nobody", None, None),
        ):
            await session.execute(
                text(
                    f'INSERT INTO "{schema}".notes VALUES '  # noqa: S608 - test
                    "(:k, 'Order', 'u-dora', :a, CAST(:t AS jsonb))"
                ),
                {"k": key, "a": assignee, "t": None if trail is None else json.dumps(trail)},
            )
    claims = {**PRIVACY, "auth_time": int(time.time())}

    found = await flow.api.request(
        "POST",
        "/api/v1/subjects/search",
        "u-priv1",
        claims=claims,
        json={"reference": "DSR-2027-001", "identifiers": [flow.AUTHOR]},
    )
    assert found.status_code == 201, found.text
    copy = found.json()
    (match,) = [r for r in copy["results"] if r["table"] == "notes"]
    assert (sorted(match["row_keys"]), match["written"]) == (["before", "now"], True)
    await flow.touch("u-priv2", **PRIVACY)
    approved = await flow.api.request(
        "POST", f"/api/v1/subjects/requests/{copy['id']}:approve-export", "u-priv2", claims=claims
    )
    assert approved.status_code == 200, approved.text
    exported = await flow.api.request(
        "GET", f"/api/v1/subjects/requests/{copy['id']}/export", "u-priv1", claims=claims
    )
    (table,) = [t for t in exported.json() if t["table"] == "notes"]
    # Who had the entry earlier reads what they did, not what it says today.
    assert {r["id"]: r.get("body") for r in table["rows"]} == {"now": "Order", "before": None}
    rows = {r["id"]: r["assignment"] for r in table["rows"]}
    mine = {"step": "assigned", "at": at, "by_you": False, "to_you": True}
    assert rows == {
        "now": {
            "assigned_to_you": True,
            "steps": [mine, {"step": "confirmed", "at": at, "by_you": True, "to_you": False}],
        },
        "before": {"assigned_to_you": False, "steps": [mine]},
    }
    assert "u-dora" not in exported.text
    assert "u-bob" not in exported.text
