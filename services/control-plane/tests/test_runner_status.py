"""B-BADGE: a live release is never shown as a draft; all five status values."""

from __future__ import annotations

import typing
import uuid
from datetime import timedelta
from typing import Any

import yaml
from sqlalchemy import update

from papaia_studio_control_plane.models import Release, Review
from papaia_studio_control_plane.services.runner import ReleaseStatusName, release_status

TEAM = "controlling"
REVIEWER_CLAIMS: dict[str, Any] = {"roles": ("team_reviewer",), "qual": "Q4", "person": "p-carol"}


def _manifest(slug: str, reach: str, users: list[str] | None = None) -> str:
    visibility: dict[str, Any] = {"reach": reach}
    if users:
        visibility["users"] = users
    return yaml.safe_dump(
        {
            "apiVersion": "papaia-studio/v1",
            "kind": "App",
            "metadata": {"slug": slug, "name": slug.title(), "team": TEAM, "purpose": "Notes"},
            "spec": {
                "runtime": "static",
                "entry": "index.html",
                "visibility": visibility,
                "permissions": [],
            },
        },
        sort_keys=False,
    )


async def _released(flow: Any, slug: str, reach: str, users: list[str] | None = None) -> str:
    app = await flow.create_app(slug)
    if reach != "private":
        await flow.set_owners(app["id"])
    await flow.commit(app["id"], {"papaia-studio.yaml": _manifest(slug, reach, users)})
    response = await flow.request_release(app["id"])
    assert response.status_code == 201, response.text
    return str(app["id"])


async def _launch_status(flow: Any, slug: str) -> str:
    response = await flow.api.request(
        "GET", f"/api/v1/apps/{slug}/launch", flow.AUTHOR, claims=flow.author_claims()
    )
    assert response.status_code == 200, response.text
    return str(response.json()["status"])


async def test_private_release_is_private_not_draft(flow: Any) -> None:
    """The private app published in the full-stack flow shows "Private"."""
    await _released(flow, "notes", "private")
    assert await _launch_status(flow, "notes") == "private"
    catalog = await flow.api.request(
        "GET", "/api/v1/apps/catalog", flow.AUTHOR, claims=flow.author_claims()
    )
    assert catalog.status_code == 200, catalog.text
    assert [c["status"] for c in catalog.json()["items"]] == ["private"]


async def test_testgroup_release_is_testgroup(flow: Any) -> None:
    await _released(flow, "trial", "testgroup", users=[flow.DEPUTY])
    assert await _launch_status(flow, "trial") == "testgroup"


async def test_open_post_review_shows_review_pending(flow: Any, ctx: Any) -> None:
    """A release live under post-review is labelled as such until the review closes."""
    app_id = await _released(flow, "post", "private")
    async with ctx.db.session() as session:
        release = (
            await session.execute(
                Release.__table__.select().where(Release.app_id == uuid.UUID(app_id))
            )
        ).first()
        assert release is not None
        session.add(
            Review(
                tenant_id="acme",
                app_id=uuid.UUID(app_id),
                release_id=release.id,
                kind="post",
                tier="T",
                required_roles=["team_reviewer"],
                status="open",
                due_at=ctx.clock() + timedelta(days=14),
            )
        )
    assert await _launch_status(flow, "post") == "post_review_pending"
    async with ctx.db.session() as session:
        await session.execute(update(Review).values(status="approved"))
    assert await _launch_status(flow, "post") == "private"


async def test_reviewed_release_is_reviewed(flow: Any) -> None:
    app_id, release = await flow.shared_app_in_review("kpi-board")
    await flow.touch(flow.REVIEWER, **REVIEWER_CLAIMS)
    review = await flow.review_of(release["id"], **REVIEWER_CLAIMS)
    for action, body in (
        ("claim", {"role": "team_reviewer"}),
        ("approve", {"role": "team_reviewer", "comment": "ok"}),
    ):
        response = await flow.api.request(
            "POST",
            f"/api/v1/reviews/{review['id']}:{action}",
            flow.REVIEWER,
            claims=REVIEWER_CLAIMS,
            json=body,
        )
        assert response.status_code == 200, response.text
    assert await _launch_status(flow, "kpi-board") == "reviewed"


def test_preview_is_reserved_for_drafts() -> None:
    """``preview`` is part of the vocabulary but never the status of a release."""
    assert set(typing.get_args(ReleaseStatusName)) == {
        "private",
        "testgroup",
        "post_review_pending",
        "reviewed",
        "self_approved",
        "no_approval_needed",
        "rejected",
        "preview",
    }
    for reviewed in (True, False):
        for reach in ("private", "testgroup", "team", "org"):
            row = Release(reviewed=reviewed)
            for open_post in (True, False):
                assert release_status(row, reach, post_review_open=open_post) != "preview"


async def test_a_photo_and_offline_app_launches_with_its_media_class_and_offline_tables(
    flow: Any,
) -> None:
    """S6/C2: the launch carries what the shell needs and lists both capabilities."""
    slug = "inspection"
    manifest = yaml.safe_load(_manifest(slug, "private"))
    manifest["spec"]["permissions"] = [
        {"kind": "store", "tables": ["findings"]},
        {"kind": "media", "capture": ["photo"], "class": "internal"},
    ]
    manifest["spec"]["store"] = {
        "tables": [
            {
                "name": "findings",
                "class": "internal",
                "columns": [
                    {"name": "note", "type": "text"},
                    {"name": "photo", "type": "attachment"},
                ],
            }
        ]
    }
    manifest["spec"]["offline"] = {"tables": ["findings"]}
    app = await flow.create_app(slug)
    await flow.commit(app["id"], {"papaia-studio.yaml": yaml.safe_dump(manifest)})
    response = await flow.request_release(app["id"])
    assert response.status_code == 201, response.text
    launch = await flow.api.request(
        "GET", f"/api/v1/apps/{slug}/launch", flow.AUTHOR, claims=flow.author_claims()
    )
    assert launch.status_code == 200, launch.text
    body = launch.json()
    assert body["media_class"] == "internal"
    assert body["offline_tables"] == ["findings"]
    assert "media:photo" in body["granted_scopes"]
    assert "offline:findings" in body["granted_scopes"]
    kinds = {item["kind"] for item in body["data_access"]}
    assert {"media", "offline"} <= kinds


async def test_an_app_without_photos_has_no_media_class(flow: Any) -> None:
    await _released(flow, "plain", "private")
    response = await flow.api.request(
        "GET", "/api/v1/apps/plain/launch", flow.AUTHOR, claims=flow.author_claims()
    )
    assert response.json()["media_class"] is None
    assert response.json()["offline_tables"] == []


# --- home screen (ADR-0105) ------------------------------------------------------------------


async def _web_app_manifest(flow: Any, ref: str, sub: str, claims: dict[str, Any]) -> Any:
    return await flow.api.request(
        "GET", f"/api/v1/apps/{ref}/manifest.webmanifest", sub, claims=claims
    )


async def test_an_app_has_its_own_web_app_manifest(flow: Any) -> None:
    """Name, symbol and colour are the author's; id, start and scope are the app's alone."""
    manifest = yaml.safe_load(_manifest("orders", "private"))
    manifest["spec"]["home_screen"] = {"name": "Aufträge", "icon": "truck", "color": "teal"}
    app = await flow.create_app("orders")
    await flow.commit(app["id"], {"papaia-studio.yaml": yaml.safe_dump(manifest)})
    assert (await flow.request_release(app["id"])).status_code == 201
    response = await _web_app_manifest(flow, "orders", flow.AUTHOR, flow.author_claims())
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/manifest+json"
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["name"] == body["short_name"] == "Aufträge"
    assert body["id"] == f"/run/{app['id']}"
    # The slash keeps the scope apart from an app whose slug only starts the same.
    assert body["start_url"] == body["scope"] == "/a/orders/"
    assert body["display"] == "standalone"
    assert body["theme_color"] == "#0f6b66"
    assert {(i["sizes"], i["purpose"]) for i in body["icons"]} == {
        (size, purpose) for size in ("192x192", "512x512") for purpose in ("any", "maskable")
    }
    assert body["icons"][0]["src"] == "/gw/v1/home-screen-icons/truck-teal-192.png"
    launch = await flow.api.request(
        "GET", "/api/v1/apps/orders/launch", flow.AUTHOR, claims=flow.author_claims()
    )
    assert launch.json()["home_screen"] == {"name": "Aufträge", "icon": "truck", "color": "teal"}


async def test_an_app_without_a_choice_gets_its_name_and_the_defaults(flow: Any) -> None:
    app_id = await _released(flow, "plain", "private")
    body = (await _web_app_manifest(flow, app_id, flow.AUTHOR, flow.author_claims())).json()
    assert body["name"] == "Plain"
    assert body["icons"][0]["src"].endswith("/layout-grid-navy-192.png")


async def test_a_web_app_manifest_does_not_reveal_an_app(flow: Any) -> None:
    """A hidden app, one without a release and an unknown one answer alike."""
    await _released(flow, "secret-plan", "private")
    await flow.create_app("only-a-draft")
    stranger = {"groups": ("logistics",)}
    hidden = await _web_app_manifest(flow, "secret-plan", "u-stranger", stranger)
    unknown = await _web_app_manifest(flow, "no-such-app", "u-stranger", stranger)
    draft = await _web_app_manifest(flow, "only-a-draft", flow.AUTHOR, flow.author_claims())
    assert hidden.status_code == unknown.status_code == draft.status_code == 404

    def told(response: Any) -> dict[str, Any]:
        return {k: v for k, v in response.json().items() if k not in {"instance", "request_id"}}

    assert told(hidden) == told(unknown)
    assert "secret" not in hidden.text.replace("/apps/secret-plan/", "").lower()
    nobody = await flow.api.request("GET", "/api/v1/apps/secret-plan/manifest.webmanifest")
    assert nobody.status_code == 401


async def test_reading_the_web_app_manifest_is_no_use_of_the_app(flow: Any) -> None:
    await _released(flow, "quiet", "private")
    await _web_app_manifest(flow, "quiet", flow.AUTHOR, flow.author_claims())
    mine = await flow.api.request(
        "GET", "/api/v1/me/apps", flow.AUTHOR, claims=flow.author_claims()
    )
    assert mine.json()["recent"] == []
