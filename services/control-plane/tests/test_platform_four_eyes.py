"""Studio follows the platform four-eyes setting (E-18, Ä-52, Ä-56, S-14 Nr. 1-3).

The only setting is ``approvals.four_eyes`` in the platform catalogue; profile
``kritis`` is always on, and a missing or unreadable catalogue counts as on.

* On: separation of duties is unchanged (requester, authors, linked accounts,
  roles delegated by an involved person) and a self-review is answered with
  ``STUDIO-REVIEW-001``, which names the missing second person. A connection
  needs a second person.
* Off: the author holding the reviewer role approves alone, an administrator
  approves her own connection and her own other configuration; each is
  flagged ``selbstfreigabe: true``.
* Lifting a kill switch follows the setting too (Fidonis/papaia#808); the
  other approvals are covered in ``test_four_eyes_single_switch.py``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import select

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import TrailEvent
from papaia_studio_core.security_profile import SecurityProfile

REVIEWER_ROLES = {"roles": ("team_reviewer",), "qual": "Q4"}
KILL = {"roles": ("killswitch",)}
DANA = {"roles": ("connector_admin", "platform_admin")}
CONNECTOR: dict[str, Any] = {
    "name": "crm",
    "url": "https://crm.example.test/mcp",
    "auth_mode": "token_exchange",
    "audience": "crm",
    "token_exchange": {
        "kind": "rfc8693",
        "token_endpoint": "https://idp.example.test/token",
        "client_id": "papaia-studio",
        "client_secret_ref": "env:PAPAIA_STUDIO_SECRET_CRM",
    },
}


def _manifest() -> str:
    """Team-reach app reading the ``open-orders`` view (as the shared flow helper builds it)."""
    return yaml.safe_dump(
        {
            "apiVersion": "papaia-studio/v1",
            "kind": "App",
            "metadata": {
                "slug": "kpi-board",
                "name": "KPI",
                "team": "controlling",
                "purpose": "KPIs",
            },
            "spec": {
                "runtime": "static",
                "entry": "index.html",
                "visibility": {"reach": "team", "groups": ["controlling"]},
                "permissions": [{"kind": "view", "view": "open-orders"}],
            },
        },
        sort_keys=False,
    )


def _catalogue(ctx: AppContext, tmp_path: Path, value: str | None, **extra: Any) -> None:
    document: dict[str, Any] = {
        "format": "papaia.platform-services/1",
        "generated_at": "2026-11-22T10:00:00Z",
        "services": [],
        **extra,
    }
    if value is not None:
        document["approvals"] = {"four_eyes": value}
    path = tmp_path / "services.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    ctx.settings = ctx.settings.model_copy(update={"platform_services_file": path})


async def _events(ctx: AppContext, event_type: str) -> list[TrailEvent]:
    async with ctx.db.session() as session:
        rows = await session.execute(
            select(TrailEvent).where(TrailEvent.event_type == event_type).order_by(TrailEvent.seq)
        )
        return list(rows.scalars())


async def _approve(flow: Any, review_id: str, sub: str, claims: dict[str, Any]) -> Any:
    return await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review_id}:approve",
        sub,
        claims=claims,
        json={"role": "team_reviewer"},
    )


def _assert_self_review_refused(response: Any) -> None:
    assert response.status_code == 403, response.text
    body = response.json()
    assert body["reason_code"] == "separation_of_duties"
    assert body["error_code"] == "STUDIO-REVIEW-001"
    assert body["kit_code"] == "PK-REVIEW-SELF"
    assert body["message_key"] == "review.self"
    assert "second person" in body["message"]


# -- reviews --------------------------------------------------------------------------


async def test_on_refuses_the_author(flow: Any, ctx: AppContext, tmp_path: Path) -> None:
    _catalogue(ctx, tmp_path, "on")
    _, release = await flow.shared_app_in_review()
    review = await flow.review_of(release["id"])
    author = {**flow.author_claims(), **REVIEWER_ROLES}
    _assert_self_review_refused(await _approve(flow, review["id"], flow.AUTHOR, author))
    assert await _events(ctx, "review.sod_denied")
    assert not await _events(ctx, "review.approved")


async def test_on_refuses_a_second_account_of_the_author(
    flow: Any, ctx: AppContext, tmp_path: Path
) -> None:
    _catalogue(ctx, tmp_path, "on")
    _, release = await flow.shared_app_in_review()
    review = await flow.review_of(release["id"])
    linked = {**REVIEWER_ROLES, "person": f"p-{flow.AUTHOR}"}
    await flow.touch("u-alice-admin", **linked)
    _assert_self_review_refused(await _approve(flow, review["id"], "u-alice-admin", linked))


async def test_on_refuses_a_co_author(flow: Any, ctx: AppContext, tmp_path: Path) -> None:
    """Bob, the deputy, wrote one commit of the version Alice requests: he cannot review it."""
    _catalogue(ctx, tmp_path, "on")
    await flow.register_view()
    app = await flow.create_app()
    await flow.set_owners(app["id"])
    await flow.commit(app["id"], {"papaia-studio.yaml": _manifest()})
    await flow.commit(app["id"], {"index.html": "<p>Hello</p>"}, sub=flow.DEPUTY)
    requested = await flow.request_release(app["id"])
    assert requested.status_code == 201, requested.text
    review = await flow.review_of(requested.json()["id"])
    deputy = {**flow.author_claims(flow.DEPUTY), **REVIEWER_ROLES}
    _assert_self_review_refused(await _approve(flow, review["id"], flow.DEPUTY, deputy))


async def test_on_refuses_a_role_delegated_by_the_author(
    flow: Any, ctx: AppContext, tmp_path: Path
) -> None:
    _catalogue(ctx, tmp_path, "on")
    _, release = await flow.shared_app_in_review()
    review = await flow.review_of(release["id"])
    author = {**flow.author_claims(), **REVIEWER_ROLES}
    colleague = {"groups": ("sales",), "qual": "Q4", "person": "p-frank"}
    await flow.touch("u-frank", **colleague)
    delegated = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:delegate",
        flow.AUTHOR,
        claims=author,
        json={"role": "team_reviewer", "to": "u-frank"},
    )
    assert delegated.status_code == 200, delegated.text
    _assert_self_review_refused(await _approve(flow, review["id"], "u-frank", colleague))


async def test_off_lets_the_author_with_reviewer_role_approve_and_flags_it(
    flow: Any, ctx: AppContext, tmp_path: Path
) -> None:
    _catalogue(ctx, tmp_path, "off")
    _, release = await flow.shared_app_in_review()
    review = await flow.review_of(release["id"])
    author = {**flow.author_claims(), **REVIEWER_ROLES}
    response = await _approve(flow, review["id"], flow.AUTHOR, author)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "approved"
    (event,) = await _events(ctx, "review.approved")
    assert event.body["data"]["selbstfreigabe"] is True
    assert not await _events(ctx, "review.sod_denied")


async def test_off_keeps_the_reviewer_role_check(
    flow: Any, ctx: AppContext, tmp_path: Path
) -> None:
    """Off waives the person rule only: an author without the reviewer role still cannot."""
    _catalogue(ctx, tmp_path, "off")
    _, release = await flow.shared_app_in_review()
    review = await flow.review_of(release["id"])
    response = await _approve(flow, review["id"], flow.AUTHOR, flow.author_claims())
    assert response.status_code == 403, response.text
    assert response.json()["code"] == "role_required"


async def test_off_does_not_flag_an_independent_reviewer(
    flow: Any, ctx: AppContext, tmp_path: Path
) -> None:
    _catalogue(ctx, tmp_path, "off")
    _, release = await flow.shared_app_in_review()
    review = await flow.review_of(release["id"])
    deputy = {**flow.author_claims(flow.DEPUTY), **REVIEWER_ROLES}
    response = await _approve(flow, review["id"], flow.DEPUTY, deputy)
    assert response.status_code == 200, response.text
    (event,) = await _events(ctx, "review.approved")
    assert "selbstfreigabe" not in event.body["data"]


@pytest.mark.parametrize("how", ["studio", "catalog"])
async def test_kritis_refuses_self_review_even_with_off(
    flow: Any, ctx: AppContext, tmp_path: Path, how: str
) -> None:
    if how == "studio":
        _catalogue(ctx, tmp_path, "off")
        ctx.settings = ctx.settings.model_copy(update={"security_profile": SecurityProfile.KRITIS})
    else:
        _catalogue(ctx, tmp_path, "off", security_profile="kritis")
    _, release = await flow.shared_app_in_review()
    review = await flow.review_of(release["id"])
    author = {**flow.author_claims(), **REVIEWER_ROLES}
    _assert_self_review_refused(await _approve(flow, review["id"], flow.AUTHOR, author))


async def test_missing_catalogue_fails_closed(flow: Any, ctx: AppContext, tmp_path: Path) -> None:
    ctx.settings = ctx.settings.model_copy(
        update={"platform_services_file": tmp_path / "absent.json"}
    )
    _, release = await flow.shared_app_in_review()
    review = await flow.review_of(release["id"])
    author = {**flow.author_claims(), **REVIEWER_ROLES}
    _assert_self_review_refused(await _approve(flow, review["id"], flow.AUTHOR, author))


# -- connection approval ----------------------------------------------------------------


async def _propose_connector(api: Any, body: dict[str, Any]) -> str:
    proposed = await api.request("PUT", "/api/v1/connectors/crm", "u-dana", claims=DANA, json=body)
    assert proposed.status_code == 202, proposed.text
    return str(proposed.json()["pending_change_id"])


async def test_on_a_connection_needs_a_second_person(
    api: Any, ctx: AppContext, tmp_path: Path
) -> None:
    _catalogue(ctx, tmp_path, "on")
    change = await _propose_connector(api, CONNECTOR)
    path = f"/api/v1/config-changes/{change}:approve"
    alone = await api.request("POST", path, "u-dana", claims=DANA)
    assert alone.status_code == 403, alone.text
    assert alone.json()["code"] == "four_eyes_required"
    emil = await api.request("POST", path, "u-emil", claims={"roles": ("platform_admin",)})
    assert emil.status_code == 200, emil.text
    (event,) = await _events(ctx, "config.approved")
    assert "selbstfreigabe" not in event.body["data"]


async def test_off_dana_alone_approves_a_connection(
    api: Any, ctx: AppContext, tmp_path: Path
) -> None:
    _catalogue(ctx, tmp_path, "off")
    change = await _propose_connector(api, CONNECTOR)
    alone = await api.request(
        "POST", f"/api/v1/config-changes/{change}:approve", "u-dana", claims=DANA
    )
    assert alone.status_code == 200, alone.text
    assert alone.json()["status"] == "approved"
    (event,) = await _events(ctx, "config.approved")
    assert event.body["data"]["selbstfreigabe"] is True


async def test_off_dana_as_data_owner_approves_alone(
    api: Any, ctx: AppContext, tmp_path: Path
) -> None:
    """A connector with a data owner: Dana is administrator and data owner, one call suffices."""
    _catalogue(ctx, tmp_path, "off")
    change = await _propose_connector(api, {**CONNECTOR, "data_owner": "person:u-dana"})
    alone = await api.request(
        "POST", f"/api/v1/config-changes/{change}:approve", "u-dana", claims=DANA
    )
    assert alone.status_code == 200, alone.text
    recorded = await _events(ctx, "config.approval_recorded")
    assert sorted(e.body["data"]["as"] for e in recorded) == ["admin", "data_owner"]
    assert all(e.body["data"]["selbstfreigabe"] is True for e in recorded)


async def test_on_dana_as_data_owner_still_needs_emil(
    api: Any, ctx: AppContext, tmp_path: Path
) -> None:
    _catalogue(ctx, tmp_path, "on", security_profile="standard")
    change = await _propose_connector(api, {**CONNECTOR, "data_owner": "person:u-dana"})
    path = f"/api/v1/config-changes/{change}:approve"
    alone = await api.request("POST", path, "u-dana", claims=DANA)
    assert alone.status_code == 403, alone.text
    assert alone.json()["code"] == "four_eyes_required"


async def test_kritis_refuses_a_self_approved_connection(
    api: Any, ctx: AppContext, tmp_path: Path
) -> None:
    _catalogue(ctx, tmp_path, "off")
    ctx.settings = ctx.settings.model_copy(update={"security_profile": SecurityProfile.KRITIS})
    change = await _propose_connector(api, CONNECTOR)
    alone = await api.request(
        "POST", f"/api/v1/config-changes/{change}:approve", "u-dana", claims=DANA
    )
    assert alone.status_code == 403, alone.text


@pytest.mark.parametrize("value", ["off", "on"])
async def test_other_configuration_follows_the_setting(
    api: Any, ctx: AppContext, tmp_path: Path, value: str
) -> None:
    """Role mappings follow the setting like connections (Fidonis/papaia#808)."""
    _catalogue(ctx, tmp_path, value)
    padmin = {"roles": ("platform_admin",)}
    proposed = await api.request(
        "PUT",
        "/api/v1/config/role-mappings/it",
        "u-dana",
        claims=padmin,
        json={
            "apiVersion": "papaia-studio/v1",
            "kind": "RoleMapping",
            "metadata": {"name": "it"},
            "spec": {"idp_groups": ["it-admins"], "roles": ["platform_admin"]},
        },
    )
    assert proposed.status_code == 202, proposed.text
    change = proposed.json()["change_id"]
    alone = await api.request(
        "POST", f"/api/v1/config-changes/{change}:approve", "u-dana", claims=padmin
    )
    if value == "on":
        assert alone.status_code == 403, alone.text
        assert alone.json()["code"] == "four_eyes_required"
        return
    assert alone.status_code == 200, alone.text
    (event,) = await _events(ctx, "config.approved")
    assert event.body["data"]["selbstfreigabe"] is True


# -- kill switch ------------------------------------------------------------------------


async def test_on_lifting_a_kill_switch_needs_a_second_person(
    flow: Any, ctx: AppContext, tmp_path: Path
) -> None:
    _catalogue(ctx, tmp_path, "on")
    app = await flow.create_app("calc")
    ops = {**KILL, "person": "p-ops"}
    triggered = await flow.api.request(
        "POST",
        "/api/v1/killswitches",
        "u-ops",
        claims=ops,
        json={"level": "app", "target": app["id"], "reason": "Suspicious exports"},
    )
    assert triggered.status_code == 201, triggered.text
    path = f"/api/v1/killswitches/{triggered.json()['id']}:lift"
    body = {"reason": "False positive, exports were legitimate"}
    # The person who set it may ask for lifting; the switch stays active.
    requested = await flow.api.request("POST", path, "u-ops", claims=ops, json=body)
    assert requested.status_code == 200, requested.text
    assert requested.json()["active"] is True
    alone = await flow.api.request("POST", path, "u-ops", claims=ops, json=body)
    assert alone.status_code == 403, alone.text
    assert alone.json()["code"] == "four_eyes_required"
    # Another account of the same person is the same person.
    second_account = await flow.api.request("POST", path, "u-ops-2", claims=ops, json=body)
    assert second_account.status_code == 403, second_account.text
    denied = await _events(ctx, "kill.lift_denied")
    assert len(denied) == 2
    assert not await _events(ctx, "kill.lifted")
    lifted = await flow.api.request("POST", path, "u-ops2", claims=KILL, json=body)
    assert lifted.status_code == 200, lifted.text
    assert lifted.json()["active"] is False


# -- setup step "Wer prüft" ----------------------------------------------------------------


async def test_setup_shows_the_setting_and_names_the_missing_second_person(
    flow: Any, ctx: AppContext, tmp_path: Path
) -> None:
    admin = {"roles": ("platform_admin", "team_reviewer"), "person": "p-dana"}
    await flow.touch("u-dana", **admin)
    _catalogue(ctx, tmp_path, "on")
    on = await flow.api.request("GET", "/api/v1/admin/setup", "u-dana", claims=admin)
    assert on.status_code == 200, on.text
    assert on.json()["four_eyes"] == {"value": "on", "source": "catalog"}
    assert on.json()["reviewers"] == 1
    assert on.json()["second_reviewer_missing"] is True
    _catalogue(ctx, tmp_path, "off")
    off = await flow.api.request("GET", "/api/v1/admin/setup", "u-dana", claims=admin)
    assert off.json()["four_eyes"] == {"value": "off", "source": "catalog"}
    assert off.json()["second_reviewer_missing"] is False
    # A second person with the reviewer role closes the gap.
    _catalogue(ctx, tmp_path, "on")
    await flow.touch("u-emil", roles=("team_reviewer",), person="p-emil")
    both = await flow.api.request("GET", "/api/v1/admin/setup", "u-dana", claims=admin)
    assert both.json()["reviewers"] == 2
    assert both.json()["second_reviewer_missing"] is False


async def test_setup_is_for_administrators_only(flow: Any) -> None:
    refused = await flow.api.request(
        "GET", "/api/v1/admin/setup", flow.AUTHOR, claims=flow.author_claims()
    )
    assert refused.status_code == 403
