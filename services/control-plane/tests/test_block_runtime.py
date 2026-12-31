"""The block runtime of an app, and bringing the current one into its draft (ADR-0119)."""

from __future__ import annotations

import base64
import hashlib
import io
import zipfile
from typing import Any

import pytest

from papaia_studio_control_plane.services import app_catalog as catalog_service
from papaia_studio_core import block_runtime as core
from papaia_studio_core.app_catalog import BUILTIN_CATALOG_ID, builtin_bundle, builtin_index
from papaia_studio_core.block_runtime import BLOCKS_PREFIX, Build, current_build, current_files

TEAM = "controlling"
ADMIN = "u-admin"
ADMIN_CLAIMS: dict[str, Any] = {"roles": ("platform_admin",), "person": "p-admin"}
BLOCKS_JS = f"{BLOCKS_PREFIX}blocks.js"
STALE = f"{BLOCKS_PREFIX}legacy.js"
#: Code of an earlier runtime build (text, so the test client can commit it).
OLD_BLOCKS = "export const bootBlockApp = () => 'before the file column fix';\n"
STALE_CODE = "export const legacy = 1;\n"


def _sha(text: str | bytes) -> str:
    return hashlib.sha384(text.encode() if isinstance(text, str) else text).hexdigest()


@pytest.fixture
def earlier(monkeypatch: pytest.MonkeyPatch) -> Build:
    """Declare OLD_BLOCKS (and a file the current runtime dropped) an earlier vetted build."""
    versions, superseded, changes = core._record()  # noqa: SLF001 - the record under test
    files = {**current_build().files, BLOCKS_JS: _sha(OLD_BLOCKS), STALE: _sha(STALE_CODE)}
    build = Build("0.2.0", files)
    monkeypatch.setattr(core, "_record", lambda: (versions, (*superseded, build), changes))
    return build


async def _install(flow: Any) -> dict[str, Any]:
    response = await flow.api.request(
        "POST",
        f"/api/v1/app-catalog/{BUILTIN_CATALOG_ID}/apps/defect-report:install",
        flow.AUTHOR,
        claims=flow.author_claims(),
        json={"team": TEAM},
    )
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


async def _runtime(flow: Any, app_id: str, sub: str | None = None) -> Any:
    sub = sub or flow.AUTHOR
    return await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/block-runtime", sub, claims=flow.author_claims(sub)
    )


async def _upgrade(flow: Any, app_id: str) -> Any:
    return await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/block-runtime:upgrade",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )


async def _draft_file(flow: Any, app_id: str, path: str) -> bytes:
    response = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app_id}/drafts/main/files/{path}",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    return base64.b64decode(body["content_b64"])


async def test_a_new_app_from_the_catalog_has_the_current_runtime(flow: Any) -> None:
    app_id = (await _install(flow))["app"]["id"]
    response = await _runtime(flow, app_id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["draft"]["status"] == "current"
    assert body["current_build"] == current_build().id
    assert body["release"] is None
    assert body["may_upgrade"] is False
    assert body["changes"] == []
    refused = await _upgrade(flow, app_id)
    assert refused.status_code == 409
    assert refused.json()["code"] == "block_runtime_current"


async def test_an_old_runtime_draft_is_upgraded_and_passes_the_checks(
    flow: Any, earlier: Build
) -> None:
    """End to end: outdated draft, upgrade commit, the checks pass, the app's files stay."""
    installed = await _install(flow)
    app_id = installed["app"]["id"]
    screens = await _draft_file(flow, app_id, "app.screens.json")
    await flow.commit(app_id, {BLOCKS_JS: OLD_BLOCKS, STALE: STALE_CODE}, message="old runtime")

    state = (await _runtime(flow, app_id)).json()
    assert state["draft"]["status"] == "outdated"
    assert state["draft"]["build"] == earlier.id
    assert state["draft"]["version"] == "0.2.0"
    assert BLOCKS_JS in state["draft"]["changed"] and STALE in state["draft"]["changed"]
    assert state["may_upgrade"] is True
    assert state["changes"] and state["changes"][0]["version"] == "Unreleased"

    # Only the runtime differs from what the catalog delivered: still "unchanged".
    origin = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/catalog-origin", flow.AUTHOR, claims=flow.author_claims()
    )
    assert origin.json()["modified"] is False

    # Reviewers see it, other people do not.
    assert (await _runtime(flow, app_id, "u-zoe")).status_code == 404

    response = await _upgrade(flow, app_id)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["before"]["status"] == "outdated"
    assert body["after"]["status"] == "current"
    assert body["draft"] == "main"
    assert body["files_removed"] == 1 and body["files_replaced"] >= 1
    assert body["report"]["blocked"] is False, body["report"]["findings"]

    assert await _draft_file(flow, app_id, BLOCKS_JS) == current_files()[BLOCKS_JS]
    assert await _draft_file(flow, app_id, "app.screens.json") == screens
    files = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/drafts/main/files", flow.AUTHOR, claims=flow.author_claims()
    )
    assert STALE not in str(files.json())

    after = (await _runtime(flow, app_id)).json()
    assert after["draft"]["status"] == "current"
    assert after["may_upgrade"] is False
    # One commit with a message that names both builds.
    commits = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/commits", flow.AUTHOR, claims=flow.author_claims()
    )
    messages = [c["message"] for c in commits.json()["items"]]
    assert any("Upgrade the block runtime" in m and current_build().id in m for m in messages)


async def test_the_inventory_lists_apps_with_an_outdated_runtime(
    flow: Any, earlier: Build
) -> None:
    del earlier
    app_id = (await _install(flow))["app"]["id"]
    other = (await _install(flow))["app"]["id"]
    await flow.commit(app_id, {BLOCKS_JS: OLD_BLOCKS})
    await flow.touch(ADMIN, **ADMIN_CLAIMS)
    response = await flow.api.request(
        "GET", "/api/v1/inventory/block-runtime", ADMIN, claims=ADMIN_CLAIMS
    )
    assert response.status_code == 200, response.text
    listed = [a["app_id"] for a in response.json()["apps"]]
    assert app_id in listed and other not in listed
    assert response.json()["current_build"] == current_build().id
    # Authors are no inventory readers.
    denied = await flow.api.request(
        "GET", "/api/v1/inventory/block-runtime", flow.AUTHOR, claims=flow.author_claims()
    )
    assert denied.status_code == 403


async def test_runtime_code_changed_by_hand_is_not_replaced(flow: Any) -> None:
    app_id = (await _install(flow))["app"]["id"]
    await flow.commit(app_id, {BLOCKS_JS: "export const mine = 1;\n"})
    state = (await _runtime(flow, app_id)).json()
    assert state["draft"]["status"] == "unknown"
    assert state["may_upgrade"] is False
    refused = await _upgrade(flow, app_id)
    assert refused.status_code == 409
    assert refused.json()["code"] == "block_runtime_unknown"


async def test_a_catalog_bundle_with_an_earlier_runtime_brings_the_current_one(
    flow: Any, earlier: Build, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Taking over (and updating) carries the runtime of this release, whatever the catalog built."""
    del earlier
    entry = builtin_index().app("defect-report")
    assert entry is not None
    buffer = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(builtin_bundle(entry))) as source,
        zipfile.ZipFile(buffer, "w") as target,
    ):
        for info in source.infolist():
            data = OLD_BLOCKS.encode() if info.filename == BLOCKS_JS else source.read(info)
            target.writestr(info.filename, data)
    monkeypatch.setattr(catalog_service, "builtin_bundle", lambda _entry: buffer.getvalue())
    monkeypatch.setattr(catalog_service, "verify_bundle", lambda *_args: None)
    app_id = (await _install(flow))["app"]["id"]
    assert await _draft_file(flow, app_id, BLOCKS_JS) == current_files()[BLOCKS_JS]
    assert (await _runtime(flow, app_id)).json()["draft"]["status"] == "current"
