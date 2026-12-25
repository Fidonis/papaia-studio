"""``GET /internal/v1/assistant/apps``: apps offered to assistants (ADR-0072)."""

from __future__ import annotations

from typing import Any

import yaml
from sqlalchemy import update

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import PrincipalRecord
from papaia_studio_core.manifest import person_ref

TEAM = "controlling"
READER = {"roles": ("team_reviewer",), "qual": "Q4", "person": "p-carol"}


def manifest_yaml(slug: str, *, assistant: bool = False) -> str:
    """A team-reach app reading the ``open-orders`` view, optionally offering one query."""
    manifest: dict[str, Any] = {
        "apiVersion": "papaia-studio/v1",
        "kind": "App",
        "metadata": {"slug": slug, "name": slug.title(), "team": TEAM, "purpose": "KPIs"},
        "spec": {
            "runtime": "static",
            "entry": "index.html",
            "visibility": {"reach": "team", "groups": [TEAM]},
            "permissions": [{"kind": "view", "view": "open-orders"}],
        },
    }
    if not assistant:
        return yaml.safe_dump(manifest, sort_keys=False)
    manifest["spec"]["assistant"] = {
        "queries": [
            {
                "name": "open_orders",
                "title": {"de": "Offene Aufträge", "en": "Open orders"},
                "examples": {"de": ["Welche Aufträge sind offen?"]},
                "source": {"view": "open-orders"},
                "columns": ["id", "amount"],
                "max_rows": 10,
            }
        ]
    }
    return yaml.safe_dump(manifest, sort_keys=False)


async def _listing(flow: Any, sub: str, groups: tuple[str, ...]) -> Any:
    response = await flow.api.client.get(
        "/internal/v1/assistant/apps",
        params={"tenant": "acme"},
        headers={"Authorization": "Bearer " + "i" * 40, **flow.api.as_(sub, groups=groups)},
    )
    assert response.status_code == 200, response.text
    return response.json()["apps"]


async def _released(flow: Any, slug: str, manifest: str) -> tuple[str, dict[str, Any]]:
    app = await flow.create_app(slug)
    await flow.set_owners(app["id"])
    await flow.commit(app["id"], {"papaia-studio.yaml": manifest})
    response = await flow.request_release(app["id"])
    assert response.status_code == 201, response.text
    return str(app["id"]), dict(response.json())


async def _approve(flow: Any, release_id: str) -> None:
    await flow.touch(flow.REVIEWER, **READER)
    review = await flow.review_of(release_id, **READER)
    approved = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:approve",
        flow.REVIEWER,
        claims=READER,
        json={"role": "team_reviewer"},
    )
    assert approved.status_code == 200, approved.text


async def test_only_reviewed_releases_with_approved_queries_are_listed(flow: Any) -> None:
    await flow.register_view()
    _, release = await _released(flow, "orders-bot", manifest_yaml("orders-bot", assistant=True))
    assert release["status"] == "pending_review", release
    assert release["tier"] == "T", release
    # Not reviewed yet: nothing is offered.
    assert await _listing(flow, "u-reader", (TEAM,)) == []
    await _approve(flow, release["id"])
    apps = await _listing(flow, "u-reader", (TEAM,))
    assert [a["slug"] for a in apps] == ["orders-bot"]
    assert apps[0]["queries"] == ["open_orders"]
    assert apps[0]["features"] == []
    assert apps[0]["release_id"] == release["id"]


async def test_apps_without_queries_or_beyond_reach_are_not_listed(flow: Any) -> None:
    await flow.register_view()
    _, plain = await _released(flow, "kpi-board", manifest_yaml("kpi-board"))
    await _approve(flow, plain["id"])
    _, exposed = await _released(flow, "orders-bot", manifest_yaml("orders-bot", assistant=True))
    await _approve(flow, exposed["id"])
    assert [a["slug"] for a in await _listing(flow, "u-reader", (TEAM,))] == ["orders-bot"]
    # A person outside the team never sees the app, also not through an assistant.
    assert await _listing(flow, "u-outsider", ("sales",)) == []


async def test_listing_needs_the_internal_secret_and_a_principal(flow: Any) -> None:
    bare = await flow.api.client.get("/internal/v1/assistant/apps", params={"tenant": "acme"})
    assert bare.status_code in {401, 403}
    no_principal = await flow.api.client.get(
        "/internal/v1/assistant/apps",
        params={"tenant": "acme"},
        headers={"Authorization": "Bearer " + "i" * 40},
    )
    assert no_principal.status_code in {401, 403}


def test_assistant_scopes_are_not_lines_of_the_frame_bar() -> None:
    from papaia_studio_control_plane.services.access import ScopeVerdict  # noqa: PLC0415
    from papaia_studio_control_plane.services.runner import data_access_items  # noqa: PLC0415
    from papaia_studio_core.classes import DataClass  # noqa: PLC0415
    from papaia_studio_core.decision import Decision  # noqa: PLC0415
    from papaia_studio_core.scopes import Scope  # noqa: PLC0415

    verdicts = [
        ScopeVerdict(Scope.view("open-orders"), DataClass.INTERNAL, Decision.permit(), "granted"),
        ScopeVerdict(
            Scope.assistant("open_orders"), DataClass.INTERNAL, Decision.permit(), "granted"
        ),
    ]
    assert [i["kind"] for i in data_access_items(verdicts)] == ["view"]


# ------------------------------------------------- group rooms: members (ADR-0072)


async def _members(flow: Any, sub: str, groups: tuple[str, ...], body: dict[str, Any]) -> Any:
    return await flow.api.client.post(
        "/internal/v1/assistant/members",
        params={"tenant": "acme"},
        json=body,
        headers={
            "Authorization": "Bearer " + "i" * 40,
            **flow.api.as_(sub, groups=groups, person=f"p-{sub}"),
        },
    )


async def test_members_report_who_may_open_the_app_without_unknown_people(flow: Any) -> None:
    await flow.register_view()
    app_id, release = await _released(
        flow, "orders-bot", manifest_yaml("orders-bot", assistant=True)
    )
    await _approve(flow, release["id"])
    await flow.touch("u-dora", groups=(TEAM,), person="p-dora")
    await flow.touch("u-out", groups=("sales",), person="p-out")
    # The signed participant list names subjects (S-20); the lookup takes them as they are.
    response = await _members(
        flow, "u-reader", (TEAM,), {"app_id": app_id, "subs": ["u-dora", "u-out", "u-ghost"]}
    )
    assert response.status_code == 200, response.text
    members = {m["sub"]: m for m in response.json()["members"]}
    assert set(members) == {"u-dora", "u-out"}  # an unknown account is simply absent
    assert members["u-dora"]["may_open"] is True
    assert members["u-dora"]["groups"] == [TEAM]
    assert members["u-dora"]["person_id"] == "p-dora"
    assert members["u-out"]["may_open"] is False
    by_person = await _members(
        flow, "u-reader", (TEAM,), {"app_id": app_id, "person_ids": ["p-dora"]}
    )
    assert by_person.status_code == 422  # the member list is keyed by subject only


async def test_members_need_a_caller_who_may_open_the_app(flow: Any) -> None:
    await flow.register_view()
    app_id, release = await _released(
        flow, "orders-bot", manifest_yaml("orders-bot", assistant=True)
    )
    await _approve(flow, release["id"])
    outsider = await _members(flow, "u-out", ("sales",), {"app_id": app_id, "subs": ["u-x"]})
    assert outsider.status_code == 404
    too_many = await _members(
        flow,
        "u-reader",
        (TEAM,),
        {"app_id": app_id, "subs": [f"u-{i}" for i in range(101)]},
    )
    assert too_many.status_code == 422


# ------------------------------------------- people entries are assigned to (ADR-0104)


async def _people(flow: Any, sub: str, groups: tuple[str, ...], body: dict[str, Any]) -> Any:
    return await flow.api.client.post(
        "/internal/v1/apps/people",
        params={"tenant": "acme"},
        json=body,
        headers={
            "Authorization": "Bearer " + "i" * 40,
            **flow.api.as_(sub, groups=groups, person=f"p-{sub}"),
        },
    )


def _assigning_manifest(group: str) -> str:
    """An app whose entries ``group`` may assign."""
    manifest = yaml.safe_load(manifest_yaml("orders-app"))
    manifest["metadata"]["retention_days"] = 90
    manifest["spec"]["permissions"].append({"kind": "store", "tables": ["orders"]})
    manifest["spec"]["store"] = {
        "tables": [
            {
                "name": "orders",
                "columns": [{"name": "done_at", "type": "datetime"}],
                "assignment": {"confirm": ["done_at"]},
                "grants": [
                    {"who": {"kind": "owner"}, "read": True},
                    {"who": {"kind": "group", "id": group}, "read": True, "assign": True},
                ],
            }
        ]
    }
    return yaml.safe_dump(manifest, sort_keys=False)


async def test_people_are_those_of_the_directory_who_may_open_the_app(
    flow: Any, ctx: AppContext
) -> None:
    await flow.register_view()
    app_id, release = await _released(flow, "orders-app", _assigning_manifest(TEAM))
    await _approve(flow, release["id"])
    await flow.touch("u-dora", groups=(TEAM,), name="Dora Driver")
    await flow.touch("u-left", groups=(TEAM,), name="Lena Left")
    await flow.touch("u-shared", groups=(TEAM,), name="Shared Tablet")
    await flow.touch("u-out", groups=("sales",), name="Otto Outside")
    async with ctx.db.session() as session:
        for sub, change in (
            ("u-left", {"active": False}),
            ("u-shared", {"account_type": "shared"}),
        ):
            await session.execute(
                update(PrincipalRecord).where(PrincipalRecord.sub == sub).values(**change)
            )

    async def names(body: dict[str, Any]) -> list[str]:
        answer = await _people(flow, "u-reader", (TEAM,), {"app_id": app_id, **body})
        assert answer.status_code == 200, answer.text
        assert answer.json()["more"] is False
        return [p["name"] for p in answer.json()["people"]]

    listed = await names({})
    assert "Dora Driver" in listed
    assert not {"Lena Left", "Shared Tablet", "Otto Outside"} & set(listed)
    assert await names({"search": "dor"}) == ["Dora Driver"]
    assert await names({"search": "%"}) == []
    assert await names({"ref": person_ref("acme", app_id, "u-dora")}) == ["Dora Driver"]
    assert await names({"ref": person_ref("acme", app_id, "u-left")}) == []
    assert await names({"ref": person_ref("acme", app_id, "u-out")}) == []
    # the name of somebody who left stays readable where they are named
    assert await names({"subs": ["u-left", "u-ghost"]}) == ["Lena Left"]
    outsider = await _people(flow, "u-out", ("sales",), {"app_id": app_id})
    assert outsider.status_code == 404


async def test_only_who_may_assign_reads_the_directory(flow: Any) -> None:
    """The control plane checks the right itself and does not rely on the gateway."""
    await flow.register_view()
    app_id, release = await _released(flow, "orders-app", _assigning_manifest("dispatch"))
    await _approve(flow, release["id"])
    await flow.touch("u-dora", groups=(TEAM,), name="Dora Driver")
    for body in ({}, {"subs": ["u-dora"]}, {"ref": person_ref("acme", app_id, "u-dora")}):
        driver = await _people(flow, "u-reader", (TEAM,), {"app_id": app_id, **body})
        assert driver.status_code == 403, driver.text
        assert "Dora" not in driver.text
        dispatcher = await _people(flow, "u-reader", (TEAM, "dispatch"), {"app_id": app_id, **body})
        assert [p["name"] for p in dispatcher.json()["people"] if p["sub"] == "u-dora"]
