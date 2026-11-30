"""Version history: restore, compare and export of an app (STU-09, STU-10; spec S-11, S-12).

* Restoring version n creates version m+1 with the same bundle and manifest
  and records where it came from; every older version stays as it is.
* A restored version with more rights than the running one waits for a new
  review; the running version stays live (STU-10-A3).
* Two versions can be compared: capability changes and changed files.
* An app version can be exported as a ZIP archive and imported again
  unchanged (export re-import round trip).
* Only owners restore and export; restoring needs a recent sign-in; every
  restore and export is on the governance trail.
"""

from __future__ import annotations

import base64
import io
import time
import zipfile
from typing import Any

import yaml

from papaia_studio_control_plane.context import AppContext

Flow = Any
TEAM = "controlling"
REVIEWER = {"roles": ("team_reviewer",), "qual": "Q4", "person": "p-carol"}


def manifest_yaml(slug: str, *, permissions: list[dict[str, Any]] | None = None) -> str:
    """Team-reach manifest (the shape of ``conftest.manifest_yaml``)."""
    manifest = {
        "apiVersion": "papaia-studio/v1",
        "kind": "App",
        "metadata": {"slug": slug, "name": slug.title(), "team": TEAM, "purpose": "KPIs"},
        "spec": {
            "runtime": "static",
            "entry": "index.html",
            "visibility": {"reach": "team", "groups": [TEAM]},
            "permissions": (
                permissions
                if permissions is not None
                else [{"kind": "view", "view": "open-orders"}]
            ),
        },
    }
    return yaml.safe_dump(manifest, sort_keys=False)


def _restore(app_id: str, release_id: str) -> str:
    return f"/api/v1/apps/{app_id}/releases/{release_id}:restore"


async def _trail(ctx: AppContext) -> list[Any]:
    async with ctx.db.session() as session:
        return [e async for e in ctx.trail.iter_events(session, "acme")]


async def _app(flow: Flow, app_id: str) -> dict[str, Any]:
    response = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}", flow.AUTHOR, claims=flow.author_claims()
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


async def _releases(flow: Flow, app_id: str) -> list[dict[str, Any]]:
    response = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/releases", flow.AUTHOR, claims=flow.author_claims()
    )
    assert response.status_code == 200, response.text
    return list(response.json()["items"])


async def _post(flow: Flow, path: str, sub: str | None = None, **claims: Any) -> Any:
    sub = sub or flow.AUTHOR
    return await flow.api.request("POST", path, sub, claims=claims or flow.author_claims(sub))


async def _approve(flow: Flow, release_id: str) -> None:
    await flow.touch(flow.REVIEWER, **REVIEWER)
    review = await flow.review_of(release_id, **REVIEWER)
    response = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:approve",
        flow.REVIEWER,
        claims=REVIEWER,
        json={"role": "team_reviewer", "comment": "ok"},
    )
    assert response.status_code == 200, response.text


async def _two_versions(flow: Flow) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """A private app with two live versions; version 2 adds a README."""
    app = await flow.create_app("calc")
    first = (await flow.request_release(app["id"])).json()
    await flow.commit(app["id"], {"README.md": "v2"})
    second = (await flow.request_release(app["id"])).json()
    assert (await _app(flow, app["id"]))["current_release_id"] == second["id"]
    return str(app["id"]), first, second


# ---------------------------------------------------------------------------
# restore
# ---------------------------------------------------------------------------


async def test_restore_creates_a_new_version_from_the_old_bundle(
    flow: Flow, ctx: AppContext
) -> None:
    app_id, first, second = await _two_versions(flow)
    response = await _post(flow, _restore(app_id, first["id"]))
    assert response.status_code == 201, response.text
    restored = response.json()
    assert restored["number"] == 3
    assert restored["restored_from_release_id"] == first["id"]
    assert restored["digest"] == first["digest"]
    assert restored["commit_sha"] == first["commit_sha"]
    assert restored["status"] == "approved"
    assert (await _app(flow, app_id))["current_release_id"] == restored["id"]
    # The bundle is the old one; versions 1 and 2 stay as they were.
    assert "README.md" not in ctx.bundles.read("acme", restored["digest"])
    rows = {r["number"]: r for r in await _releases(flow, app_id)}
    assert sorted(rows) == [1, 2, 3]
    assert rows[2]["digest"] == second["digest"] and rows[2]["restored_from_release_id"] is None
    events = [e for e in await _trail(ctx) if e.event_type == "release.restored"]
    assert len(events) == 1
    assert events[0].body["subject"]["release_id"] == restored["id"]
    assert events[0].body["data"] == {
        "number": 3,
        "from_release_id": first["id"],
        "from_number": 1,
        "status": "approved",
    }


async def test_restoring_more_rights_waits_for_a_new_review(flow: Flow, ctx: AppContext) -> None:
    """STU-10-A3: the restored version only runs after the review; the running one stays."""
    app_id, wide = await flow.shared_app_in_review()
    await _approve(flow, wide["id"])
    await flow.commit(app_id, {"papaia-studio.yaml": manifest_yaml("kpi-board", permissions=[])})
    narrow = (await flow.request_release(app_id)).json()
    if narrow["status"] == "pending_review":
        await _approve(flow, narrow["id"])
    assert (await _app(flow, app_id))["current_release_id"] == narrow["id"]

    response = await _post(flow, _restore(app_id, wide["id"]))
    assert response.status_code == 201, response.text
    restored = response.json()
    assert restored["status"] == "pending_review"
    assert restored["restored_from_release_id"] == wide["id"]
    assert ("permission", "added") in {(c["kind"], c["op"]) for c in restored["diff"]}
    # Not effective without the new approval.
    assert (await _app(flow, app_id))["current_release_id"] == narrow["id"]
    assert await flow.review_of(restored["id"], **REVIEWER)
    await _approve(flow, restored["id"])
    assert (await _app(flow, app_id))["current_release_id"] == restored["id"]


async def test_restore_is_for_owners_with_a_recent_sign_in(flow: Flow, ctx: AppContext) -> None:
    app_id, first, second = await _two_versions(flow)
    before = len(await _trail(ctx))
    await flow.touch("u-mallory", **flow.author_claims("u-mallory"))
    stranger = await _post(flow, _restore(app_id, first["id"]), "u-mallory")
    assert stranger.status_code == 404, stranger.text
    stale = {**flow.author_claims(), "auth_time": int(time.time()) - 3600}
    late = await _post(flow, _restore(app_id, first["id"]), flow.AUTHOR, **stale)
    assert late.status_code == 401, late.text
    assert late.json()["code"] == "step_up_required"
    for channel in ("cli", "builder"):
        claims = {**flow.author_claims(), "ty_channel": channel}
        refused = await _post(flow, _restore(app_id, first["id"]), flow.AUTHOR, **claims)
        assert refused.status_code == 403, (channel, refused.text)
    current = await _post(flow, _restore(app_id, second["id"]))
    assert current.status_code == 409, current.text
    assert current.json()["code"] == "release_is_current"
    assert len(await _trail(ctx)) == before
    assert len(await _releases(flow, app_id)) == 2


async def test_only_approved_versions_can_be_restored(flow: Flow) -> None:
    app_id, pending = await flow.shared_app_in_review()
    response = await _post(flow, _restore(app_id, pending["id"]))
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "release_not_restorable"


# ---------------------------------------------------------------------------
# compare
# ---------------------------------------------------------------------------


async def test_compare_two_versions(flow: Flow) -> None:
    app_id, wide = await flow.shared_app_in_review()
    await flow.commit(
        app_id,
        {
            "papaia-studio.yaml": manifest_yaml("kpi-board", permissions=[]),
            "README.md": "new",
        },
    )
    narrow = (await flow.request_release(app_id)).json()
    path = f"/api/v1/apps/{app_id}/releases/{wide['id']}/compare/{narrow['id']}"
    response = await flow.api.request("GET", path, flow.AUTHOR, claims=flow.author_claims())
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["from_number"], body["to_number"]) == (1, 2)
    assert {(c["kind"], c["op"], c["subject"]) for c in body["changes"]} >= {
        ("permission", "removed", "view:open-orders")
    }
    assert {"path": "README.md", "op": "added"} in body["files"]
    assert {"path": "papaia-studio.yaml", "op": "changed"} in body["files"]
    assert all(f["path"] != "index.html" for f in body["files"])

    await flow.touch("u-mallory", **flow.author_claims("u-mallory"))
    stranger = await flow.api.request(
        "GET", path, "u-mallory", claims=flow.author_claims("u-mallory")
    )
    assert stranger.status_code == 404, stranger.text


# ---------------------------------------------------------------------------
# export and re-import
# ---------------------------------------------------------------------------


def _unzip(content: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


async def _files_at(flow: Flow, app_id: str, sha: str) -> dict[str, bytes]:
    listing = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app_id}/commits/{sha}/files",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )
    assert listing.status_code == 200, listing.text
    files: dict[str, bytes] = {}
    for path in listing.json()["files"]:
        item = await flow.api.request(
            "GET",
            f"/api/v1/apps/{app_id}/commits/{sha}/files/{path}",
            flow.AUTHOR,
            claims=flow.author_claims(),
        )
        assert item.status_code == 200, item.text
        files[path] = base64.b64decode(item.json()["content_base64"])
    return files


async def test_export_and_reimport_round_trip(flow: Flow, ctx: AppContext) -> None:
    app_id, first, second = await _two_versions(flow)
    path = f"/api/v1/apps/{app_id}/releases/{second['id']}/archive"
    response = await flow.api.request("GET", path, flow.AUTHOR, claims=flow.author_claims())
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["content-disposition"] == 'attachment; filename="calc-v2.zip"'
    exported = _unzip(response.content)
    assert exported == ctx.bundles.read("acme", second["digest"])
    # The archive is reproducible: the same version exports byte for byte the same.
    again = await flow.api.request("GET", path, flow.AUTHOR, claims=flow.author_claims())
    assert again.content == response.content
    events = [e for e in await _trail(ctx) if e.event_type == "app.exported"]
    assert len(events) == 2
    assert events[0].body["subject"] == {"app_id": app_id, "release_id": second["id"]}
    assert events[0].body["data"] == {"number": 2, "digest": second["digest"], "files": 3}

    # Re-import as a new app: the same files.
    imported = await flow.api.request(
        "POST",
        "/api/v1/apps:import",
        flow.AUTHOR,
        claims=flow.author_claims(),
        data={"name": "Calc copy", "team": "controlling"},
        files=[("archive", ("calc-v2.zip", response.content, "application/zip"))],
    )
    assert imported.status_code == 201, imported.text
    body = imported.json()
    assert body["manifest_generated"] is False
    assert await _files_at(flow, body["app"]["id"], body["commit_sha"]) == exported

    # Re-import into the draft of the same app after a later change: back to version 2.
    await flow.commit(app_id, {"README.md": "v3", "extra.js": "export {};"})
    replaced = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/drafts/main:import",
        flow.AUTHOR,
        claims=flow.author_claims(),
        data={"mode": "replace"},
        files=[("archive", ("calc-v2.zip", response.content, "application/zip"))],
    )
    assert replaced.status_code == 201, replaced.text
    assert await _files_at(flow, app_id, replaced.json()["commit_sha"]) == exported


async def test_export_is_for_owners_only(flow: Flow, ctx: AppContext) -> None:
    app_id, first, _second = await _two_versions(flow)
    path = f"/api/v1/apps/{app_id}/releases/{first['id']}/archive"
    await flow.touch("u-mallory", **flow.author_claims("u-mallory"))
    stranger = await flow.api.request(
        "GET", path, "u-mallory", claims=flow.author_claims("u-mallory")
    )
    assert stranger.status_code == 404, stranger.text
    cli = await flow.api.request(
        "GET", path, flow.AUTHOR, claims={**flow.author_claims(), "ty_channel": "cli"}
    )
    assert cli.status_code == 403, cli.text
    assert [e for e in await _trail(ctx) if e.event_type == "app.exported"] == []
