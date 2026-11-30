"""Personal columns in a private draft (ADR-0061), proven through the HTTP API.

Marking a column "personal" is honest classification. While a draft stays
private, a team builder (Q2) may keep editing it; the qualification for
personal data is enforced when the app is shared or published. Every other
case keeps the old gate: any reach beyond private, data from connected
sources, and own-store classes above ``personal``.
"""

from __future__ import annotations

import base64
from typing import Any

import yaml

from papaia_studio_control_plane.services.apps import draft_edit_class
from papaia_studio_core.catalog import CatalogView, ViewEntry
from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import manifest_from_mapping

TEAM = "controlling"
Flow = Any
CONNECTOR_ADMIN = {"roles": ("connector_admin",)}


def b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def manifest(
    slug: str,
    *,
    reach: str = "private",
    table_class: str | None = None,
    personal: bool = True,
    views: tuple[str, ...] = (),
) -> dict[str, Any]:
    table: dict[str, Any] = {
        "name": "loans",
        "columns": [
            {"name": "tool", "type": "text"},
            {"name": "borrower", "type": "text", "personal": personal},
        ],
    }
    if table_class is not None:
        table["class"] = table_class
    visibility: dict[str, Any] = {"reach": reach}
    if reach in {"team", "department"}:
        visibility["groups"] = [TEAM]
    return {
        "apiVersion": "papaia-studio/v1",
        "kind": "App",
        "metadata": {
            "slug": slug,
            "name": slug.title(),
            "team": TEAM,
            "purpose": "Lend tools",
            "retention_days": 365,
        },
        "spec": {
            "runtime": "static",
            "entry": "index.html",
            "visibility": visibility,
            "permissions": [
                {"kind": "store", "tables": ["loans"]},
                *({"kind": "view", "view": v} for v in views),
            ],
            "store": {"tables": [table]},
        },
    }


def _code(response: Any) -> str:
    body = response.json()
    return str(body.get("reason_code") or body["code"])


async def _commit(flow: Flow, app_id: str, claims: dict[str, Any], doc: dict[str, Any]) -> Any:
    return await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/drafts/main/commits",
        flow.AUTHOR,
        claims=claims,
        json={
            "parent": await flow.head(app_id),
            "message": "mark borrower as personal",
            "source": "ui",
            "changes": [
                {
                    "path": "papaia-studio.yaml",
                    "op": "put",
                    "content_b64": b64(yaml.safe_dump(doc, sort_keys=False)),
                }
            ],
        },
    )


async def _register_view(flow: Flow, name: str, data_class: str) -> None:
    await flow.touch(flow.ADMIN, **CONNECTOR_ADMIN)
    source = await flow.api.create_catalog_entry(
        "/api/v1/data-sources/erp",
        flow.ADMIN,
        CONNECTOR_ADMIN,
        {
            "name": "erp",
            "kind": "postgres",
            "dsn_ref": "env:PAPAIA_STUDIO_SECRET_ERP_DSN",
            "identity": "user_context",
            "user_context": {},
        },
    )
    assert source.status_code == 200, source.text
    response = await flow.api.create_catalog_entry(
        f"/api/v1/views/{name}",
        flow.ADMIN,
        CONNECTOR_ADMIN,
        {
            "name": name,
            "source": "erp",
            "query": "SELECT id, amount FROM orders",
            "columns": ["id", "amount"],
            "data_class": data_class,
            "owner": flow.ADMIN,
            "purpose": "Order figures",
        },
    )
    assert response.status_code == 200, response.text


# ---------------------------------------------------------------------------
# the class that gates editing (pure)
# ---------------------------------------------------------------------------


def _class(doc: dict[str, Any], views: dict[str, DataClass] | None = None) -> DataClass:
    entries = [ViewEntry(name, cls) for name, cls in (views or {}).items()]
    catalog = CatalogView.of(views=entries)
    return draft_edit_class(catalog, manifest_from_mapping(doc))


def test_private_draft_with_personal_column_needs_no_data_level() -> None:
    assert _class(manifest("loans")) <= DataClass.INTERNAL


def test_shared_draft_keeps_the_full_class() -> None:
    assert _class(manifest("loans", reach="team")) is DataClass.PERSONAL
    assert _class(manifest("loans", reach="testgroup")) is DataClass.PERSONAL
    assert _class(manifest("loans", reach="org")) is DataClass.PERSONAL


def test_private_draft_above_personal_keeps_the_full_class() -> None:
    assert _class(manifest("loans", table_class="employee")) is DataClass.EMPLOYEE
    assert _class(manifest("loans", table_class="special")) is DataClass.SPECIAL


def test_private_draft_still_counts_connected_sources() -> None:
    doc = manifest("loans", views=("staff",))
    assert _class(doc, {"staff": DataClass.PERSONAL}) is DataClass.PERSONAL


# ---------------------------------------------------------------------------
# the write path
# ---------------------------------------------------------------------------


async def test_q2_saves_a_personal_column_in_a_private_draft(flow: Flow) -> None:
    q2 = flow.author_claims(qual="Q2")
    app = await flow.create_app("loans")
    response = await _commit(flow, app["id"], q2, manifest("loans"))
    assert response.status_code == 201, response.text


async def test_q2_cannot_publish_the_private_draft_with_personal_data(flow: Flow) -> None:
    q2 = flow.author_claims(qual="Q2")
    app = await flow.create_app("loans")
    await flow.set_owners(app["id"])
    assert (await _commit(flow, app["id"], q2, manifest("loans"))).status_code == 201
    release = await flow.api.request(
        "POST", f"/api/v1/apps/{app['id']}/releases", flow.AUTHOR, claims=q2, json={}
    )
    assert release.status_code == 403, release.text
    assert _code(release) == "qualification_required"
    listed = await flow.api.request(
        "GET", f"/api/v1/apps/{app['id']}/releases", flow.AUTHOR, claims=q2
    )
    assert listed.json()["items"] == []


async def test_q2_cannot_save_a_personal_column_in_a_team_draft(flow: Flow) -> None:
    q2 = flow.author_claims(qual="Q2")
    app = await flow.create_app("loans")
    for reach in ("testgroup", "team", "department", "org"):
        response = await _commit(flow, app["id"], q2, manifest("loans", reach=reach))
        assert response.status_code == 403, (reach, response.text)
        assert _code(response) == "qualification_required"


async def test_q2_cannot_save_a_private_draft_above_personal(flow: Flow) -> None:
    q2 = flow.author_claims(qual="Q2")
    app = await flow.create_app("loans")
    response = await _commit(flow, app["id"], q2, manifest("loans", table_class="employee"))
    assert response.status_code == 403, response.text
    assert _code(response) == "qualification_required"


async def test_q2_cannot_save_a_private_draft_reading_a_personal_view(flow: Flow) -> None:
    await _register_view(flow, "staff", "personal")
    q2 = flow.author_claims(qual="Q2")
    app = await flow.create_app("loans")
    doc = manifest("loans", personal=False, views=("staff",))
    response = await _commit(flow, app["id"], q2, doc)
    assert response.status_code == 403, response.text
    assert _code(response) == "qualification_required"
