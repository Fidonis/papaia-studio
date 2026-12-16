"""``approvals.four_eyes`` decides every approval (Fidonis/papaia#808, ADR-0088).

Each path runs under three modes:

* ``off``: the person who submitted decides alone; the trail event of the
  decision carries ``selbstfreigabe: true``.
* ``on``: the same person is refused with ``403 four_eyes_required``.
* ``kritis``: the catalogue says off, the security profile forces on.

Reviews, connections and the setup page are covered in
``test_platform_four_eyes.py``.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import TrailEvent
from papaia_studio_core.presets import load_preset
from papaia_studio_core.security_profile import SecurityProfile

MODES = ["off", "on", "kritis"]
ADMIN = {"roles": ("platform_admin",)}
KILL = {"roles": ("killswitch",), "person": "p-ops"}
PRIVACY = {"roles": ("privacy_coordinator",)}
REVIEWER_ROLES = {"roles": ("team_reviewer",), "qual": "Q4"}
ROLE_MAPPING = {
    "apiVersion": "papaia-studio/v1",
    "kind": "RoleMapping",
    "metadata": {"name": "it"},
    "spec": {"idp_groups": ["it-admins"], "roles": ["platform_admin"]},
}


def _mode(ctx: AppContext, tmp_path: Path, mode: str) -> None:
    """Write a catalogue for ``mode``; ``kritis`` says off and forces on by profile."""
    document = {
        "format": "papaia.platform-services/1",
        "generated_at": "2026-12-16T10:00:00Z",
        "services": [],
        "approvals": {"four_eyes": "on" if mode == "on" else "off"},
    }
    path = tmp_path / "services.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    update: dict[str, Any] = {"platform_services_file": path}
    if mode == "kritis":
        update["security_profile"] = SecurityProfile.KRITIS
    ctx.settings = ctx.settings.model_copy(update=update)


def _fresh(claims: dict[str, Any]) -> dict[str, Any]:
    return {**claims, "auth_time": int(time.time())}


async def _event(ctx: AppContext, event_type: str) -> dict[str, Any]:
    async with ctx.db.session() as session:
        rows = (
            await session.execute(
                select(TrailEvent)
                .where(TrailEvent.event_type == event_type)
                .order_by(TrailEvent.seq.desc())
            )
        ).scalars()
        event = rows.first()
    assert event is not None, event_type
    data: dict[str, Any] = event.body.get("data") or {}
    return data


def _outcome(response: Any, mode: str) -> bool:
    """Assert the answer for ``mode``; ``True`` when the self-decision went through."""
    if mode == "off":
        assert response.status_code == 200, response.text
        return True
    assert response.status_code == 403, response.text
    assert response.json()["code"] == "four_eyes_required"
    return False


# -- configuration (document collections) ----------------------------------------------


async def _propose_mapping(api: Any) -> str:
    proposed = await api.request(
        "PUT", "/api/v1/config/role-mappings/it", "u-dana", claims=ADMIN, json=ROLE_MAPPING
    )
    assert proposed.status_code == 202, proposed.text
    return str(proposed.json()["change_id"])


@pytest.mark.parametrize("mode", MODES)
async def test_role_mapping_approval(api: Any, ctx: AppContext, tmp_path: Path, mode: str) -> None:
    _mode(ctx, tmp_path, mode)
    change = await _propose_mapping(api)
    alone = await api.request(
        "POST", f"/api/v1/config-changes/{change}:approve", "u-dana", claims=ADMIN
    )
    if _outcome(alone, mode):
        assert alone.json()["status"] == "approved"
        assert (await _event(ctx, "config.approved"))["selbstfreigabe"] is True
        return
    other = await api.request(
        "POST", f"/api/v1/config-changes/{change}:approve", "u-emil", claims=ADMIN
    )
    assert other.status_code == 200, other.text
    assert "selbstfreigabe" not in await _event(ctx, "config.approved")


@pytest.mark.parametrize("mode", MODES)
async def test_role_mapping_rejection(api: Any, ctx: AppContext, tmp_path: Path, mode: str) -> None:
    _mode(ctx, tmp_path, mode)
    change = await _propose_mapping(api)
    alone = await api.request(
        "POST",
        f"/api/v1/config-changes/{change}:reject",
        "u-dana",
        claims=ADMIN,
        json={"reason": "Wrong group"},
    )
    if _outcome(alone, mode):
        assert alone.json()["status"] == "rejected"
        assert (await _event(ctx, "config.rejected"))["selbstfreigabe"] is True


# -- policies --------------------------------------------------------------------------


async def _propose_policy(api: Any) -> str:
    content = load_preset("strict").model_dump_json()
    proposed = await api.request(
        "POST", "/api/v1/policies", "u-admin1", claims=ADMIN, json={"content": content}
    )
    assert proposed.status_code == 201, proposed.text
    return str(proposed.json()["id"])


@pytest.mark.parametrize("mode", MODES)
async def test_policy_activation(api: Any, ctx: AppContext, tmp_path: Path, mode: str) -> None:
    _mode(ctx, tmp_path, mode)
    policy = await _propose_policy(api)
    alone = await api.request(
        "POST", f"/api/v1/policies/{policy}:approve", "u-admin1", claims=ADMIN
    )
    if _outcome(alone, mode):
        assert alone.json()["status"] == "active"
        assert (await _event(ctx, "policy.activated"))["selbstfreigabe"] is True
        presets = await api.request("GET", "/api/v1/presets", "u-alice")
        assert presets.json()["active_name"] == "strict"
        return
    other = await api.request(
        "POST", f"/api/v1/policies/{policy}:approve", "u-admin2", claims=ADMIN
    )
    assert other.status_code == 200, other.text
    assert "selbstfreigabe" not in await _event(ctx, "policy.activated")


@pytest.mark.parametrize("mode", MODES)
async def test_policy_rejection(api: Any, ctx: AppContext, tmp_path: Path, mode: str) -> None:
    _mode(ctx, tmp_path, mode)
    policy = await _propose_policy(api)
    alone = await api.request(
        "POST",
        f"/api/v1/policies/{policy}:reject",
        "u-admin1",
        claims=ADMIN,
        json={"reason": "Proposed by mistake"},
    )
    if _outcome(alone, mode):
        assert alone.json()["status"] == "rejected"
        assert (await _event(ctx, "policy.rejected"))["selbstfreigabe"] is True


# -- kill switches ---------------------------------------------------------------------


async def _trigger(flow: Any) -> str:
    app = await flow.create_app("calc")
    triggered = await flow.api.request(
        "POST",
        "/api/v1/killswitches",
        "u-ops",
        claims=KILL,
        json={"level": "app", "target": app["id"], "reason": "Suspicious exports"},
    )
    assert triggered.status_code == 201, triggered.text
    return str(triggered.json()["id"])


@pytest.mark.parametrize("mode", MODES)
async def test_kill_switch_confirmation(
    flow: Any, ctx: AppContext, tmp_path: Path, mode: str
) -> None:
    _mode(ctx, tmp_path, mode)
    switch = await _trigger(flow)
    path = f"/api/v1/killswitches/{switch}:confirm"
    alone = await flow.api.request("POST", path, "u-ops", claims=KILL)
    if _outcome(alone, mode):
        assert alone.json()["confirmed_at"] is not None
        assert (await _event(ctx, "kill.confirmed"))["selbstfreigabe"] is True
        return
    # Another account of the same person is the same person.
    twin = await flow.api.request("POST", path, "u-ops-2", claims=KILL)
    assert twin.status_code == 403, twin.text
    other = await flow.api.request("POST", path, "u-ops2", claims={"roles": ("killswitch",)})
    assert other.status_code == 200, other.text
    assert "selbstfreigabe" not in await _event(ctx, "kill.confirmed")


@pytest.mark.parametrize("mode", MODES)
async def test_kill_switch_lift_by_the_person_who_set_it(
    flow: Any, ctx: AppContext, tmp_path: Path, mode: str
) -> None:
    _mode(ctx, tmp_path, mode)
    switch = await _trigger(flow)
    path = f"/api/v1/killswitches/{switch}:lift"
    claims = _fresh(KILL)
    body = {"reason": "False positive, exports were legitimate"}
    requested = await flow.api.request("POST", path, "u-ops", claims=claims, json=body)
    assert requested.status_code == 200, requested.text
    assert requested.json()["active"] is True
    completed = await flow.api.request("POST", path, "u-ops", claims=claims, json=body)
    if _outcome(completed, mode):
        assert completed.json()["active"] is False
        assert (await _event(ctx, "kill.lifted"))["selbstfreigabe"] is True
        return
    assert (await _event(ctx, "kill.lift_denied"))["reason"] == "same_person"


# -- data-subject requests -------------------------------------------------------------


async def _search(api: Any) -> str:
    found = await api.request(
        "POST",
        "/api/v1/subjects/search",
        "u-priv1",
        claims=PRIVACY,
        json={"reference": "DSR-2026-808", "identifiers": ["jane@example.test"]},
    )
    assert found.status_code == 201, found.text
    return str(found.json()["id"])


@pytest.mark.parametrize("mode", MODES)
async def test_subject_export_approval(
    api: Any, ctx: AppContext, tmp_path: Path, mode: str
) -> None:
    _mode(ctx, tmp_path, mode)
    request = await _search(api)
    path = f"/api/v1/subjects/requests/{request}:approve-export"
    alone = await api.request("POST", path, "u-priv1", claims=PRIVACY)
    if _outcome(alone, mode):
        assert alone.json()["status"] == "export_approved"
        assert (await _event(ctx, "subject.export_approved"))["selbstfreigabe"] is True
        return
    other = await api.request("POST", path, "u-priv2", claims=PRIVACY)
    assert other.status_code == 200, other.text


@pytest.mark.parametrize("mode", MODES)
async def test_subject_erasure_approval(
    api: Any, ctx: AppContext, tmp_path: Path, mode: str
) -> None:
    _mode(ctx, tmp_path, mode)
    request = await _search(api)
    erase = await api.request(
        "POST", "/api/v1/subjects/erase", "u-priv1", claims=PRIVACY, json={"request_id": request}
    )
    assert erase.status_code == 200, erase.text
    alone = await api.request(
        "POST", f"/api/v1/subjects/requests/{request}:approve-erasure", "u-priv1", claims=PRIVACY
    )
    if _outcome(alone, mode):
        assert alone.json()["status"] == "erased"
        assert (await _event(ctx, "subject.erased"))["selbstfreigabe"] is True


@pytest.mark.parametrize("mode", MODES)
async def test_subject_request_rejection(
    api: Any, ctx: AppContext, tmp_path: Path, mode: str
) -> None:
    _mode(ctx, tmp_path, mode)
    request = await _search(api)
    alone = await api.request(
        "POST", f"/api/v1/subjects/requests/{request}:reject", "u-priv1", claims=PRIVACY
    )
    if _outcome(alone, mode):
        assert (await _event(ctx, "subject.request_rejected"))["selbstfreigabe"] is True


# -- audit-relevant flag ---------------------------------------------------------------


@pytest.mark.parametrize("mode", MODES)
async def test_clearing_a_forced_audit_flag(
    flow: Any, ctx: AppContext, tmp_path: Path, mode: str
) -> None:
    _mode(ctx, tmp_path, mode)
    app_id, _ = await flow.shared_app_in_review()
    path = f"/api/v1/apps/{app_id}:set-audit-relevant"
    admin = _fresh(ADMIN)
    reason = {"reason": "Internal audit scope 2027"}
    forced = await flow.api.request(
        "POST", path, "u-adm", claims=admin, json={"value": True, **reason}
    )
    assert forced.status_code == 200, forced.text
    assert "selbstfreigabe" not in await _event(ctx, "app.audit_relevant_changed")
    cleared = await flow.api.request(
        "POST", path, "u-adm", claims=admin, json={"value": False, **reason}
    )
    if _outcome(cleared, mode):
        assert cleared.json()["audit_relevant_forced"] is False
        assert (await _event(ctx, "app.audit_relevant_changed"))["selbstfreigabe"] is True


# -- what the console sees ---------------------------------------------------------------


@pytest.mark.parametrize("mode", MODES)
async def test_me_reports_the_setting(api: Any, ctx: AppContext, tmp_path: Path, mode: str) -> None:
    _mode(ctx, tmp_path, mode)
    me = await api.request("GET", "/api/v1/me", "u-alice")
    assert me.status_code == 200, me.text
    assert me.json()["four_eyes"] == ("off" if mode == "off" else "on")


async def test_me_without_catalogue_reports_on(api: Any, ctx: AppContext, tmp_path: Path) -> None:
    ctx.settings = ctx.settings.model_copy(
        update={"platform_services_file": tmp_path / "absent.json"}
    )
    me = await api.request("GET", "/api/v1/me", "u-alice")
    assert me.json()["four_eyes"] == "on"


@pytest.mark.parametrize("mode", MODES)
async def test_own_proposals_are_tasks_only_while_off(
    flow: Any, ctx: AppContext, tmp_path: Path, mode: str
) -> None:
    _mode(ctx, tmp_path, mode)
    await _propose_policy(flow.api)
    response = await flow.api.request("GET", "/api/v1/me/tasks", "u-admin1", claims=ADMIN)
    assert response.status_code == 200, response.text
    kinds = [i["kind"] for i in response.json()["tasks"]]
    assert kinds == (["policy_change"] if mode == "off" else [])


@pytest.mark.parametrize("mode", MODES)
async def test_requester_gets_her_review_roles_only_while_off(
    flow: Any, ctx: AppContext, tmp_path: Path, mode: str
) -> None:
    _mode(ctx, tmp_path, mode)
    _, release = await flow.shared_app_in_review()
    review = await flow.review_of(release["id"])
    author = {**flow.author_claims(), **REVIEWER_ROLES}
    await flow.touch(flow.AUTHOR, **author)
    listed = await flow.api.request("GET", "/api/v1/reviews", flow.AUTHOR, claims=author)
    assert listed.status_code == 200, listed.text
    (mine,) = [r for r in listed.json()["items"] if r["id"] == review["id"]]
    assert mine["my_roles"] == (["team_reviewer"] if mode == "off" else [])
