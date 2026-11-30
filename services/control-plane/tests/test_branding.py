"""Tenant branding (ADR-0059): validation, logo handling, four eyes, trail and access."""

from __future__ import annotations

import time
from typing import Any

import pytest
from sqlalchemy import select

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import ProblemError
from papaia_studio_control_plane.models import TrailEvent
from papaia_studio_control_plane.services import branding

ADMIN = "/api/v1/admin/branding"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8"><rect width="8" height="8"/></svg>'
)


def _admin() -> dict[str, Any]:
    return {"roles": ("platform_admin",), "auth_time": int(time.time())}


async def _events(ctx: AppContext, event_type: str = "branding.changed") -> list[dict[str, Any]]:
    async with ctx.db.session() as session:
        rows = (
            (
                await session.execute(
                    select(TrailEvent)
                    .where(TrailEvent.event_type == event_type)
                    .order_by(TrailEvent.seq)
                )
            )
            .scalars()
            .all()
        )
    return [dict(row.body["data"]) for row in rows]


async def _decide(api: Any, change_id: str, verdict: str = "approve", sub: str = "u-two") -> Any:
    body = {"reason": "Looks wrong."} if verdict == "reject" else None
    return await api.request(
        "POST", f"/api/v1/config-changes/{change_id}:{verdict}", sub, claims=_admin(), json=body
    )


async def _propose_and_approve(api: Any, method: str, path: str, **kwargs: Any) -> Any:
    proposed = await api.request(method, path, "u-adm", claims=_admin(), **kwargs)
    assert proposed.status_code == 202, proposed.text
    approved = await _decide(api, proposed.json()["pending"]["change_id"])
    assert approved.status_code == 200, approved.text
    return proposed


# -- pure rules --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (PNG, "image/png"),
        (b"\xff\xd8\xff\xe0" + b"\x00" * 8, "image/jpeg"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"),
        (SVG, "image/svg+xml"),
        (b'\xef\xbb\xbf  <?xml version="1.0"?>\n' + SVG, "image/svg+xml"),
        (b"GIF89a", None),
        (b"<html><svg></svg></html>", None),
    ],
)
def test_detect_logo_type(data: bytes, expected: str | None) -> None:
    assert branding.detect_logo_type(data) == expected


@pytest.mark.parametrize(
    "payload",
    [
        b"<script>alert(1)</script>",
        b"<foreignObject><div/></foreignObject>",
        b'<rect onload="x()"/>',
        b'<a href="javascript:x()"/>',
        b'<!DOCTYPE svg [<!ENTITY x "y">]>',
        b"<iframe src=x />",
    ],
)
def test_unsafe_svg_is_refused(payload: bytes) -> None:
    data = b'<svg xmlns="http://www.w3.org/2000/svg">' + payload + b"</svg>"
    with pytest.raises(ProblemError) as caught:
        branding.validate_logo(data)
    assert caught.value.code == "branding_logo_unsafe"


def test_accent_text_follows_contrast() -> None:
    assert branding.accent_text_for("#0a2f4d") == branding.WHITE
    assert branding.accent_text_for("#f5e9cc") == branding.INK
    assert branding.accent_text_for("#2f9e6e") == branding.INK
    # Mid grey reaches 4.5:1 with neither white nor ink text.
    assert branding.accent_text_for("#767676") == branding.WHITE
    assert branding.accent_text_for("#777777") is None
    # The gold preset itself meets AA with white text.
    assert branding.contrast_ratio(*branding.ACCENT_PRESETS["gold"]) >= 4.5


# -- API ---------------------------------------------------------------------------------------


async def test_defaults_for_everyone(api: Any) -> None:
    response = await api.request("GET", "/api/v1/branding", "u-x", claims={})
    assert response.status_code == 200, response.text
    assert response.json() == {
        "name": "papaia Studio",
        "tagline": "by Fidonis GmbH",
        "accent": "gold",
        "accent_color": "#94691c",
        "accent_text": "#ffffff",
        "logo_url": None,
    }
    logo = await api.request("GET", "/api/v1/branding/logo", "u-x", claims={})
    assert logo.status_code == 404


async def test_only_platform_admins_change(api: Any) -> None:
    for method, path in (("GET", ADMIN), ("PUT", ADMIN), ("POST", f"{ADMIN}:reset")):
        denied = await api.request(method, path, "u-x", claims={}, json={})
        assert denied.status_code == 403, (method, path, denied.text)


async def test_update_waits_for_a_second_admin(api: Any, ctx: AppContext) -> None:
    too_long = await api.request("PUT", ADMIN, "u-adm", claims=_admin(), json={"name": "x" * 41})
    assert too_long.status_code == 422
    assert too_long.json()["code"] == "branding_text_too_long"
    low = await api.request(
        "PUT",
        ADMIN,
        "u-adm",
        claims=_admin(),
        json={"accent": "custom", "accent_custom": "#777777"},
    )
    assert low.status_code == 422
    assert low.json()["code"] == "branding_accent_contrast"
    bad = await api.request(
        "PUT", ADMIN, "u-adm", claims=_admin(), json={"accent": "custom", "accent_custom": "teal"}
    )
    assert bad.json()["code"] == "branding_accent_invalid"

    proposed = await api.request(
        "PUT",
        ADMIN,
        "u-adm",
        claims=_admin(),
        json={
            "name": "  Muster\u200b Werke ",
            "tagline": "",
            "accent": "custom",
            "accent_custom": "2F9E6E",
            "version": 0,
        },
    )
    assert proposed.status_code == 202, proposed.text
    body = proposed.json()
    pending = body["pending"]
    assert pending["action"] == "update"
    assert (pending["name"], pending["tagline"], pending["accent"], pending["accent_custom"]) == (
        "Muster Werke",
        "",
        "custom",
        "#2f9e6e",
    )
    assert pending["proposed_by"] == "u-adm"
    assert pending["is_own"] is True
    assert "+name: Muster Werke" in pending["diff"]
    # Nothing takes effect before the second person approves.
    assert body["settings"]["version"] == 0
    assert body["effective"]["name"] == "papaia Studio"
    seen = await api.request("GET", "/api/v1/branding", "u-x", claims={})
    assert seen.json()["name"] == "papaia Studio"

    own = await _decide(api, pending["change_id"], sub="u-adm")
    assert own.status_code == 403
    assert own.json()["code"] == "four_eyes_required"
    other = await api.request("GET", ADMIN, "u-two", claims=_admin())
    assert other.json()["pending"]["is_own"] is False
    not_admin = await api.request(
        "POST", f"/api/v1/config-changes/{pending['change_id']}:approve", "u-x", claims={}
    )
    assert not_admin.status_code == 403

    approved = await _decide(api, pending["change_id"])
    assert approved.status_code == 200, approved.text
    after = (await api.request("GET", ADMIN, "u-adm", claims=_admin())).json()
    assert after["pending"] is None
    assert after["settings"]["version"] == 1
    assert after["effective"] == {
        "name": "Muster Werke",
        "tagline": "",
        "accent": "custom",
        "accent_color": "#2f9e6e",
        "accent_text": "#07070a",
        "logo_url": None,
    }
    stale = await api.request(
        "PUT", ADMIN, "u-adm", claims=_admin(), json={"accent": "blue", "version": 0}
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "branding_version_conflict"
    # Proposing what is in force already proposes nothing.
    same = await api.request(
        "PUT",
        ADMIN,
        "u-adm",
        claims=_admin(),
        json={
            "name": "Muster Werke",
            "tagline": "",
            "accent": "custom",
            "accent_custom": "#2f9e6e",
        },
    )
    assert same.status_code == 200
    assert same.json()["pending"] is None
    assert await _events(ctx) == [
        {
            "action": "update",
            "change_id": pending["change_id"],
            "changed": ["name", "tagline", "accent", "accent_custom"],
            "accent": "custom",
        }
    ]
    assert len(await _events(ctx, "config.proposed")) == 1
    assert len(await _events(ctx, "config.approved")) == 1


async def test_a_newer_proposal_supersedes_and_rejection_discards(
    api: Any, ctx: AppContext
) -> None:
    first = await api.request("PUT", ADMIN, "u-adm", claims=_admin(), json={"accent": "blue"})
    assert first.status_code == 202
    logo = await api.request(
        "PUT",
        f"{ADMIN}/logo",
        "u-two",
        claims=_admin(),
        files={"file": ("logo.png", PNG, "image/png")},
    )
    assert logo.status_code == 202, logo.text
    pending = logo.json()["pending"]
    assert pending["action"] == "logo_upload"
    assert pending["accent"] == "gold"
    stale = await _decide(api, first.json()["pending"]["change_id"], sub="u-two")
    assert stale.status_code == 409
    assert stale.json()["code"] == "not_pending"

    preview = await api.request("GET", pending["logo_url"], "u-adm", claims=_admin())
    assert preview.status_code == 200
    assert preview.content == PNG
    hidden = await api.request("GET", f"{ADMIN}/pending-logo", "u-x", claims={})
    assert hidden.status_code == 403
    public = await api.request("GET", "/api/v1/branding/logo", "u-x", claims={})
    assert public.status_code == 404

    rejected = await _decide(api, pending["change_id"], "reject", sub="u-adm")
    assert rejected.status_code == 200, rejected.text
    gone = await api.request("GET", f"{ADMIN}/pending-logo", "u-adm", claims=_admin())
    assert gone.status_code == 404
    after = (await api.request("GET", ADMIN, "u-adm", claims=_admin())).json()
    assert after["pending"] is None
    assert after["effective"]["logo_url"] is None
    assert await _events(ctx) == []
    assert [e["reason"] for e in await _events(ctx, "config.rejected")] == ["Looks wrong."]


async def test_logo_upload_serve_delete_and_reset(api: Any, ctx: AppContext) -> None:
    unsafe = await api.request(
        "PUT",
        f"{ADMIN}/logo",
        "u-adm",
        claims=_admin(),
        files={"file": ("logo.svg", SVG.replace(b"<rect", b"<script/><rect"), "image/svg+xml")},
    )
    assert unsafe.status_code == 422
    assert unsafe.json()["code"] == "branding_logo_unsafe"
    disguised = await api.request(
        "PUT",
        f"{ADMIN}/logo",
        "u-adm",
        claims=_admin(),
        files={"file": ("logo.png", b"<html></html>", "image/png")},
    )
    assert disguised.json()["code"] == "branding_logo_type"
    big = await api.request(
        "PUT",
        f"{ADMIN}/logo",
        "u-adm",
        claims=_admin(),
        files={"file": ("logo.png", PNG + b"\x00" * branding.MAX_LOGO_BYTES, "image/png")},
    )
    assert big.json()["code"] == "branding_logo_too_large"

    proposed = await _propose_and_approve(
        api, "PUT", f"{ADMIN}/logo", files={"file": ("logo.svg", SVG, "application/octet-stream")}
    )
    assert proposed.json()["pending"]["logo_media_type"] == "image/svg+xml"
    uploaded = (await api.request("GET", ADMIN, "u-adm", claims=_admin())).json()
    assert uploaded["settings"]["logo_media_type"] == "image/svg+xml"
    url = uploaded["effective"]["logo_url"]
    assert url.startswith("/api/v1/branding/logo?v=")
    served = await api.request("GET", url, "u-x", claims={})
    assert served.status_code == 200
    assert served.content == SVG
    assert served.headers["content-type"] == "image/svg+xml"
    assert served.headers["x-content-type-options"] == "nosniff"
    assert served.headers["content-security-policy"] == (
        "default-src 'none'; style-src 'unsafe-inline'; sandbox"
    )
    again = await api.request(
        "PUT",
        f"{ADMIN}/logo",
        "u-adm",
        claims=_admin(),
        files={"file": ("logo.svg", SVG, "image/svg+xml")},
    )
    assert again.status_code == 200
    assert again.json()["pending"] is None

    await _propose_and_approve(
        api, "PUT", f"{ADMIN}/logo", files={"file": ("logo.png", PNG, "image/png")}
    )
    served_png = await api.request("GET", "/api/v1/branding/logo", "u-x", claims={})
    assert served_png.headers["content-type"] == "image/png"
    assert "sandbox" not in served_png.headers["content-security-policy"]

    removal = await _propose_and_approve(api, "DELETE", f"{ADMIN}/logo")
    assert removal.json()["pending"]["logo_url"] is None
    assert (await api.request("GET", ADMIN, "u-adm", claims=_admin())).json()["effective"][
        "logo_url"
    ] is None
    nothing = await api.request("DELETE", f"{ADMIN}/logo", "u-adm", claims=_admin())
    assert nothing.status_code == 200
    await _propose_and_approve(api, "PUT", ADMIN, json={"accent": "blue"})
    await _propose_and_approve(api, "POST", f"{ADMIN}:reset")
    reset = (await api.request("GET", ADMIN, "u-adm", claims=_admin())).json()
    assert reset["effective"]["accent"] == "gold"
    assert reset["effective"]["name"] == "papaia Studio"
    actions = [event["action"] for event in await _events(ctx)]
    assert actions == ["logo_upload", "logo_upload", "logo_delete", "update", "reset"]
