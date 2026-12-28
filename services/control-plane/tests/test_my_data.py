"""'My data' (S10) and the forced audit-relevant flag (S11)."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime
from typing import Any

import pytest

from papaia_studio_control_plane.answer_by import answer_by
from papaia_studio_control_plane.api import my_data as my_data_api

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


async def test_a_correction_is_closed_by_a_coordinator_and_never_deletes(flow: Any) -> None:
    """Art. 16: no path leads from a correction to an export or a deletion."""
    note = "My name is spelled wrong in the loan list. " + "x" * 1957
    assert len(note) == 2000
    path = "/api/v1/me/data/requests"
    author = {"claims": _fresh(flow.author_claims())}
    body = {"kind": "rectification", "note": note}
    created = await flow.api.request("POST", path, flow.AUTHOR, **author, json=body)
    assert created.status_code == 201, created.text
    request = created.json()
    assert (request["kind"], request["status"]) == ("rectification", "rectification_open")
    same = await flow.api.request("POST", path, flow.AUTHOR, **author, json=body)
    assert (same.status_code, same.json()["id"]) == (200, request["id"])
    for refused in ({**body, "note": note + "x"}, {**body, "note": "  "}):
        answer = await flow.api.request("POST", path, flow.AUTHOR, **author, json=refused)
        assert answer.status_code == 422, answer.text

    listed = await flow.api.request("GET", "/api/v1/subjects/requests", "u-priv", claims=PRIVACY)
    (row,) = [r for r in listed.json() if r["id"] == request["id"]]
    assert (row["kind"], row["state"], row["matches"]) == ("rectification", "open", [])
    one = f"/api/v1/subjects/requests/{request['id']}"
    detail = await flow.api.request("GET", one, "u-priv", claims=PRIVACY)
    assert detail.json()["note"] == note
    assert detail.json()["due_at"] == request["due_at"]

    async def post(action: str, **kwargs: Any) -> Any:
        return await flow.api.request(
            "POST", f"{one}{action}", "u-priv", claims=_fresh(PRIVACY), **kwargs
        )

    for action in (":approve", ":approve-export", ":approve-erasure", ":reject"):
        assert (await post(action)).status_code == 409, action
    export = await flow.api.request("GET", f"{one}/export", "u-priv", claims=_fresh(PRIVACY))
    assert export.status_code == 409
    erase = await flow.api.request(
        "POST",
        "/api/v1/subjects/erase",
        "u-priv",
        claims=_fresh(PRIVACY),
        json={"request_id": request["id"]},
    )
    assert erase.status_code == 409

    assert (await post(":close", json={"outcome": "rejected"})).status_code == 422
    closed = await post(":close", json={"outcome": "done"})
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] == "rectified"
    assert (await post(":close", json={"outcome": "done"})).status_code == 409
    mine = await flow.api.request("GET", path, flow.AUTHOR, claims=flow.author_claims())
    assert [r["status"] for r in mine.json()] == ["rectified"]


async def test_one_person_cannot_bury_the_requests_of_others(flow: Any, clock: Any) -> None:
    """Corrections with different notes coexist, up to a number a person can mean."""
    path = "/api/v1/me/data/requests"

    async def ask(kind: str, note: str, sub: str = flow.AUTHOR) -> Any:
        claims = _fresh(flow.author_claims(sub))
        return await flow.api.request(
            "POST", path, sub, claims=claims, json={"kind": kind, "note": note}
        )

    for n in range(10):
        assert (await ask("rectification", f"Entry {n}")).status_code == 201
    refused = await ask("rectification", "One more")
    assert (refused.status_code, refused.json()["code"]) == (409, "corrections_open_limit")
    # The same one again, another kind and another person still work.
    assert (await ask("rectification", "Entry 3")).status_code == 200
    assert (await ask("access", "")).status_code == 201
    assert (await ask("rectification", "Mine", "u-ben")).status_code == 201
    first = await flow.api.request("GET", "/api/v1/subjects/requests", "u-priv", claims=PRIVACY)
    ident = next(r["id"] for r in first.json() if r["kind"] == "rectification")
    closed = await flow.api.request(
        "POST",
        f"/api/v1/subjects/requests/{ident}:close",
        "u-priv",
        claims=_fresh(PRIVACY),
        json={"outcome": "done"},
    )
    assert closed.status_code == 200, closed.text


async def test_a_correction_is_not_closed_by_the_person_who_asked(flow: Any) -> None:
    created = await flow.api.request(
        "POST",
        "/api/v1/me/data/requests",
        "u-priv",
        claims=_fresh(PRIVACY),
        json={"kind": "rectification", "note": "Wrong date"},
    )
    path = f"/api/v1/subjects/requests/{created.json()['id']}:close"
    own = await flow.api.request(
        "POST", path, "u-priv", claims=_fresh(PRIVACY), json={"outcome": "done"}
    )
    assert own.status_code == 403 and own.json()["code"] == "four_eyes_required"
    other = await flow.api.request(
        "POST",
        path,
        "u-priv2",
        claims=_fresh(PRIVACY),
        json={"outcome": "rejected", "reason": "The date is right."},
    )
    assert other.status_code == 200, other.text
    assert other.json()["status"] == "rectification_rejected"
    listed = await flow.api.request("GET", "/api/v1/subjects/requests", "u-priv2", claims=PRIVACY)
    assert [(r["kind"], r["state"]) for r in listed.json()] == [("rectification", "rejected")]


@pytest.mark.parametrize(
    ("received", "due"),
    [
        ("2026-01-31T10:00:00+00:00", "2026-02-28T10:00:00+00:00"),
        ("2028-01-31T10:00:00+00:00", "2028-02-29T10:00:00+00:00"),
        ("2026-12-15T10:00:00+00:00", "2027-01-15T10:00:00+00:00"),
        ("2026-11-30T10:00:00+00:00", "2026-12-30T10:00:00+00:00"),
        ("2026-03-31T10:00:00+00:00", "2026-04-30T10:00:00+00:00"),
    ],
)
def test_an_answer_is_due_one_calendar_month_later(received: str, due: str) -> None:
    assert answer_by(datetime.fromisoformat(received)) == datetime.fromisoformat(due)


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

    async def scan(
        _session: Any, _tenant: str, subs: list[str], _written_by: list[str]
    ) -> list[dict[str, Any]]:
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


async def test_a_slow_request_does_not_hold_up_the_others_of_the_same_page(
    flow: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The record of the person is written before the request's own transaction begins.

    At the first sign-in every request of the page wants to write it. While one of
    them works, the others must not wait for its transaction.
    """
    working, finish = asyncio.Event(), asyncio.Event()

    async def slow(*_: Any) -> list[dict[str, object]]:
        working.set()
        await finish.wait()
        return []

    monkeypatch.setattr(my_data_api, "store_row_counts", slow)
    claims = {"groups": ("sales",)}
    first = asyncio.create_task(
        flow.api.request("GET", "/api/v1/me/data", "u-newcomer", claims=claims)
    )
    try:
        await asyncio.wait_for(working.wait(), 5)
        for groups in (("sales",), ("sales", "hr")):
            other = flow.api.request(
                "GET", "/api/v1/me/apps", "u-newcomer", claims={"groups": groups}
            )
            assert (await asyncio.wait_for(other, 2)).status_code == 200
    finally:
        finish.set()
    assert (await first).status_code == 200
