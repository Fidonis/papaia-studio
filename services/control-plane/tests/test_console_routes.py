"""Console routes added in ADR-0023: launch, catalog, builder, problem reports, operations."""

from __future__ import annotations

import base64
import hashlib
import json
import uuid
from typing import Any

import pytest
import yaml
from sqlalchemy import event, select

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import PersonalApp
from papaia_studio_control_plane.services import lifecycle, personal_apps
from papaia_studio_core.checks import block_app
from papaia_studio_core.screens import derive_manifest_spec

TEAM = "controlling"
Flow = Any


def b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def manifest_yaml(
    slug: str, *, reach: str = "team", permissions: list[dict[str, Any]] | None = None
) -> str:
    """Same manifest as the shared fixture (team reach, ``open-orders`` view)."""
    visibility: dict[str, Any] = {"reach": reach}
    if reach == "team":
        visibility["groups"] = [TEAM]
    return yaml.safe_dump(
        {
            "apiVersion": "papaia-studio/v1",
            "kind": "App",
            "metadata": {"slug": slug, "name": slug.title(), "team": TEAM, "purpose": "KPIs"},
            "spec": {
                "runtime": "static",
                "entry": "index.html",
                "visibility": visibility,
                "permissions": permissions
                if permissions is not None
                else [{"kind": "view", "view": "open-orders"}],
            },
        },
        sort_keys=False,
    )


VIEWER = "u-viewer"
VIEWER_CLAIMS: dict[str, Any] = {"groups": (TEAM,), "person": "p-viewer"}
REVIEWER_CLAIMS: dict[str, Any] = {"roles": ("team_reviewer",), "qual": "Q4", "person": "p-carol"}


async def released_app(flow: Flow, slug: str = "kpi-board") -> tuple[str, dict[str, Any]]:
    """A team app whose first release was reviewed and promoted."""
    app_id, release = await flow.shared_app_in_review(slug)
    await flow.touch(flow.REVIEWER, **REVIEWER_CLAIMS)
    review = await flow.review_of(release["id"], **REVIEWER_CLAIMS)
    # the queue names the app so a reviewer knows what they decide on
    assert review["app_slug"] == slug and review["app_name"] == slug.title()
    assert review["claimed_by_me"] is False and review["decisions"] == []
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
        assert response.json()["claimed_by_me"] is True
    decided = response.json()["decisions"]
    assert [(d["role"], d["decision"]) for d in decided] == [("team_reviewer", "approve")]
    assert "approver_sub" not in decided[0]
    return app_id, release


async def test_launch_descriptor_matches_policy(flow: Flow) -> None:
    app_id, release = await released_app(flow)
    await flow.touch(VIEWER, **VIEWER_CLAIMS)
    response = await flow.api.request(
        "GET", "/api/v1/apps/kpi-board/launch", VIEWER, claims=VIEWER_CLAIMS
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["app_id"] == app_id
    assert body["release_id"] == release["id"]
    assert body["status"] == "reviewed"
    assert body["bundle_path"] == f"/a/acme/{release['digest']}/index.html"
    assert body["bundle_url"] is None
    assert body["frame_policy"]["network"] == "none"
    assert "allow-same-origin" not in body["frame_policy"]["sandbox"]
    assert body["granted_scopes"] == ["view:open-orders"]
    item = body["data_access"][0]
    assert item["kind"] == "view" and item["granted"] and item["label"] == "open-orders"
    assert body["session_label_ceiling"] == "internal"
    assert body["killed"] is None and body["signature"]
    # without tenant settings every external link is refused (ADR-0010)
    assert body["link_policy"] == {"allow_hosts": [], "allow_unlisted": False}

    # by id too, and the signature verifies through the internal route
    by_id = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/launch", VIEWER, claims=VIEWER_CLAIMS
    )
    assert by_id.status_code == 200
    verify = {
        "tenant": "acme",
        "sub": VIEWER,
        "app_id": app_id,
        "release_id": release["id"],
        "digest": body["digest"],
        "granted_scopes": body["granted_scopes"],
        "expires_at": body["expires_at"],
        "signature": body["signature"],
    }
    ok = await flow.api.client.post(
        "/internal/v1/launch-descriptors:verify",
        json=verify,
        headers={"Authorization": "Bearer " + "i" * 40},
    )
    assert ok.json() == {"valid": True, "reason": "ok"}
    tampered = await flow.api.client.post(
        "/internal/v1/launch-descriptors:verify",
        json={**verify, "granted_scopes": [*body["granted_scopes"], "export:csv"]},
        headers={"Authorization": "Bearer " + "i" * 40},
    )
    assert tampered.json()["reason"] == "bad_signature"

    # someone outside the team does not learn that the app exists
    outsider = await flow.api.request(
        "GET", "/api/v1/apps/kpi-board/launch", "u-out", claims={"groups": ("sales",)}
    )
    assert outsider.status_code == 404
    unknown = await flow.api.request(
        "GET", "/api/v1/apps/nope/launch", VIEWER, claims=VIEWER_CLAIMS
    )
    assert unknown.status_code == 404


async def test_launch_hides_denied_resource_names(flow: Flow) -> None:
    await released_app(flow)
    # a viewer in the team but without the view's group: the view has no
    # required groups, so restrict reach through a kill switch instead
    admin = {"roles": ("killswitch",), "person": "p-k1"}
    await flow.touch("u-k1", **admin)
    switch = await flow.api.request(
        "POST",
        "/api/v1/killswitches",
        "u-k1",
        claims=admin,
        json={"level": "view", "target": "open-orders", "reason": "Leak suspected in view"},
    )
    assert switch.status_code == 201, switch.text
    await flow.touch(VIEWER, **VIEWER_CLAIMS)
    body = (
        await flow.api.request("GET", "/api/v1/apps/kpi-board/launch", VIEWER, claims=VIEWER_CLAIMS)
    ).json()
    item = body["data_access"][0]
    assert item["granted"] is False
    assert item["label"] is None and item["scope"] is None
    assert item["reason_code"] == "killed"
    assert body["granted_scopes"] == []
    assert body["session_label_ceiling"] == "public"


async def test_killed_app_launch_has_no_bundle(flow: Flow) -> None:
    app_id, _ = await released_app(flow)
    admin = {"roles": ("killswitch",), "person": "p-k1"}
    await flow.touch("u-k1", **admin)
    impact = await flow.api.request(
        "POST",
        "/api/v1/killswitches:preview",
        "u-k1",
        claims=admin,
        json={"level": "app", "target": app_id},
    )
    assert impact.status_code == 200, impact.text
    assert impact.json()["total_apps"] == 1
    assert impact.json()["apps"][0]["slug"] == "kpi-board"
    assert impact.json()["users"] is None  # below k
    switch = await flow.api.request(
        "POST",
        "/api/v1/killswitches",
        "u-k1",
        claims=admin,
        json={"level": "app", "target": app_id, "reason": "Stop the app now"},
    )
    assert switch.status_code == 201
    body = (
        await flow.api.request(
            "GET", "/api/v1/apps/kpi-board/launch", flow.AUTHOR, claims=flow.author_claims()
        )
    ).json()
    assert body["killed"]["level"] == "app"
    assert body["bundle_path"] is None


async def test_catalog_facets_similar_and_views(flow: Flow) -> None:
    await released_app(flow)
    await flow.touch(VIEWER, **VIEWER_CLAIMS)
    facets = await flow.api.request("GET", "/api/v1/apps/facets", VIEWER, claims=VIEWER_CLAIMS)
    assert facets.status_code == 200, facets.text
    assert facets.json()["teams"] == [TEAM]
    assert facets.json()["data_sources"] == ["open-orders"]
    assert facets.json()["tiers"] == ["T"]
    similar = await flow.api.request(
        "GET", "/api/v1/apps/similar", VIEWER, claims=VIEWER_CLAIMS, params={"purpose": "Kpi board"}
    )
    assert similar.status_code == 200, similar.text
    assert similar.json()["items"][0]["slug"] == "kpi-board"
    assert "kpi" in similar.json()["items"][0]["matched_terms"]
    assert similar.json()["items"][0]["features"] == []
    none = await flow.api.request(
        "GET", "/api/v1/apps/similar", VIEWER, claims=VIEWER_CLAIMS, params={"purpose": "a b"}
    )
    assert none.json()["items"] == []
    catalog = await flow.api.request(
        "GET", "/api/v1/apps", VIEWER, claims=VIEWER_CLAIMS, params={"view": "catalog"}
    )
    assert [a["slug"] for a in catalog.json()["items"]] == ["kpi-board"]
    cards = await flow.api.request("GET", "/api/v1/apps/catalog", VIEWER, claims=VIEWER_CLAIMS)
    assert cards.json()["items"][0]["features"] == []
    mine = await flow.api.request(
        "GET", "/api/v1/apps", VIEWER, claims=VIEWER_CLAIMS, params={"view": "mine"}
    )
    assert mine.json()["items"] == []
    by_slug = await flow.api.request(
        "GET",
        "/api/v1/apps",
        flow.AUTHOR,
        claims=flow.author_claims(),
        params={"slug": "kpi-board", "q": "kpi"},
    )
    assert len(by_slug.json()["items"]) == 1
    outsider = await flow.api.request("GET", "/api/v1/apps/facets", "u-out", claims={})
    assert outsider.json()["teams"] == []


STARTUP = """import { studio } from "./vendor/papaia-studio-sdk/index.js";
import { bootBlockApp } from "./vendor/papaia-studio-blocks/blocks.js";
import screens from "./app.screens.js";
const root = document.getElementById("app") ?? document.body;
void bootBlockApp({ root, client: studio, screens, modules: {} });
"""


async def test_a_display_app_that_writes_and_records_is_not_released(flow: Flow) -> None:
    """The word ``display`` in the screens file alone promises nothing (ADR-0089)."""
    screens = {
        "version": 1,
        "display": {},
        "tables": [{"name": "notes", "columns": [{"name": "text", "type": "text"}]}],
        "screens": [
            {
                "id": "main",
                "title": "Main",
                "blocks": [
                    {
                        "id": "f",
                        "type": "form",
                        "table": "notes",
                        "fields": [{"column": "text"}],
                    }
                ],
            }
        ],
    }
    permissions = [
        {"kind": "export", "formats": ["csv"]},
        {"kind": "media", "capture": ["speech"], "class": "internal"},
    ]
    app = await flow.create_app("wall")
    await flow.commit(
        app["id"],
        {
            "papaia-studio.yaml": manifest_yaml("wall", reach="private", permissions=permissions),
            "app.screens.json": json.dumps(screens),
            "app.js": "studio.store.insert('notes', { text: 'x' });",
        },
    )
    refused = await flow.request_release(app["id"])
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "checks_blocked"
    assert "screens.invalid" in {f["code"] for f in refused.json()["findings"]}


async def test_catalog_and_records_tell_what_kind_of_app_it_is(
    flow: Flow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Show-only and voice apps are marked, and speech is in the records of processing."""
    runtime = {
        "vendor/papaia-studio-blocks/blocks.js": "export const bootBlockApp = () => undefined;",
        "vendor/papaia-studio-sdk/index.js": "export const studio = {};",
    }
    known = {p: frozenset({hashlib.sha384(c.encode()).hexdigest()}) for p, c in runtime.items()}
    monkeypatch.setattr(block_app, "runtime_files", lambda: known)
    await flow.register_view()
    text = {"id": "t", "type": "text", "text": "Hello"}
    parts: dict[str, dict[str, Any]] = {
        "wall": {"display": {}},
        "round": {"voice": {}},
        "plain": {},
        # A display by name, with code of its own next to the runtime: no promise.
        "mixed": {"display": {}},
    }
    for slug, part in parts.items():
        screens = {
            "version": 1,
            "screens": [{"id": "main", "title": "Main", "blocks": [text]}],
            **part,
        }
        permissions = derive_manifest_spec(screens)["permissions"]
        app = await flow.create_app(slug)
        await flow.commit(
            app["id"],
            {
                "papaia-studio.yaml": manifest_yaml(slug, reach="private", permissions=permissions),
                "app.screens.json": json.dumps(screens),
                "app.screens.js": f"export default {json.dumps(screens)};\n",
                "index.html": '<script type="module" src="app.js"></script>',
                "app.js": STARTUP + ("studio.ui.notify('x');" if slug == "mixed" else ""),
                **runtime,
            },
        )
        released = await flow.request_release(app["id"])
        assert released.status_code == 201, released.text
    cards = await flow.api.request(
        "GET", "/api/v1/apps/catalog", flow.AUTHOR, claims=flow.author_claims()
    )
    assert {c["slug"]: c["features"] for c in cards.json()["items"]} == {
        "wall": ["display"],
        "round": ["voice"],
        "plain": [],
        "mixed": [],
    }
    records = await flow.api.request(
        "GET", "/api/v1/exports/vvt", "u-aud", claims={"roles": ("auditor",)}
    )
    assert records.status_code == 200, records.text
    (record,) = records.json()
    assert record["record_id"] == "app:round"
    assert record["personal_data_categories"] == ["voice recording (not stored)"]
    assert record["third_country_transfer"] == "to be completed by the DPO"
    assert record["processors_and_locations"] == [
        "speech recognition (backend to be completed by the DPO)"
    ]


async def test_problem_reports(flow: Flow) -> None:
    app_id, _ = await released_app(flow)
    await flow.touch(VIEWER, **VIEWER_CLAIMS)
    receipt = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/problem-reports",
        VIEWER,
        claims=VIEWER_CLAIMS,
        json={"category": "suspicious", "message": "Shows data of other team", "inner_path": "/x"},
    )
    assert receipt.status_code == 201, receipt.text
    code = receipt.json()["support_code"]
    assert code.startswith("TY-")
    listing = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/problem-reports", flow.AUTHOR, claims=flow.author_claims()
    )
    assert listing.status_code == 200
    item = listing.json()["items"][0]
    assert item["message"] == "Shows data of other team"
    assert item["status"] == "open"
    viewer_list = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/problem-reports", VIEWER, claims=VIEWER_CLAIMS
    )
    assert viewer_list.status_code == 404
    resolved = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/problem-reports/{item['id']}:resolve",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )
    assert resolved.json()["status"] == "resolved"
    again = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/problem-reports/{item['id']}:resolve",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )
    assert again.status_code == 409
    # the suspicious report raised a security event
    admin = {"roles": ("platform_admin",)}
    events = await flow.api.request("GET", "/api/v1/admin/security-events", "u-admin", claims=admin)
    assert events.json()["items"][0]["kind"] == "problem_report.suspicious"
    outsider = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/problem-reports",
        "u-out",
        claims={},
        json={"category": "other", "message": "hello"},
    )
    assert outsider.status_code == 404


async def test_builder_files_commits_and_preview(flow: Flow) -> None:  # noqa: PLR0915 (one scenario)
    await flow.register_view()
    app = await flow.create_app("kpi-board")
    app_id = app["id"]
    claims = flow.author_claims()
    draft = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/drafts/current", flow.AUTHOR, claims=claims
    )
    assert draft.status_code == 200, draft.text
    head = draft.json()["commit_id"]
    assert draft.json()["id"] == "main"
    assert any(f["path"] == "papaia-studio.yaml" for f in draft.json()["files"])

    content = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app_id}/drafts/main/files",
        flow.AUTHOR,
        claims=claims,
        params={"path": "papaia-studio.yaml"},
    )
    assert content.status_code == 200
    assert "kpi-board" in content.json()["content"]
    listing = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/drafts/main/files", flow.AUTHOR, claims=claims
    )
    assert listing.json()["commit_id"] == head
    missing = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/drafts/main/files/nope.txt", flow.AUTHOR, claims=claims
    )
    assert missing.status_code == 404

    saved = await flow.api.request(
        "PUT",
        f"/api/v1/apps/{app_id}/drafts/current/files",
        flow.AUTHOR,
        claims=claims,
        params={"path": "papaia-studio.yaml"},
        json={"content": manifest_yaml("kpi-board"), "base_commit_id": head, "note": "manifest"},
    )
    assert saved.status_code == 200, saved.text
    second = saved.json()["sha"]
    stale = await flow.api.request(
        "PUT",
        f"/api/v1/apps/{app_id}/drafts/current/files",
        flow.AUTHOR,
        claims=claims,
        params={"path": "a.txt"},
        json={"content_b64": b64("x"), "base_commit_id": head},
    )
    assert stale.status_code == 409

    data = b"<h1>hi</h1>"
    cli = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/drafts/main/commits",
        flow.AUTHOR,
        claims=claims,
        json={
            "parent": second,
            "message": "page",
            "source": "cli",
            "changes": [
                {
                    "path": "index.html",
                    "op": "put",
                    "content_b64": base64.b64encode(data).decode(),
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            ],
        },
    )
    assert cli.status_code == 201, cli.text
    third = cli.json()["sha"]
    assert cli.json()["via"] == "cli"
    bad = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/drafts/main/commits",
        flow.AUTHOR,
        claims=claims,
        json={
            "parent": third,
            "message": "x",
            "changes": [{"path": "a", "op": "put", "content_b64": b64("a"), "sha256": "0" * 64}],
        },
    )
    assert bad.status_code == 422
    assert bad.json()["code"] == "checksum_mismatch"

    one = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/drafts/main/files/index.html", flow.AUTHOR, claims=claims
    )
    assert base64.b64decode(one.json()["content_b64"]) == data
    bundle = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/drafts/main/bundle", flow.AUTHOR, claims=claims
    )
    assert {f["path"] for f in bundle.json()["files"]} >= {"index.html", "papaia-studio.yaml"}

    diff = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/commits/{third}/diff", flow.AUTHOR, claims=claims
    )
    assert diff.status_code == 200
    changed = diff.json()["files"][0]
    assert changed["path"] == "index.html" and changed["status"] == "modified"
    lines = [line for hunk in changed["hunks"] for line in hunk["lines"]]
    assert {"op": "+", "text": "<h1>hi</h1>"} in lines

    restored = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/commits/{second}:restore",
        flow.AUTHOR,
        claims=claims,
        json={"note": "undo page"},
    )
    assert restored.status_code == 201, restored.text
    after = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/drafts/main/files", flow.AUTHOR, claims=claims
    )
    restored_page = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/drafts/main/files/index.html", flow.AUTHOR, claims=claims
    )
    assert base64.b64decode(restored_page.json()["content_b64"]) != data
    assert after.json()["commit_id"] == restored.json()["sha"]
    nothing = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/commits/{second}:restore",
        flow.AUTHOR,
        claims=claims,
        json={"note": "again"},
    )
    assert nothing.status_code == 409

    preview = await flow.api.request(
        "POST", f"/api/v1/apps/{app_id}/drafts/main/preview", flow.AUTHOR, claims=claims
    )
    assert preview.status_code == 201, preview.text
    preview_id = preview.json()["release_id"].removeprefix("preview-")
    doc = await flow.api.client.get(
        f"/internal/v1/tenants/acme/previews/{preview_id}",
        headers={"Authorization": "Bearer " + "i" * 40},
    )
    assert doc.status_code == 200
    assert doc.json()["demo_data_only"] is True
    assert doc.json()["created_by"] == flow.AUTHOR

    # other people never see drafts
    await flow.touch(VIEWER, **VIEWER_CLAIMS)
    hidden = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/drafts/current", VIEWER, claims=VIEWER_CLAIMS
    )
    assert hidden.status_code == 404
    reserved = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/drafts",
        flow.AUTHOR,
        claims=claims,
        json={"name": "current"},
    )
    assert reserved.status_code == 422


async def test_publish_preview(flow: Flow) -> None:
    await flow.register_view()
    app = await flow.create_app("kpi-board")
    await flow.set_owners(app["id"])
    await flow.commit(app["id"], {"papaia-studio.yaml": manifest_yaml("kpi-board")})
    claims = flow.author_claims()
    preview = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app['id']}/drafts/current/publish-preview",
        flow.AUTHOR,
        claims=claims,
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["tier"] == "T"
    assert body["outcome"] == "review"
    assert body["approvers"] == ["team_reviewer"]
    assert body["authorization"]["allowed"] is True
    assert body["data_sheet"]["sources"] == ["view:open-orders"]
    assert any(c["subject"] == "view:open-orders" for c in body["capability_diff"])
    # nothing was written
    releases = await flow.api.request(
        "GET", f"/api/v1/apps/{app['id']}/releases", flow.AUTHOR, claims=claims
    )
    assert releases.json()["items"] == []
    # a Q1 author is refused, and sees why instead of an error
    weak = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app['id']}/drafts/current/publish-preview",
        flow.AUTHOR,
        claims=flow.author_claims(qual="Q1"),
    )
    assert weak.status_code == 200
    assert weak.json()["authorization"]["allowed"] is False
    assert weak.json()["outcome"] == "blocked"


async def test_publish_preview_without_manifest(flow: Flow) -> None:
    app = await flow.create_app("bare-app")
    claims = flow.author_claims()
    await flow.commit(app["id"], {"papaia-studio.yaml": "not: [valid"})
    response = await flow.api.request(
        "GET", f"/api/v1/apps/{app['id']}/drafts/main/publish-preview", flow.AUTHOR, claims=claims
    )
    assert response.status_code == 200
    assert response.json()["outcome"] == "blocked"
    assert response.json()["authorization"]["reason_code"] == "invalid_manifest"
    preview = await flow.api.request(
        "POST", f"/api/v1/apps/{app['id']}/drafts/main/preview", flow.AUTHOR, claims=claims
    )
    assert preview.status_code == 422


async def test_launch_carries_tenant_link_policy(flow: Flow) -> None:
    await released_app(flow)
    admin, admin_claims = "u-platform", {"roles": ("platform_admin",)}
    await flow.touch(admin, **admin_claims)
    bad = await flow.api.request(
        "PUT",
        "/api/v1/admin/settings",
        admin,
        claims=admin_claims,
        json={"link_allow_hosts": ["https://evil.example/path"]},
    )
    assert bad.status_code == 422, bad.text
    saved = await flow.api.request(
        "PUT",
        "/api/v1/admin/settings",
        admin,
        claims=admin_claims,
        json={"link_allow_hosts": ["docs.example.com", "*.intranet.example"]},
    )
    # New link hosts open a way out of the platform: a second administrator
    # approves them (ADR-0030); until then nothing changes.
    assert saved.status_code == 202, saved.text
    change_id = saved.json()["pending_change_id"]
    assert saved.json()["settings"]["link_allow_hosts"] == []
    own = await flow.api.request(
        "POST", f"/api/v1/config-changes/{change_id}:approve", admin, claims=admin_claims
    )
    assert own.status_code == 403, own.text
    second = "u-platform-2"
    await flow.touch(second, **admin_claims)
    approved = await flow.api.request(
        "POST", f"/api/v1/config-changes/{change_id}:approve", second, claims=admin_claims
    )
    assert approved.status_code == 200, approved.text
    await flow.touch(VIEWER, **VIEWER_CLAIMS)
    response = await flow.api.request(
        "GET", "/api/v1/apps/kpi-board/launch", VIEWER, claims=VIEWER_CLAIMS
    )
    assert response.status_code == 200, response.text
    assert response.json()["link_policy"] == {
        "allow_hosts": ["docs.example.com", "*.intranet.example"],
        "allow_unlisted": False,
    }


async def test_catalog_cards_filters_and_page_tokens(flow: Flow) -> None:
    await released_app(flow)
    await released_app(flow, "kpi-archive")
    await flow.touch(VIEWER, **VIEWER_CLAIMS)

    async def catalog(**params: Any) -> Any:
        response = await flow.api.request(
            "GET", "/api/v1/apps/catalog", VIEWER, claims=VIEWER_CLAIMS, params=params
        )
        assert response.status_code == 200, response.text
        return response.json()

    everything = await catalog()
    assert [a["slug"] for a in everything["items"]] == ["kpi-archive", "kpi-board"]
    card = everything["items"][1]
    assert card["status"] == "reviewed" and card["tier"] == "T"
    assert card["purpose"] == "KPIs" and card["team"] == TEAM
    # cards carry a display name at most, never subject ids or resource names
    assert "owners" not in card and "data_sources" not in card
    assert card["owner"] is None or set(card["owner"]) == {"display_name"}

    first = await catalog(limit=1)
    assert [a["slug"] for a in first["items"]] == ["kpi-archive"]
    second = await catalog(limit=1, page_token=first["next_page_token"])
    assert [a["slug"] for a in second["items"]] == ["kpi-board"]
    assert second["next_page_token"] is None

    assert [a["slug"] for a in (await catalog(q="board"))["items"]] == ["kpi-board"]
    # word-based search (ADR-0063): any order, every word required, typos tolerated
    assert [a["slug"] for a in (await catalog(q="BOARD kpi"))["items"]] == ["kpi-board"]
    assert [a["slug"] for a in (await catalog(q="bord"))["items"]] == ["kpi-board"]
    assert (await catalog(q="board archive"))["items"] == []
    ranked = await catalog(q="kpi", limit=1)
    assert [a["slug"] for a in ranked["items"]] == ["kpi-archive"]
    rest = await catalog(q="kpi", limit=1, page_token=ranked["next_page_token"])
    assert [a["slug"] for a in rest["items"]] == ["kpi-board"]

    async def suggestion(user: str, claims: dict[str, Any], q: str) -> Any:
        response = await flow.api.request(
            "GET", "/api/v1/apps/catalog/suggestion", user, claims=claims, params={"q": q}
        )
        assert response.status_code == 200, response.text
        return response.json()["suggestion"]

    assert (await catalog(q="brd"))["items"] == []
    assert await suggestion(VIEWER, VIEWER_CLAIMS, "brd") == "Board"
    assert await suggestion(VIEWER, VIEWER_CLAIMS, "board") is None
    # words of apps the caller cannot open are never suggested
    assert await suggestion("u-out", {"groups": ("sales",)}, "brd") is None
    assert len((await catalog(data_source="open-orders"))["items"]) == 2
    assert (await catalog(data_source="payroll"))["items"] == []
    assert len((await catalog(team=TEAM, tier="T", purpose="KPIs"))["items"]) == 2
    assert (await catalog(data_class="special"))["items"] == []

    bad = await flow.api.request(
        "GET",
        "/api/v1/apps/catalog",
        VIEWER,
        claims=VIEWER_CLAIMS,
        params={"page_token": "not-a-token"},
    )
    assert bad.status_code == 400
    # a filter value never reveals an app the caller cannot open
    outsider = await flow.api.request(
        "GET",
        "/api/v1/apps/catalog",
        "u-out",
        claims={"groups": ("sales",)},
        params={"q": "kpi"},
    )
    assert outsider.json()["items"] == []


# ---------------------------------------------------------------------------
# Favourites and recently used apps (ADR-0063): only the person, no usage log,
# no oracle.
# ---------------------------------------------------------------------------

OTHER = "u-viewer-2"
OTHER_CLAIMS: dict[str, Any] = {"groups": ("controlling",), "person": "p-viewer-2"}
OUTSIDER = "u-out"
OUTSIDER_CLAIMS: dict[str, Any] = {"groups": ("sales",)}


async def _lists(flow: Flow, sub: str, claims: dict[str, Any]) -> dict[str, list[str]]:
    response = await flow.api.request("GET", "/api/v1/me/apps", sub, claims=claims)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"favourites", "recent"}
    for item in body["favourites"] + body["recent"]:
        # just enough for a link: no owners, counts, times or subjects
        assert set(item) == {"id", "slug", "name", "team"}
    return {kind: [item["slug"] for item in body[kind]] for kind in ("favourites", "recent")}


async def _star(flow: Flow, method: str, app_id: str, sub: str, claims: dict[str, Any]) -> Any:
    return await flow.api.request(method, f"/api/v1/me/favourites/{app_id}", sub, claims=claims)


async def test_favourites_belong_to_one_person(flow: Flow) -> None:
    board_id, _ = await released_app(flow)
    archive_id, _ = await released_app(flow, "kpi-archive")
    for sub, claims in (
        (VIEWER, VIEWER_CLAIMS),
        (OTHER, OTHER_CLAIMS),
        (OUTSIDER, OUTSIDER_CLAIMS),
    ):
        await flow.touch(sub, **claims)

    assert await _lists(flow, VIEWER, VIEWER_CLAIMS) == {"favourites": [], "recent": []}
    for app_id in (board_id, archive_id, board_id):  # idempotent
        assert (await _star(flow, "PUT", app_id, VIEWER, VIEWER_CLAIMS)).status_code == 204
    assert await _lists(flow, VIEWER, VIEWER_CLAIMS) == {
        "favourites": ["kpi-archive", "kpi-board"],
        "recent": [],
    }
    # another person sees nothing of it
    assert await _lists(flow, OTHER, OTHER_CLAIMS) == {"favourites": [], "recent": []}

    # an app the caller cannot open, and an unknown id, answer the same 404
    hidden = await _star(flow, "PUT", board_id, OUTSIDER, OUTSIDER_CLAIMS)
    unknown = await _star(flow, "PUT", str(uuid.uuid4()), OUTSIDER, OUTSIDER_CLAIMS)
    assert hidden.status_code == unknown.status_code == 404
    assert hidden.json()["detail"] == unknown.json()["detail"]

    assert (await _star(flow, "DELETE", board_id, VIEWER, VIEWER_CLAIMS)).status_code == 204
    assert (await _star(flow, "DELETE", board_id, VIEWER, VIEWER_CLAIMS)).status_code == 204
    assert (await _lists(flow, VIEWER, VIEWER_CLAIMS))["favourites"] == ["kpi-archive"]


async def test_the_catalog_asks_the_database_as_often_for_many_apps_as_for_one(
    flow: Flow, ctx: AppContext
) -> None:
    """A page opens the catalog, its filters and the own lists at once; each reads every app."""
    statements = 0

    def count(*_: Any) -> None:
        nonlocal statements
        statements += 1

    async def asked(path: str) -> tuple[int, Any]:
        nonlocal statements
        statements = 0
        answer = await flow.api.request("GET", path, VIEWER, claims=VIEWER_CLAIMS)
        assert answer.status_code == 200, answer.text
        return statements, answer.json()

    paths = ("/api/v1/apps/catalog", "/api/v1/apps/facets", "/api/v1/me/apps")
    await released_app(flow)
    await flow.touch(VIEWER, **VIEWER_CLAIMS)
    event.listen(ctx.db.engine.sync_engine, "before_cursor_execute", count)
    try:
        before = {path: (await asked(path))[0] for path in paths}
        for number in range(3):
            await released_app(flow, f"kpi-{number}")
        for path in paths:
            found, body = await asked(path)
            assert found == before[path], path
        assert len((await asked(paths[0]))[1]["items"]) == 4  # noqa: PLR2004
    finally:
        event.remove(ctx.db.engine.sync_engine, "before_cursor_execute", count)


async def test_recent_apps_follow_launches_without_times(flow: Flow, ctx: AppContext) -> None:
    await released_app(flow)
    await released_app(flow, "kpi-archive")
    await flow.touch(VIEWER, **VIEWER_CLAIMS)
    for slug in ("kpi-board", "kpi-archive", "kpi-board"):
        launched = await flow.api.request(
            "GET", f"/api/v1/apps/{slug}/launch", VIEWER, claims=VIEWER_CLAIMS
        )
        assert launched.status_code == 200, launched.text
    assert (await _lists(flow, VIEWER, VIEWER_CLAIMS))["recent"] == ["kpi-board", "kpi-archive"]

    # one row per app and person, no timestamp column at all
    async with ctx.db.session() as session:
        rows = (await session.execute(select(PersonalApp))).scalars().all()
    assert len(rows) == 2  # noqa: PLR2004
    assert not any(hasattr(row, name) for row in rows for name in ("used_at", "created_at"))

    my_data = await flow.api.request("GET", "/api/v1/me/data", VIEWER, claims=VIEWER_CLAIMS)
    assert my_data.status_code == 200, my_data.text
    assert my_data.json()["recent_apps"] == 2  # noqa: PLR2004
    assert my_data.json()["favourite_apps"] == 0

    cleared = await flow.api.request(
        "DELETE", "/api/v1/me/recent-apps", VIEWER, claims=VIEWER_CLAIMS
    )
    assert cleared.status_code == 204
    assert (await _lists(flow, VIEWER, VIEWER_CLAIMS))["recent"] == []


async def test_recent_list_is_trimmed(
    flow: Flow, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    await released_app(flow)
    await released_app(flow, "kpi-archive")
    await flow.touch(VIEWER, **VIEWER_CLAIMS)
    monkeypatch.setattr(personal_apps, "MAX_RECENT", 1)
    for slug in ("kpi-board", "kpi-archive"):
        launched = await flow.api.request(
            "GET", f"/api/v1/apps/{slug}/launch", VIEWER, claims=VIEWER_CLAIMS
        )
        assert launched.status_code == 200, launched.text
    async with ctx.db.session() as session:
        rows = (await session.execute(select(PersonalApp))).scalars().all()
    assert len(rows) == 1
    assert (await _lists(flow, VIEWER, VIEWER_CLAIMS))["recent"] == ["kpi-archive"]


async def test_leavers_lose_their_lists(flow: Flow, ctx: AppContext) -> None:
    app_id, _ = await released_app(flow)
    await flow.touch(VIEWER, **VIEWER_CLAIMS)
    assert (await _star(flow, "PUT", app_id, VIEWER, VIEWER_CLAIMS)).status_code == 204
    async with ctx.db.session() as session:
        await lifecycle.handle_leaver(ctx, session, "acme", VIEWER, ctx.clock())
    async with ctx.db.session() as session:
        assert (await session.execute(select(PersonalApp))).scalars().all() == []


async def test_reporters_see_only_their_own_reports(flow: Flow) -> None:
    app_id, _ = await released_app(flow)
    for sub, claims in ((VIEWER, VIEWER_CLAIMS), (OTHER, OTHER_CLAIMS)):
        await flow.touch(sub, **claims)

    async def mine(sub: str, claims: dict[str, Any]) -> list[dict[str, Any]]:
        response = await flow.api.request("GET", "/api/v1/me/problem-reports", sub, claims=claims)
        assert response.status_code == 200, response.text
        items: list[dict[str, Any]] = response.json()
        return items

    receipt = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/problem-reports",
        VIEWER,
        claims=VIEWER_CLAIMS,
        json={"category": "not_working", "message": "Button does nothing", "inner_path": None},
    )
    assert receipt.status_code == 201, receipt.text
    [own] = await mine(VIEWER, VIEWER_CLAIMS)
    assert own["support_code"] == receipt.json()["support_code"]
    assert own["app_name"] == "Kpi-Board" and own["status"] == "open"
    # what happened to the report, not what it said, and nobody else's
    assert "message" not in own and "reporter_pseudonym" not in own
    assert await mine(OTHER, OTHER_CLAIMS) == []

    listing = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/problem-reports", flow.AUTHOR, claims=flow.author_claims()
    )
    report_id = listing.json()["items"][0]["id"]
    resolved = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/problem-reports/{report_id}:resolve",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )
    assert resolved.status_code == 200, resolved.text
    [done] = await mine(VIEWER, VIEWER_CLAIMS)
    assert done["status"] == "resolved" and done["resolved_at"] is not None

    # after losing access, the report stays listed but no longer names the app
    [gone] = await mine(VIEWER, {"groups": ("sales",), "person": "p-viewer"})
    assert gone["app_name"] is None and gone["support_code"] == own["support_code"]
