"""'My data' (S10) and the forced audit-relevant flag (S11)."""

from __future__ import annotations

import time
from typing import Any

PRIVACY = {"roles": ("privacy_coordinator",)}


def _fresh(claims: dict[str, Any] | None = None) -> dict[str, Any]:
    return {**(claims or {}), "auth_time": int(time.time())}


async def test_my_data_shows_only_own_data_and_requests(flow: Any) -> None:
    app_id, _ = await flow.shared_app_in_review()
    mine = await flow.api.request(
        "GET", "/api/v1/me/data", flow.AUTHOR, claims=flow.author_claims()
    )
    assert mine.status_code == 200, mine.text
    body = mine.json()
    assert body["not_held"] == ["access_log_identity", "content", "keystrokes", "screen_time"]
    assert any(a["name"] for a in body["apps_owned"])
    assert body["store_rows"] == [] and body["requests"] == []
    created = await flow.api.request(
        "POST",
        "/api/v1/me/data/requests",
        flow.AUTHOR,
        claims=_fresh(flow.author_claims()),
        json={"kind": "erasure", "note": "Please delete my entries"},
    )
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "erasure_pending"
    listed = await flow.api.request(
        "GET", "/api/v1/me/data/requests", flow.AUTHOR, claims=flow.author_claims()
    )
    assert [r["id"] for r in listed.json()] == [created.json()["id"]]
    other = await flow.api.request("GET", "/api/v1/me/data/requests", "u-other", claims={})
    assert other.json() == []
    coordinators = await flow.api.request(
        "GET", "/api/v1/subjects/requests", "u-priv", claims=PRIVACY
    )
    assert coordinators.status_code == 200, coordinators.text
    assert created.json()["id"] in coordinators.text
    access = await flow.api.request(
        "POST",
        "/api/v1/me/data/requests",
        flow.AUTHOR,
        claims=_fresh(flow.author_claims()),
        json={"kind": "access"},
    )
    assert access.json()["status"] == "searched"


async def test_forced_audit_relevant_needs_a_second_person_to_clear(flow: Any) -> None:
    app_id, _ = await flow.shared_app_in_review()
    path = f"/api/v1/apps/{app_id}:set-audit-relevant"
    admin = _fresh({"roles": ("platform_admin",)})
    iso = _fresh({"roles": ("iso",)})
    reason = {"reason": "Internal audit scope 2027"}
    denied = await flow.api.request(
        "POST",
        path,
        flow.AUTHOR,
        claims=_fresh(flow.author_claims()),
        json={"value": True, **reason},
    )
    assert denied.status_code == 403
    forced = await flow.api.request(
        "POST", path, "u-adm", claims=admin, json={"value": True, **reason}
    )
    assert forced.status_code == 200, forced.text
    assert forced.json()["audit_relevant_forced"] is True
    same = await flow.api.request(
        "POST", path, "u-adm", claims=admin, json={"value": True, **reason}
    )
    assert same.status_code == 200
    own = await flow.api.request(
        "POST", path, "u-adm", claims=admin, json={"value": False, **reason}
    )
    assert own.status_code == 403 and own.json()["code"] == "four_eyes_required"
    cleared = await flow.api.request(
        "POST", path, "u-iso", claims=iso, json={"value": False, **reason}
    )
    assert cleared.json()["audit_relevant_forced"] is False


async def test_my_data_hides_apps_the_caller_cannot_open_and_scans_once(
    api: Any, ctx: Any, monkeypatch: Any
) -> None:
    """RT-09: no slug or table of an app the caller cannot open; one scan per person and period."""
    from sqlalchemy import func, select  # noqa: PLC0415

    from papaia_studio_control_plane.api import my_data  # noqa: PLC0415
    from papaia_studio_control_plane.models import Notification  # noqa: PLC0415

    scans: list[str] = []

    async def scan(_session: Any, _tenant: str, subs: list[str]) -> list[dict[str, Any]]:
        scans.append(subs[0])
        return [
            {"app": "kuendigungen-2027", "table": "candidates", "row_keys": [1, 2, 3]},
            {"app": "canteen", "table": "orders", "row_keys": [7]},
        ]

    class _Visible:
        def __init__(self, slug: str) -> None:
            self.app = type("A", (), {"slug": slug})()

    async def visible(_session: Any, _actor: Any) -> list[Any]:
        return [_Visible("canteen")]

    from papaia_studio_control_plane.services import subjects  # noqa: PLC0415

    monkeypatch.setattr(subjects, "scan_stores", scan)
    monkeypatch.setattr(my_data, "visible_apps", visible)
    my_data._scan_cache.clear()  # noqa: SLF001 - test isolation
    first = await api.request("GET", "/api/v1/me/data", "u-eve")
    assert first.status_code == 200, first.text
    rows = first.json()["store_rows"]
    assert rows == [
        {"app_name": "canteen", "table_label": "orders", "rows": 1, "other_apps": False},
        {"app_name": "", "table_label": "", "rows": 3, "other_apps": True},
    ]
    assert "kuendigungen" not in first.text and "candidates" not in first.text
    again = await api.request("GET", "/api/v1/me/data", "u-eve")
    assert again.json()["store_rows"] == rows
    assert scans == ["u-eve"]  # remembered, not scanned again

    # A second open request of the same kind returns the first one.
    body = {"kind": "access"}
    one = await api.request("POST", "/api/v1/me/data/requests", "u-eve", claims=_fresh(), json=body)
    two = await api.request("POST", "/api/v1/me/data/requests", "u-eve", claims=_fresh(), json=body)
    assert (one.status_code, two.status_code) == (201, 200)
    assert one.json()["id"] == two.json()["id"]
    async with ctx.db.session() as session:
        notified = (
            await session.execute(
                select(func.count())
                .select_from(Notification)
                .where(Notification.kind == "subject.self_request")
            )
        ).scalar_one()
    assert notified <= 1
