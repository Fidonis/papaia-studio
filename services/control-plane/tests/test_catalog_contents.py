"""The catalog parses the manifest of a published version once and decides the rest anew."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
import yaml
from sqlalchemy import select, update

from papaia_studio_control_plane.models import App, AppOwner, Release
from papaia_studio_control_plane.services import access
from papaia_studio_control_plane.services.access import PublishedContent, PublishedContents
from papaia_studio_core.manifest import manifest_from_mapping

TEAM = "controlling"
OTHER = "u-dora"


def _manifest(slug: str, purpose: str, reach: str = "private") -> dict[str, Any]:
    return {
        "apiVersion": "papaia-studio/v1",
        "kind": "App",
        "metadata": {"slug": slug, "name": slug.title(), "team": TEAM, "purpose": purpose},
        "spec": {
            "runtime": "static",
            "entry": "index.html",
            "visibility": {"reach": reach},
            "permissions": [],
        },
    }


async def _publish(flow: Any, app_id: str, slug: str, purpose: str) -> None:
    text = yaml.safe_dump(_manifest(slug, purpose), sort_keys=False)
    await flow.commit(app_id, {"papaia-studio.yaml": text})
    response = await flow.request_release(app_id)
    assert response.status_code == 201, response.text


async def _cards(flow: Any, sub: str) -> list[dict[str, Any]]:
    response = await flow.api.request(
        "GET", "/api/v1/apps/catalog", sub, claims=flow.author_claims(sub)
    )
    assert response.status_code == 200, response.text
    return list(response.json()["items"])


async def test_contents_are_kept_and_rights_and_state_are_not(
    flow: Any, ctx: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    parsed: list[Any] = []

    def counted(data: Any) -> Any:
        parsed.append(data)
        return manifest_from_mapping(data)

    app = await flow.create_app("notes")
    await _publish(flow, app["id"], "notes", "First")
    app_id = uuid.UUID(app["id"])
    monkeypatch.setattr(access, "manifest_from_mapping", counted)

    first = await _cards(flow, flow.AUTHOR)
    assert [c["purpose"] for c in first] == ["First"]
    assert len(parsed) == 1
    # Somebody else asks: nothing is parsed, and what they may see is their own answer.
    assert await _cards(flow, OTHER) == []
    assert await _cards(flow, flow.AUTHOR) == first
    assert len(parsed) == 1

    # Rights, state and the review of the version count at once.
    async with ctx.db.sessionmaker() as session:
        session.add(AppOwner(tenant_id="acme", app_id=app_id, sub=OTHER, role="deputy"))
        await session.execute(update(Release).where(Release.app_id == app_id).values(reviewed=True))
        await session.commit()
    assert [c["status"] for c in await _cards(flow, OTHER)] == ["reviewed"]
    async with ctx.db.sessionmaker() as session:
        owner = (
            await session.execute(
                select(AppOwner).where(AppOwner.app_id == app_id, AppOwner.sub == OTHER)
            )
        ).scalar_one()
        await session.delete(owner)
        await session.commit()
    assert await _cards(flow, OTHER) == []
    async with ctx.db.sessionmaker() as session:
        await session.execute(update(App).where(App.id == app_id).values(state="killed"))
        await session.commit()
    assert await _cards(flow, flow.AUTHOR) == []
    async with ctx.db.sessionmaker() as session:
        await session.execute(update(App).where(App.id == app_id).values(state="released"))
        await session.commit()
    assert len(parsed) == 1

    # A new version is another content.
    monkeypatch.setattr(access, "manifest_from_mapping", manifest_from_mapping)
    await _publish(flow, app["id"], "notes", "Second")
    assert [c["purpose"] for c in await _cards(flow, flow.AUTHOR)] == ["Second"]


def test_kept_contents_are_bounded_and_belong_to_one_tenant_and_digest() -> None:
    content = PublishedContent(manifest_from_mapping(_manifest("notes", "Notes")), ())
    contents = PublishedContents(limit=2)
    keys = [("acme", uuid.uuid4(), "d") for _ in range(3)]
    contents.put(keys[0], content)
    contents.put(keys[1], content)
    assert contents.get(keys[0]) is content
    contents.put(keys[2], content)
    # The least recently used one went.
    assert len(contents) == 2
    assert contents.get(keys[1]) is None
    assert contents.get(keys[0]) is content
    assert contents.get(("other", keys[0][1], "d")) is None
    assert contents.get(("acme", keys[0][1], "e")) is None
