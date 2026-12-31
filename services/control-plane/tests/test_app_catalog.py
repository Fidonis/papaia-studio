"""App catalog: take an app over as a draft, its origin, sources under four eyes (ADR-0116)."""

from __future__ import annotations

import base64
from typing import Any

import pytest
from sqlalchemy import select

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import AppCatalogOrigin, TrailEvent
from papaia_studio_control_plane.services import app_catalog as service
from papaia_studio_core.app_catalog import BUILTIN_CATALOG_ID, builtin_index

TEAM = "controlling"
ADMIN = "u-admin"
ADMIN_CLAIMS: dict[str, Any] = {"roles": ("platform_admin",), "person": "p-admin"}
ADMIN2 = "u-admin2"
ADMIN2_CLAIMS: dict[str, Any] = {"roles": ("platform_admin",), "person": "p-admin2"}
BASE = f"/api/v1/app-catalog/{BUILTIN_CATALOG_ID}/apps"


async def _install(flow: Any, entry: str = "defect-report", **body: Any) -> Any:
    return await flow.api.request(
        "POST",
        f"{BASE}/{entry}:install",
        flow.AUTHOR,
        claims=flow.author_claims(),
        json={"team": TEAM, **body},
    )


async def test_the_built_in_catalog_is_listed_with_requirements(flow: Any) -> None:
    response = await flow.api.request(
        "GET", "/api/v1/app-catalog", flow.AUTHOR, claims=flow.author_claims()
    )
    assert response.status_code == 200, response.text
    (catalog,) = response.json()["catalogs"]
    assert catalog["kind"] == "builtin" and catalog["available"] is True
    assert catalog["name"] == "Fidonis Mikro-Apps"
    apps = {a["id"]: a for a in catalog["apps"]}
    assert len(apps) >= 6
    assert apps["leave-request"]["requires"]["flow"] == ["leave-request"]
    assert apps["visitor-registration"]["requires"]["personal_data"] is True
    assert apps["defect-report"]["taken_over"] == []


async def test_taking_an_app_over_creates_a_private_draft_that_passes_the_checks(
    flow: Any, ctx: AppContext
) -> None:
    """End to end: pinned bundle, the upload pipeline, no blocking finding, origin recorded."""
    response = await _install(flow, name="Mängel Halle 3")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["app"]["reach"] == "private"
    assert body["app"]["name"] == "Mängel Halle 3"
    assert body["draft"] == "main"
    assert body["report"]["blocked"] is False, body["report"]["findings"]
    entry = builtin_index().app("defect-report")
    assert entry is not None
    assert body["origin"]["version"] == entry.version
    assert body["origin"]["bundle_sha256"] == entry.sha256
    app_id = body["app"]["id"]

    origin = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/catalog-origin", flow.AUTHOR, claims=flow.author_claims()
    )
    assert origin.status_code == 200, origin.text
    assert origin.json()["modified"] is False
    assert origin.json()["update_available"] is False

    # The manifest carries the new app's slug and team; the commit came in as an upload.
    files = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app_id}/drafts/main/files",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )
    assert files.status_code == 200, files.text

    # A change makes it "adapted".
    await flow.commit(app_id, {"README.md": "Angepasst"})
    adapted = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/catalog-origin", flow.AUTHOR, claims=flow.author_claims()
    )
    assert adapted.json()["modified"] is True
    # ...but the version taken over still reads as unchanged.
    at_base = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app_id}/catalog-origin",
        flow.AUTHOR,
        claims=flow.author_claims(),
        params={"commit": body["commit_sha"]},
    )
    assert at_base.json()["modified"] is False

    listed = await flow.api.request(
        "GET", "/api/v1/app-catalog", flow.AUTHOR, claims=flow.author_claims()
    )
    apps = {a["id"]: a for a in listed.json()["catalogs"][0]["apps"]}
    assert [t["app_id"] for t in apps["defect-report"]["taken_over"]] == [app_id]

    async with ctx.db.session() as session:
        events = (
            (
                await session.execute(
                    select(TrailEvent).where(TrailEvent.event_type == "draft.imported")
                )
            )
            .scalars()
            .all()
        )
    assert any("defect-report" in str(e.body) for e in events)


async def test_origin_is_hidden_from_other_people(flow: Any) -> None:
    body = (await _install(flow)).json()
    other = await flow.api.request(
        "GET",
        f"/api/v1/apps/{body['app']['id']}/catalog-origin",
        "u-zoe",
        claims=flow.author_claims("u-zoe"),
    )
    assert other.status_code == 404


async def test_an_unknown_entry_or_catalog_is_not_found(flow: Any) -> None:
    assert (await _install(flow, "no-such-app")).status_code == 404
    response = await flow.api.request(
        "POST",
        "/api/v1/app-catalog/elsewhere/apps/defect-report:install",
        flow.AUTHOR,
        claims=flow.author_claims(),
        json={"team": TEAM},
    )
    assert response.status_code == 404


async def test_a_bundle_that_does_not_match_its_hash_is_refused(
    flow: Any, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service, "builtin_bundle", lambda entry: b"PK\x05\x06" + b"\0" * 18)
    response = await _install(flow)
    assert response.status_code == 422
    assert response.json()["code"] == "catalog_hash_mismatch"
    async with ctx.db.session() as session:
        assert (await session.execute(select(AppCatalogOrigin))).first() is None


async def test_no_update_without_a_newer_version(flow: Any) -> None:
    body = (await _install(flow)).json()
    response = await flow.api.request(
        "POST",
        f"/api/v1/apps/{body['app']['id']}/catalog-origin:update",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )
    assert response.status_code == 409
    assert response.json()["code"] == "catalog_no_update"


async def test_catalog_sources_need_https_and_a_second_administrator(flow: Any) -> None:
    await flow.touch(ADMIN, **ADMIN_CLAIMS)
    await flow.touch(ADMIN2, **ADMIN2_CLAIMS)
    path = "/api/v1/config/app-catalogs/acme"
    plain = await flow.api.request(
        "PUT",
        path,
        ADMIN,
        claims=ADMIN_CLAIMS,
        json={"spec": {"url": "http://apps.example.com/index.json", "title": "Acme"}},
    )
    assert plain.status_code == 422
    put = await flow.api.request(
        "PUT",
        path,
        ADMIN,
        claims=ADMIN_CLAIMS,
        json={
            "spec": {
                "url": "https://apps.example.com/index.json",
                "title": "Acme",
                "publisher": "Acme GmbH",
                "keys": [{"public_key": base64.b64encode(b"k" * 32).decode()}],
            }
        },
    )
    assert put.status_code == 202, put.text
    change = put.json()["change_id"]
    own = await flow.api.request(
        "POST", f"/api/v1/config-changes/{change}:approve", ADMIN, claims=ADMIN_CLAIMS
    )
    assert own.status_code == 403
    approved = await flow.api.request(
        "POST", f"/api/v1/config-changes/{change}:approve", ADMIN2, claims=ADMIN2_CLAIMS
    )
    assert approved.status_code == 200, approved.text
    removal = await flow.api.request("DELETE", path, ADMIN, claims=ADMIN_CLAIMS)
    assert removal.status_code == 202, removal.text
