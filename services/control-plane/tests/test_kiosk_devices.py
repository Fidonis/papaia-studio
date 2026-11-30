"""Kiosk devices (S9, ADR-0042): one-time enrolment, hashed secrets, revocation feed."""

from __future__ import annotations

import time
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import App, KioskDevice

INTERNAL = {"Authorization": "Bearer " + "i" * 40}


def _admin() -> dict[str, Any]:
    return {"roles": ("platform_admin",), "auth_time": int(time.time())}


async def test_device_lifecycle(api: Any, ctx: AppContext) -> None:
    base = "/api/v1/admin/kiosk-devices"
    denied = await api.request("GET", base, "u-x", claims={})
    assert denied.status_code == 403
    too_idle = await api.request(
        "POST", base, "u-adm", claims=_admin(), json={"name": "Hall 3", "idle_seconds": 600}
    )
    assert too_idle.status_code == 422  # preset allows at most 300 seconds
    assert too_idle.json()["code"] == "kiosk_idle_too_long"
    unknown_app = await api.request(
        "POST",
        base,
        "u-adm",
        claims=_admin(),
        json={"name": "Hall 3", "allowed_app_ids": [str(uuid.uuid4())]},
    )
    assert unknown_app.json()["code"] == "app_unknown"
    created = await api.request(
        "POST", base, "u-adm", claims=_admin(), json={"name": "Hall 3", "location": "Gate"}
    )
    assert created.status_code == 201, created.text
    device = created.json()
    assert device["enrolled"] is False
    path = f"{base}/{device['id']}"
    patched = await api.request(
        "PATCH", path, "u-adm", claims=_admin(), json={"idle_seconds": 60, "allow_export": True}
    )
    assert patched.json()["idle_seconds"] == 60 and patched.json()["allow_export"] is True
    code = (await api.request("POST", f"{path}:enrolment-code", "u-adm", claims=_admin())).json()[
        "code"
    ]
    verify = "/internal/v1/kiosk-devices:verify"
    wrong = await api.client.post(
        verify, headers=INTERNAL, json={"tenant": "acme", "enrolment_code": "AAAA-AAAA"}
    )
    assert wrong.status_code == 404
    enrolled = await api.client.post(
        verify, headers=INTERNAL, json={"tenant": "acme", "enrolment_code": code}
    )
    assert enrolled.status_code == 200, enrolled.text
    secret = enrolled.json()["secret"]
    assert secret and enrolled.json()["idle_seconds"] == 60
    again = await api.client.post(
        verify, headers=INTERNAL, json={"tenant": "acme", "enrolment_code": code}
    )
    assert again.status_code == 404  # once only
    async with ctx.db.session() as session:
        row = (await session.execute(select(KioskDevice))).scalar_one()
        assert row.secret_hash and secret not in row.secret_hash
    by_secret = await api.client.post(
        verify,
        headers=INTERNAL,
        json={"tenant": "acme", "device_id": device["id"], "secret": secret},
    )
    assert by_secret.status_code == 200 and by_secret.json()["secret"] is None
    # The start page names the device and where it stands (UI-12).
    assert by_secret.json()["location"] == "Gate"
    bad = await api.client.post(
        verify,
        headers=INTERNAL,
        json={"tenant": "acme", "device_id": device["id"], "secret": "x" * 40},
    )
    assert bad.status_code == 404
    neither = await api.client.post(verify, headers=INTERNAL, json={"tenant": "acme"})
    assert neither.status_code == 422
    # An expired code is refused.
    code2 = (await api.request("POST", f"{path}:enrolment-code", "u-adm", claims=_admin())).json()[
        "code"
    ]
    ctx.clock.now = ctx.clock.now + timedelta(minutes=11)  # type: ignore[attr-defined]
    expired = await api.client.post(
        verify, headers=INTERNAL, json={"tenant": "acme", "enrolment_code": code2}
    )
    assert expired.status_code == 404
    revoked = await api.request(
        "POST",
        f"{path}:revoke",
        "u-adm",
        claims={"roles": ("platform_admin",), "auth_time": int(ctx.clock.now.timestamp())},  # type: ignore[attr-defined]
    )
    assert revoked.json()["revoked_at"] is not None
    feed = await api.client.get("/internal/v1/revocations", headers=INTERNAL)
    item = feed.json()["items"][-1]
    assert item["kind"] == "kiosk_device_revoked" and item["device_id"] == device["id"]
    after = await api.client.post(
        verify,
        headers=INTERNAL,
        json={"tenant": "acme", "device_id": device["id"], "secret": secret},
    )
    assert after.status_code == 404
    listed = await api.request("GET", base, "u-adm", claims=_admin())
    assert listed.json()[0]["revoked_at"] is not None
    blocked = await api.request(
        "PATCH",
        path,
        "u-adm",
        claims={"roles": ("platform_admin",), "auth_time": int(ctx.clock.now.timestamp())},  # type: ignore[attr-defined]
        json={"name": "x"},
    )
    assert blocked.status_code == 409


async def test_changing_a_device_ends_its_sessions(api: Any, ctx: AppContext) -> None:
    """RT-13: a changed device writes a feed entry so the signed-in person signs in again."""
    from papaia_studio_control_plane.models import SubjectRevocation  # noqa: PLC0415

    base = "/api/v1/admin/kiosk-devices"
    created = await api.request("POST", base, "u-adm", claims=_admin(), json={"name": "Hall 4"})
    device = created.json()
    path = f"{base}/{device['id']}"
    unchanged = await api.request("PATCH", path, "u-adm", claims=_admin(), json={})
    assert unchanged.status_code == 200
    async with ctx.db.session() as session:
        assert not list((await session.execute(select(SubjectRevocation))).scalars())
    patched = await api.request(
        "PATCH", path, "u-adm", claims=_admin(), json={"allow_export": False}
    )
    assert patched.status_code == 200, patched.text
    async with ctx.db.session() as session:
        (entry,) = (await session.execute(select(SubjectRevocation))).scalars()
        row = (await session.execute(select(KioskDevice))).scalar_one()
    assert entry.kind == "kiosk_device_revoked" and entry.reason == "changed"
    assert str(entry.device_id) == device["id"]
    assert row.revoked_at is None  # the device stays enrolled


async def test_app_choices_name_apps_for_the_picker(api: Any, ctx: AppContext, flow: Any) -> None:
    """UI-13: administrators pick apps by name; nothing beyond name, slug and release."""
    base = "/api/v1/admin/kiosk-devices/app-choices"
    assert (await api.request("GET", base, "u-x", claims={})).status_code == 403
    first = await flow.create_app("hall-checklist")
    second = await flow.create_app("shift-board")
    async with ctx.db.session() as session:
        app = await session.get(App, uuid.UUID(second["id"]))
        assert app is not None
        app.name = "Shift board"
        app.current_release_id = uuid.uuid4()
        await session.commit()
    answer = await api.request("GET", base, "u-adm", claims=_admin())
    assert answer.status_code == 200, answer.text
    choices = {c["id"]: c for c in answer.json()}
    assert choices[first["id"]] == {
        "id": first["id"],
        "name": "KPI board",
        "slug": "hall-checklist",
        "released": False,
    }
    assert choices[second["id"]]["released"] is True
    assert [c["name"] for c in answer.json()] == ["KPI board", "Shift board"]
