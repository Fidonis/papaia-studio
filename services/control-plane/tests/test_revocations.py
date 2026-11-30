"""Deprovisioning reaches the gateway within one poll (M6, SR-10, ADR-0036).

Attack: a person leaves, the IdP deactivates them, but a CLI or builder grant
issued earlier keeps working for hours. These tests show that every SCIM
deactivation, deletion and group change writes a feed entry and bumps the
version the gateway polls, and that administrators can end access at once.
"""

from __future__ import annotations

import time
from typing import Any

from sqlalchemy import select

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import TrailEvent

SCIM = {"Authorization": "Bearer " + "s" * 40, "Content-Type": "application/scim+json"}
INTERNAL = {"Authorization": "Bearer " + "i" * 40}
PADMIN = {"roles": ("platform_admin",)}
PATCH = "urn:ietf:params:scim:api:messages:2.0:PatchOp"


async def _user(api: Any, sub: str) -> str:
    response = await api.client.post(
        "/scim/v2/Users",
        headers=SCIM,
        json={"userName": f"{sub}@example.test", "externalId": sub, "active": True},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


async def _version(api: Any) -> dict[str, int]:
    response = await api.client.get("/internal/v1/killswitch/version", headers=INTERNAL)
    return dict(response.json())


async def _feed(api: Any, after: int = 0, limit: int = 500) -> dict[str, Any]:
    response = await api.client.get(
        "/internal/v1/revocations", params={"after_seq": after, "limit": limit}, headers=INTERNAL
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


async def test_scim_effects_reach_the_feed(api: Any) -> None:
    start = await _version(api)
    assert start["revocation_seq"] == 0
    alice = await _user(api, "u-alice")
    bob = await _user(api, "u-bob")
    group = await api.client.post(
        "/scim/v2/Groups",
        headers=SCIM,
        json={"displayName": "controlling", "members": [{"value": alice}]},
    )
    assert group.status_code == 201, group.text
    group_id = group.json()["id"]
    patched = await api.client.patch(
        f"/scim/v2/Groups/{group_id}",
        headers=SCIM,
        json={
            "schemas": [PATCH],
            "Operations": [{"op": "add", "path": "members", "value": [{"value": bob}]}],
        },
    )
    assert patched.status_code == 200, patched.text
    deactivated = await api.client.patch(
        f"/scim/v2/Users/{alice}",
        headers=SCIM,
        json={
            "schemas": [PATCH],
            "Operations": [{"op": "replace", "path": "active", "value": False}],
        },
    )
    assert deactivated.status_code == 200
    assert (await api.client.delete(f"/scim/v2/Users/{bob}", headers=SCIM)).status_code == 204
    feed = await _feed(api)
    kinds = [(i["sub"], i["kind"]) for i in feed["items"]]
    assert kinds == [
        ("u-alice", "groups_changed"),
        ("u-bob", "groups_changed"),
        ("u-alice", "deactivated"),
        ("u-bob", "deleted"),
    ]
    seqs = [i["seq"] for i in feed["items"]]
    assert seqs == sorted(seqs)
    assert feed["last_seq"] == seqs[-1]
    after = await _version(api)
    assert after["revocation_seq"] == seqs[-1]
    assert after["version"] > start["version"]
    # Paging: after the second entry, one at a time.
    page = await _feed(api, after=seqs[1], limit=1)
    assert [i["seq"] for i in page["items"]] == [seqs[2]]
    empty = await _feed(api, after=seqs[-1])
    assert empty == {"items": [], "last_seq": seqs[-1]}
    status = await api.client.get("/internal/v1/tenants/acme/principals/u-alice", headers=INTERNAL)
    assert status.status_code == 200
    assert status.json()["active"] is False
    missing = await api.client.get("/internal/v1/tenants/acme/principals/nobody", headers=INTERNAL)
    assert missing.status_code == 404


async def test_gateway_logout_reports_and_internal_auth(api: Any) -> None:
    reported = await api.client.post(
        "/internal/v1/tenants/acme/revocations",
        headers=INTERNAL,
        json={"sub": "u-carol", "kind": "logout_session", "sid": "sid-1"},
    )
    assert reported.status_code == 202, reported.text
    item = (await _feed(api))["items"][0]
    assert (item["kind"], item["sid"], item["tenant"]) == ("logout_session", "sid-1", "acme")
    anonymous = await api.client.get("/internal/v1/revocations")
    assert anonymous.status_code in {401, 403}
    invalid = await api.client.post(
        "/internal/v1/tenants/acme/revocations",
        headers=INTERNAL,
        json={"sub": "u-carol", "kind": "deleted"},
    )
    assert invalid.status_code == 422


async def test_admin_revoke_access_needs_role_step_up_and_reason(api: Any, ctx: AppContext) -> None:
    await _user(api, "u-dave")
    path = "/api/v1/admin/users/u-dave:revoke-access"
    body = {"reason": "Laptop reported stolen today"}
    fresh = {**PADMIN, "auth_time": int(time.time())}
    denied = await api.request(
        "POST", path, "u-x", claims={"auth_time": int(time.time())}, json=body
    )
    assert denied.status_code == 403
    stale = await api.request(
        "POST", path, "u-adm", claims={**PADMIN, "auth_time": int(time.time()) - 3600}, json=body
    )
    assert stale.status_code == 401
    short = await api.request("POST", path, "u-adm", claims=fresh, json={"reason": "short"})
    assert short.status_code == 422
    unknown = await api.request(
        "POST", "/api/v1/admin/users/nobody:revoke-access", "u-adm", claims=fresh, json=body
    )
    assert unknown.status_code == 404
    done = await api.request("POST", path, "u-adm", claims=fresh, json=body)
    assert done.status_code == 202, done.text
    seq = done.json()["revocation_seq"]
    item = (await _feed(api))["items"][-1]
    assert (item["seq"], item["kind"], item["sub"]) == (seq, "logout_all", "u-dave")
    async with ctx.db.session() as session:
        types = (await session.execute(select(TrailEvent.event_type))).scalars().all()
    assert "principal.access_revoked" in types
