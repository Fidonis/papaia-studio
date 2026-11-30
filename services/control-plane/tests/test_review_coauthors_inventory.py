"""Review with co-authors, the deputy rule and the inventory (S-14, GV-16..GV-18, E-18).

* Co-authors are invited by an owner ("Mitautor einladen"); every later commit
  names them, so with four eyes on they cannot review the version, with four
  eyes off a co-author holding the reviewer role may approve and the trail
  carries ``selbstfreigabe: true``.
* Submitting an app that writes, sends or deletes needs a deputy who is an
  active person other than the owner (``deputy_required``, STUDIO-DEPUTY-001).
* ``GET /internal/v1/tenants/{tenant}/inventory`` serves ``papaia.inventory/1``
  for the manager; the governance export lists the app as well.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import select, update

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import PrincipalRecord, TrailEvent
from papaia_studio_core.inventory import validate_inventory
from papaia_studio_core.messages import message

REVIEWER_ROLES = {"roles": ("team_reviewer",), "qual": "Q4"}
CO_AUTHOR = "u-dave"
#: The internal secret of the test settings (``conftest.INTERNAL_SECRET``).
GATEWAY = {"Authorization": "Bearer " + "i" * 40}
DEPUTY_TEXT = (
    "Eine Vertretung fehlt. Apps und Abläufe, die schreiben, senden oder löschen, brauchen "
    "eine Vertretung, die bei Ihrer Abwesenheit verantwortlich ist; ohne sie kann nicht "
    "eingereicht werden. Tragen Sie unter „Verantwortung“ eine aktive Person ein, die nicht "
    "Sie selbst sind."
)


def manifest_yaml(slug: str, *, reach: str = "team", permissions: Any = None) -> str:
    """Team-reach manifest (the shape of ``conftest.manifest_yaml``)."""
    visibility: dict[str, Any] = {"reach": reach}
    if reach == "team":
        visibility["groups"] = ["controlling"]
    return yaml.safe_dump(
        {
            "apiVersion": "papaia-studio/v1",
            "kind": "App",
            "metadata": {"slug": slug, "name": slug.title(), "team": "controlling", "purpose": "x"},
            "spec": {
                "runtime": "static",
                "entry": "index.html",
                "visibility": visibility,
                "permissions": permissions or [{"kind": "view", "view": "open-orders"}],
            },
        },
        sort_keys=False,
    )


def _four_eyes(ctx: AppContext, tmp_path: Path, value: str) -> None:
    path = tmp_path / "services.json"
    path.write_text(
        json.dumps(
            {
                "format": "papaia.platform-services/1",
                "generated_at": "2026-11-22T10:00:00Z",
                "services": [],
                "approvals": {"four_eyes": value},
            }
        ),
        encoding="utf-8",
    )
    ctx.settings = ctx.settings.model_copy(update={"platform_services_file": path})


async def _events(ctx: AppContext, event_type: str) -> list[TrailEvent]:
    async with ctx.db.session() as session:
        rows = await session.execute(
            select(TrailEvent).where(TrailEvent.event_type == event_type).order_by(TrailEvent.seq)
        )
        return list(rows.scalars())


async def _invite(flow: Any, app_id: str, sub: str, **body: Any) -> Any:
    return await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/co-authors",
        flow.AUTHOR,
        claims=flow.author_claims(),
        json={"sub": sub, **body},
    )


async def _app_with_co_author_in_review(flow: Any) -> dict[str, Any]:
    """Alice invites Dave, then commits and requests a team release; returns the review."""
    await flow.register_view()
    app = await flow.create_app()
    await flow.set_owners(app["id"])
    await flow.touch(CO_AUTHOR, **flow.author_claims(CO_AUTHOR))
    invited = await _invite(flow, app["id"], CO_AUTHOR)
    assert invited.status_code == 201, invited.text
    await flow.commit(app["id"], {"papaia-studio.yaml": manifest_yaml("kpi-board")})
    requested = await flow.request_release(app["id"])
    assert requested.status_code == 201, requested.text
    return dict(await flow.review_of(requested.json()["id"]))


async def _approve(flow: Any, review_id: str, sub: str) -> Any:
    return await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review_id}:approve",
        sub,
        claims={**flow.author_claims(sub), **REVIEWER_ROLES},
        json={"role": "team_reviewer"},
    )


# -- self-approval and co-authors ------------------------------------------------------


@pytest.mark.parametrize("who", ["author", "co_author"])
async def test_four_eyes_on_refuses_self_approval(
    flow: Any, ctx: AppContext, tmp_path: Path, who: str
) -> None:
    _four_eyes(ctx, tmp_path, "on")
    review = await _app_with_co_author_in_review(flow)
    sub = flow.AUTHOR if who == "author" else CO_AUTHOR
    response = await _approve(flow, review["id"], sub)
    assert response.status_code == 403, response.text
    assert response.json()["error_code"] == "STUDIO-REVIEW-001"
    assert not await _events(ctx, "review.approved")
    (denied,) = await _events(ctx, "review.sod_denied")
    assert denied.body["data"]["four_eyes"] == "on"


@pytest.mark.parametrize("who", ["author", "co_author"])
async def test_four_eyes_off_allows_and_flags_self_approval(
    flow: Any, ctx: AppContext, tmp_path: Path, who: str
) -> None:
    _four_eyes(ctx, tmp_path, "off")
    review = await _app_with_co_author_in_review(flow)
    sub = flow.AUTHOR if who == "author" else CO_AUTHOR
    response = await _approve(flow, review["id"], sub)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "approved"
    (event,) = await _events(ctx, "review.approved")
    assert event.body["data"]["selbstfreigabe"] is True


async def test_co_authors_are_listed_and_audited(flow: Any, ctx: AppContext) -> None:
    app = await flow.create_app()
    await flow.touch(CO_AUTHOR, **flow.author_claims(CO_AUTHOR))
    invited = await _invite(flow, app["id"], CO_AUTHOR)
    assert invited.status_code == 201, invited.text
    assert invited.json()["sub"] == CO_AUTHOR
    listed = await flow.api.request(
        "GET", f"/api/v1/apps/{app['id']}/co-authors", flow.AUTHOR, claims=flow.author_claims()
    )
    assert [c["sub"] for c in listed.json()] == [CO_AUTHOR]
    again = await _invite(flow, app["id"], CO_AUTHOR)
    assert again.status_code == 409, again.text
    (added,) = await _events(ctx, "app.co_author_added")
    # The trail carries a pseudonym, never the subject.
    assert CO_AUTHOR not in json.dumps(added.body)
    removed = await flow.api.request(
        "DELETE",
        f"/api/v1/apps/{app['id']}/co-authors/{CO_AUTHOR}",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )
    assert removed.status_code == 204, removed.text
    assert await _events(ctx, "app.co_author_removed")
    listed = await flow.api.request(
        "GET", f"/api/v1/apps/{app['id']}/co-authors", flow.AUTHOR, claims=flow.author_claims()
    )
    assert listed.json() == []


async def test_co_author_invitation_is_validated(flow: Any) -> None:
    app = await flow.create_app()
    unknown = await _invite(flow, app["id"], "u-nobody")
    assert unknown.status_code == 422
    assert unknown.json()["code"] == "co_author_unknown"
    myself = await _invite(flow, app["id"], flow.AUTHOR)
    assert myself.status_code == 422
    assert myself.json()["code"] == "co_author_is_owner"
    extra = await _invite(flow, app["id"], CO_AUTHOR, role="admin")
    assert extra.status_code == 422
    blank = await _invite(flow, app["id"], " " * 3)
    assert blank.status_code == 422
    await flow.touch("u-mallory", **flow.author_claims("u-mallory"))
    stranger = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app['id']}/co-authors",
        "u-mallory",
        claims=flow.author_claims("u-mallory"),
        json={"sub": "u-mallory"},
    )
    # Apps of others are invisible, not forbidden (no enumeration).
    assert stranger.status_code == 404


# -- deputy rule (GV-18) -----------------------------------------------------------------


async def _writing_app(flow: Any) -> dict[str, Any]:
    admin = {"roles": ("connector_admin",)}
    await flow.touch("u-cadm", **admin)
    created = await flow.api.create_catalog_entry(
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
    assert created.status_code == 200, created.text
    pinned = await flow.api.pin_tools(
        "crm",
        "u-cadm",
        admin,
        [{"name": "update_order", "data_class": "internal", "access": "write"}],
    )
    assert pinned.status_code == 200, pinned.text
    app = await flow.create_app("orders")
    manifest = manifest_yaml(
        "orders",
        reach="private",
        permissions=[
            {"kind": "tool", "connector": "crm", "tools": ["update_order"], "access": "write"}
        ],
    )
    await flow.commit(app["id"], {"papaia-studio.yaml": manifest})
    return dict(app)


def _assert_deputy_required(response: Any) -> None:
    assert response.status_code == 422, response.text
    body = response.json()
    assert body["code"] == "deputy_required"
    assert body["error_code"] == "STUDIO-DEPUTY-001"
    assert body["message_key"] == "release.deputy_required"
    # The German wording is the specification's, character for character (GV-18).
    assert message(body["message_key"], "de") == DEPUTY_TEXT


async def test_writing_app_without_deputy_is_refused(flow: Any, ctx: AppContext) -> None:
    app = await _writing_app(flow)
    _assert_deputy_required(await flow.request_release(app["id"]))
    (blocked,) = await _events(ctx, "release.deputy_missing")
    assert blocked.body["subject"]["app_id"] == app["id"]


async def test_deputy_must_be_active(flow: Any, ctx: AppContext) -> None:
    app = await _writing_app(flow)
    await flow.set_owners(app["id"])
    async with ctx.db.session() as session:
        await session.execute(
            update(PrincipalRecord).where(PrincipalRecord.sub == flow.DEPUTY).values(active=False)
        )
    _assert_deputy_required(await flow.request_release(app["id"]))


async def test_writing_app_with_deputy_is_submitted(flow: Any) -> None:
    app = await _writing_app(flow)
    await flow.set_owners(app["id"])
    response = await flow.request_release(app["id"])
    assert response.status_code == 201, response.text


async def test_reading_private_app_needs_no_deputy(flow: Any) -> None:
    await flow.register_view()
    app = await flow.create_app("reader")
    await flow.commit(app["id"], {"papaia-studio.yaml": manifest_yaml("reader", reach="private")})
    response = await flow.request_release(app["id"])
    assert response.status_code == 201, response.text


# -- inventory -----------------------------------------------------------------------------


async def test_inventory_lists_the_app(flow: Any, ctx: AppContext) -> None:
    app = await _writing_app(flow)
    await flow.set_owners(app["id"])
    response = await flow.request_release(app["id"])
    assert response.status_code == 201, response.text
    served = await flow.api.request("GET", "/internal/v1/tenants/acme/inventory", headers=GATEWAY)
    assert served.status_code == 200, served.text
    document = served.json()
    validate_inventory(document)
    (item,) = document["items"]
    assert item["id"] == f"studio:app:{app['id']}"
    assert item["kind"] == "app"
    assert item["module"] == "studio"
    assert item["owner_sub"] == flow.AUTHOR
    assert item["deputy_sub"] == flow.DEPUTY
    assert item["catalog_entries"] == [
        {"catalog_id": "crm", "operations": ["update_order"], "effect": "write"}
    ]
    assert "deputy_missing" not in item["flags"]
    # The export of the governance pages lists the app as well.
    auditor = {"roles": ("auditor",)}
    export = await flow.api.request(
        "GET", "/api/v1/exports/inventory?format=json", "u-aud", claims=auditor
    )
    assert export.status_code == 200, export.text
    assert [r["id"] for r in export.json() if r["kind"] == "app"] == [app["id"]]


async def test_inventory_flags_a_missing_deputy_and_needs_the_gateway(flow: Any) -> None:
    app = await flow.create_app()
    served = await flow.api.request("GET", "/internal/v1/tenants/acme/inventory", headers=GATEWAY)
    assert served.status_code == 200, served.text
    (item,) = served.json()["items"]
    assert item["id"] == f"studio:app:{app['id']}"
    assert item["state"] == "entwurf"
    assert "deputy_missing" in item["flags"]
    anonymous = await flow.api.request("GET", "/internal/v1/tenants/acme/inventory")
    assert anonymous.status_code in {401, 403}
    person = await flow.api.request(
        "GET", "/internal/v1/tenants/acme/inventory", flow.AUTHOR, claims=flow.author_claims()
    )
    assert person.status_code in {401, 403}
