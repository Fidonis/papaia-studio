"""Sharing by identity provider group with revocation deadlines (STU-11, PLT-68, spec S-13).

Sharing lives outside the manifest in ``app_shares``, bound to the immutable
group id of ``platform/groups.json`` (RE-14). Widening waits for a review,
restricting and revoking act at once. A revocation bumps the policy version,
so the gateway drops its cached releases at its next poll (one second) and
its cache lifetime is capped at 15 s: access ends well inside 60 s.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import event, select, update
from sqlalchemy.exc import IntegrityError

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import (
    App,
    AppShare,
    PrincipalRecord,
    Team,
    TeamMember,
    TrailEvent,
)
from papaia_studio_control_plane.services.group_directory import with_group_ids
from papaia_studio_control_plane.services.runner import store_rights
from papaia_studio_control_plane.settings import Settings
from papaia_studio_core.manifest import manifest_from_mapping
from papaia_studio_core.principal import AccountType, Principal

INTERNAL = {"Authorization": "Bearer " + "i" * 40}
READER = {"roles": ("team_reviewer",), "qual": "Q4", "person": "p-carol"}
TEAM = "controlling"
VERTRIEB = "6f1c2d9e-0b7a-4c55-9d1e-7a1b2c3d4e5f"
BUCHHALTUNG = "1a2b3c4d-5e6f-4a1b-8c2d-3e4f5a6b7c8d"
BUENDEL = "9e8d7c6b-5a4f-4e3d-9c2b-1a0f9e8d7c6b"
BEN = {"groups": ("/vertrieb",)}


def _group(gid: str, path: str, de: str, en: str, *, technical: bool = False) -> dict[str, Any]:
    return {"id": gid, "path": path, "display_name": {"de": de, "en": en}, "technical": technical}


def _directory(groups: list[dict[str, Any]]) -> str:
    return json.dumps(
        {
            "format": "papaia.platform-groups/1",
            "generated_at": "2026-11-23T08:00:00Z",
            "groups": groups,
        }
    )


DEFAULT_GROUPS = [
    _group(VERTRIEB, "/vertrieb", "Vertrieb", "Sales"),
    _group(BUCHHALTUNG, "/buchhaltung", "Buchhaltung", "Accounting"),
    _group(BUENDEL, "/buendel/studio-author", "Studio-Autorin", "Studio author", technical=True),
]


@pytest.fixture
def settings(settings: Settings, tmp_path: Path) -> Settings:
    path = tmp_path / "platform" / "groups.json"
    path.parent.mkdir()
    path.write_text(_directory(DEFAULT_GROUPS), encoding="utf-8")
    return settings.model_copy(update={"platform_groups_file": path})


def _write_directory(ctx: AppContext, groups: list[dict[str, Any]]) -> None:
    path = ctx.settings.platform_groups_file
    assert path is not None
    path.write_text(_directory(groups), encoding="utf-8")
    ctx.groups.refresh()


def _manifest(slug: str) -> str:
    import yaml  # noqa: PLC0415

    return yaml.safe_dump(
        {
            "apiVersion": "papaia-studio/v1",
            "kind": "App",
            "metadata": {"slug": slug, "name": slug.title(), "team": TEAM, "purpose": "KPIs"},
            "spec": {
                "runtime": "static",
                "entry": "index.html",
                "visibility": {"reach": "team", "groups": [TEAM]},
                "permissions": [{"kind": "view", "view": "open-orders"}],
            },
        },
        sort_keys=False,
    )


async def _app_in_review(
    flow: Any, slug: str = "kpi-board", *, first: bool = True
) -> tuple[dict[str, Any], str]:
    """App with owners and a release waiting for review; returns (app, release id)."""
    if first:
        await flow.register_view()
    app = await flow.create_app(slug)
    await flow.set_owners(app["id"])
    await flow.commit(app["id"], {"papaia-studio.yaml": _manifest(slug)})
    response = await flow.request_release(app["id"])
    assert response.status_code == 201, response.text
    return app, str(response.json()["id"])


async def _approve(flow: Any, release_id: str) -> None:
    await flow.touch(flow.REVIEWER, **READER)
    review = await flow.review_of(release_id, **READER)
    approved = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:approve",
        flow.REVIEWER,
        claims=READER,
        json={"role": "team_reviewer"},
    )
    assert approved.status_code == 200, approved.text


async def _released(flow: Any, slug: str = "kpi-board") -> dict[str, Any]:
    app, release = await _app_in_review(flow, slug)
    await _approve(flow, release)
    return app


async def _current(flow: Any, app_id: str) -> str:
    response = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}", flow.AUTHOR, claims=flow.author_claims()
    )
    assert response.status_code == 200, response.text
    return str(response.json()["current_release_id"])


async def _resolve(flow: Any, app: dict[str, Any], sub: str, **claims: Any) -> int:
    release = app.get("release") or await _current(flow, app["id"])
    response = await flow.api.client.get(
        "/internal/v1/releases/resolve",
        params={"tenant": "acme", "slug": app["slug"], "release": release},
        headers={**INTERNAL, **flow.api.as_(sub, **claims)},
    )
    return int(response.status_code)


async def _share(flow: Any, app_id: str, body: dict[str, Any], sub: str | None = None) -> Any:
    sub = sub or flow.AUTHOR
    return await flow.api.request(
        "POST", f"/api/v1/apps/{app_id}/shares", sub, claims=flow.author_claims(sub), json=body
    )


async def _shares(flow: Any, app_id: str, sub: str | None = None) -> dict[str, Any]:
    sub = sub or flow.AUTHOR
    response = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/shares", sub, claims=flow.author_claims(sub)
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


async def _revoke(flow: Any, app_id: str, share_id: str, sub: str | None = None) -> Any:
    sub = sub or flow.AUTHOR
    return await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/shares/{share_id}:revoke",
        sub,
        claims=flow.author_claims(sub),
    )


async def _policy_version(flow: Any) -> int:
    response = await flow.api.client.get("/internal/v1/killswitch/version", headers=INTERNAL)
    return int(response.json()["policy_version"])


async def _events(ctx: AppContext, prefix: str) -> list[TrailEvent]:
    async with ctx.db.session() as session:
        rows = (
            await session.execute(
                select(TrailEvent)
                .where(TrailEvent.event_type.like(f"{prefix}%"))
                .order_by(TrailEvent.seq)
            )
        ).scalars()
        return list(rows)


# -- recipients (STU-11-A2, RE-14) ---------------------------------------------------------


async def test_options_list_directory_groups_by_display_name_without_technical_ones(
    flow: Any,
) -> None:
    app = await flow.create_app("kpi-board")
    claims = flow.author_claims(groups=(TEAM, "/buchhaltung"))
    response = await flow.api.request(
        "GET", f"/api/v1/apps/{app['id']}/share-options", flow.AUTHOR, claims=claims
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["directory"] == "ok"
    # Own groups first, then by display name; technical groups never appear.
    assert [(g["id"], g["label"], g["mine"]) for g in body["groups"]] == [
        (BUCHHALTUNG, {"de": "Buchhaltung", "en": "Accounting"}, True),
        (VERTRIEB, {"de": "Vertrieb", "en": "Sales"}, False),
    ]
    # Table rights name the path, which sign-ins carry.
    assert [g["path"] for g in body["groups"]] == ["/buchhaltung", "/vertrieb"]
    assert body["audiences"] == ["only_me", "persons", "idp_group", "organisation"]


async def test_options_say_when_the_directory_is_missing(flow: Any, ctx: AppContext) -> None:
    path = ctx.settings.platform_groups_file
    assert path is not None
    path.unlink()
    ctx.groups.refresh()
    app = await flow.create_app("kpi-board")
    response = await flow.api.request(
        "GET", f"/api/v1/apps/{app['id']}/share-options", flow.AUTHOR, claims=flow.author_claims()
    )
    assert response.status_code == 200, response.text
    assert response.json()["directory"] == "absent"
    assert response.json()["groups"] == []


# -- widening waits for review, then opens the app (STU-11-A1/A3, S-13 no. 3) ---------------


async def test_a_group_share_waits_for_review_and_then_opens_the_app(
    flow: Any, ctx: AppContext
) -> None:
    app, release = await _app_in_review(flow)
    shared = await _share(
        flow, app["id"], {"audience_kind": "idp_group", "principal": VERTRIEB, "role": "viewer"}
    )
    assert shared.status_code == 201, shared.text
    assert shared.json()["state"] == "pending_review"
    assert shared.json()["label"] == {"de": "Vertrieb", "en": "Sales"}
    await _approve(flow, release)
    assert await _resolve(flow, app, "u-ben", **BEN) == 200  # noqa: PLR2004
    # The original team keeps its access: the manifest reach became shares.
    assert await _resolve(flow, app, "u-tom", groups=(TEAM,)) == 200  # noqa: PLR2004
    assert await _resolve(flow, app, "u-eve", groups=("/einkauf",)) == 404  # noqa: PLR2004
    listing = await _shares(flow, app["id"])
    states = {(s["audience_kind"], s["principal"]): s["state"] for s in listing["shares"]}
    assert states == {("idp_group", TEAM): "active", ("idp_group", VERTRIEB): "active"}
    events = await _events(ctx, "share.")
    assert [e.event_type for e in events] == ["share.created", "share.created", "share.activated"]
    assert all(e.body["data"]["correlation_id"] for e in events)
    # Names stay out of the trail; the group id is no personal datum.
    assert all("u-ben" not in json.dumps(e.body) for e in events)


async def _scim_member(ctx: AppContext, team: str, sub: str) -> None:
    """``sub`` belongs to ``team`` only through SCIM; the token names no group."""
    async with ctx.db.session() as session:
        row = Team(tenant_id="acme", name=team, display_name=team.title())
        session.add(row)
        await session.flush()
        session.add(TeamMember(tenant_id="acme", team_id=row.id, sub=sub))
        await session.commit()


async def test_scim_team_members_keep_access_when_the_team_is_a_directory_group(
    flow: Any, ctx: AppContext
) -> None:
    """S-09: nobody who could open the app loses access by a new share.

    The team is a directory group, so the copied reach is bound to its id. A
    member known only through SCIM (no group path in the token) still opens
    the app after the first group share took effect, and loses it only when
    the team's share is revoked.
    """
    team_id = "2b3c4d5e-6f7a-4b8c-9d0e-1f2a3b4c5d6e"
    _write_directory(ctx, [*DEFAULT_GROUPS, _group(team_id, f"/{TEAM}", "Controlling", "Ctrl")])
    await _scim_member(ctx, TEAM, "u-sam")
    app, release = await _app_in_review(flow)
    shared = await _share(flow, app["id"], {"audience_kind": "idp_group", "principal": VERTRIEB})
    assert shared.status_code == 201, shared.text
    await _approve(flow, release)
    assert await _resolve(flow, app, "u-ben", **BEN) == 200  # noqa: PLR2004
    assert await _resolve(flow, app, "u-sam") == 200  # noqa: PLR2004
    assert await _resolve(flow, app, "u-eve", groups=("/einkauf",)) == 404  # noqa: PLR2004
    catalog = await flow.api.request(
        "GET", "/api/v1/apps", "u-sam", claims={}, params={"view": "catalog"}
    )
    assert catalog.status_code == 200, catalog.text
    assert [a["slug"] for a in catalog.json()["items"]] == [app["slug"]]
    listing = await _shares(flow, app["id"])
    team_share = next(s for s in listing["shares"] if s["principal"] == team_id)
    assert team_share["label"] == {"de": "Controlling", "en": "Ctrl"}
    revoked = await _revoke(flow, app["id"], team_share["id"])
    assert revoked.status_code == 200, revoked.text
    assert await _resolve(flow, app, "u-sam") == 404  # noqa: PLR2004


async def test_a_share_made_after_the_approval_waits_for_the_next_review(
    flow: Any,
) -> None:
    app, release = await _app_in_review(flow)
    await _approve(flow, release)
    shared = await _share(flow, app["id"], {"audience_kind": "idp_group", "principal": VERTRIEB})
    assert shared.status_code == 201, shared.text
    assert shared.json()["state"] == "pending_review"
    assert await _resolve(flow, app, "u-ben", **BEN) == 404  # noqa: PLR2004


# -- revocation within 60 s, data kept (STU-11-A3, Ä-29) -----------------------------------


async def test_revoking_ends_access_at_once_and_tells_the_gateway(
    flow: Any, ctx: AppContext
) -> None:
    app, release = await _app_in_review(flow)
    shared = await _share(flow, app["id"], {"audience_kind": "idp_group", "principal": VERTRIEB})
    await _approve(flow, release)
    assert await _resolve(flow, app, "u-ben", **BEN) == 200  # noqa: PLR2004
    before = await _policy_version(flow)
    revoked = await _revoke(flow, app["id"], shared.json()["id"])
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["state"] == "revoked"
    assert revoked.json()["revoked_at"] is not None
    # The control plane answers "not visible" on the very next request; the
    # policy version moves, so the gateway clears its cache at the next poll.
    assert await _resolve(flow, app, "u-ben", **BEN) == 404  # noqa: PLR2004
    assert await _policy_version(flow) > before
    # Data and app stay: the team and the owners still open it.
    assert await _resolve(flow, app, "u-tom", groups=(TEAM,)) == 200  # noqa: PLR2004
    assert await _resolve(flow, app, flow.AUTHOR, **flow.author_claims()) == 200  # noqa: PLR2004
    again = await _revoke(flow, app["id"], shared.json()["id"])
    assert again.status_code == 409, again.text  # noqa: PLR2004
    assert again.json()["code"] == "share_revoked"
    events = await _events(ctx, "share.revoked")
    assert len(events) == 1
    assert events[0].body["data"]["correlation_id"]


async def test_only_me_restricts_at_once_without_review(flow: Any) -> None:
    app = await _released(flow)
    assert await _resolve(flow, app, "u-tom", groups=(TEAM,)) == 200  # noqa: PLR2004
    restricted = await _share(flow, app["id"], {"audience_kind": "only_me"})
    assert restricted.status_code == 201, restricted.text
    assert restricted.json()["state"] == "active"
    assert await _resolve(flow, app, "u-tom", groups=(TEAM,)) == 404  # noqa: PLR2004
    assert await _resolve(flow, app, flow.DEPUTY, **flow.author_claims(flow.DEPUTY)) == 200  # noqa: PLR2004
    listing = await _shares(flow, app["id"])
    assert [(s["audience_kind"], s["state"]) for s in listing["shares"]] == [
        ("idp_group", "revoked"),
        ("only_me", "active"),
    ]


# -- rights and input checks ---------------------------------------------------------------


async def test_only_owners_may_list_share_or_revoke(flow: Any) -> None:
    app = await _released(flow)
    stranger = {"groups": (TEAM,), "qual": "Q3"}
    for method, path, body in (
        ("GET", f"/api/v1/apps/{app['id']}/shares", None),
        ("GET", f"/api/v1/apps/{app['id']}/share-options", None),
        ("POST", f"/api/v1/apps/{app['id']}/shares", {"audience_kind": "organisation"}),
    ):
        response = await flow.api.request(method, path, "u-mallory", claims=stranger, json=body)
        assert response.status_code == 404, (path, response.text)  # noqa: PLR2004
    shared = await _share(flow, app["id"], {"audience_kind": "organisation"})
    share_id = shared.json()["id"]
    response = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app['id']}/shares/{share_id}:revoke",
        "u-mallory",
        claims=stranger,
    )
    assert response.status_code == 404  # noqa: PLR2004
    # The deputy is an owner and may act.
    assert (await _shares(flow, app["id"], flow.DEPUTY))["shares"]


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"audience_kind": "idp_group", "principal": VERTRIEB, "extra": 1}, 422, None),
        ({"audience_kind": "everyone"}, 422, None),
        ({"audience_kind": "idp_group", "principal": VERTRIEB, "role": "editor"}, 422, None),
        ({"audience_kind": "idp_group", "principal": "x" * 65}, 422, None),
        ({"audience_kind": "idp_group"}, 422, "share_principal_invalid"),
        ({"audience_kind": "organisation", "principal": VERTRIEB}, 422, "share_principal_invalid"),
        ({"audience_kind": "idp_group", "principal": "unknown-group"}, 422, "share_group_unknown"),
        ({"audience_kind": "idp_group", "principal": BUENDEL}, 422, "share_group_unknown"),
        ({"audience_kind": "persons", "principal": "u-nobody"}, 422, "share_person_unknown"),
    ],
)
async def test_share_input_is_checked_at_the_boundary(
    flow: Any, body: dict[str, Any], status: int, code: str | None
) -> None:
    app = await flow.create_app("kpi-board")
    response = await _share(flow, app["id"], body)
    assert response.status_code == status, response.text
    if code is not None:
        assert response.json()["code"] == code


async def test_the_same_audience_cannot_be_shared_twice(flow: Any) -> None:
    app = await flow.create_app("kpi-board")
    body = {"audience_kind": "idp_group", "principal": VERTRIEB}
    assert (await _share(flow, app["id"], body)).status_code == 201  # noqa: PLR2004
    again = await _share(flow, app["id"], body)
    assert again.status_code == 409  # noqa: PLR2004
    assert again.json()["code"] == "share_exists"


# -- binding to the group id (STU-11-A6 EXI) -----------------------------------------------


async def test_a_renamed_group_keeps_its_share(flow: Any, ctx: AppContext) -> None:
    app, release = await _app_in_review(flow)
    await _share(flow, app["id"], {"audience_kind": "idp_group", "principal": VERTRIEB})
    await _approve(flow, release)
    renamed = [_group(VERTRIEB, "/sales", "Verkauf", "Sales"), *DEFAULT_GROUPS[1:]]
    _write_directory(ctx, renamed)
    assert await _resolve(flow, app, "u-ben", groups=("/sales",)) == 200  # noqa: PLR2004
    labels = {s["principal"]: s["label"] for s in (await _shares(flow, app["id"]))["shares"]}
    assert labels[VERTRIEB] == {"de": "Verkauf", "en": "Sales"}


async def test_250_nested_groups_resolve_by_id(flow: Any, ctx: AppContext) -> None:
    groups: list[dict[str, Any]] = []
    paths: list[str] = []
    for top in range(5):
        for middle in range(5):
            for leaf in range(10):
                gid = f"00000000-0000-4000-8000-{top:04d}{middle:04d}{leaf:04d}"
                path = f"/region-{top}/team-{middle}/project-{leaf}"
                groups.append(_group(gid, path, f"Projekt {leaf}", f"Project {leaf}"))
                paths.append(path)
    assert len(groups) == 250  # noqa: PLR2004
    _write_directory(ctx, [*groups, *DEFAULT_GROUPS])
    deepest = groups[-1]["id"]
    app, release = await _app_in_review(flow)
    shared = await _share(flow, app["id"], {"audience_kind": "idp_group", "principal": deepest})
    assert shared.status_code == 201, shared.text
    await _approve(flow, release)
    assert await _resolve(flow, app, "u-ben", groups=tuple(paths)) == 200  # noqa: PLR2004
    assert await _resolve(flow, app, "u-eve", groups=tuple(paths[:-1])) == 404  # noqa: PLR2004


def test_group_ids_are_added_to_the_principal_by_path() -> None:
    from papaia_kit.catalog import parse_groups  # noqa: PLC0415

    directory = parse_groups(_directory(DEFAULT_GROUPS).encode("utf-8"))
    principal = Principal(sub="u-ben", tenant="acme", groups=frozenset({"/vertrieb", "team-x"}))
    enriched = with_group_ids(principal, directory)
    assert enriched.groups == frozenset({"/vertrieb", "team-x", VERTRIEB})
    # Technical groups are mapped too (they never appear as recipients) and
    # nothing changes without a directory.
    assert with_group_ids(principal, None) is principal


# -- account lifecycle (PLT-68-A1) ---------------------------------------------------------


async def _deactivate(ctx: AppContext, sub: str) -> None:
    async with ctx.db.session() as session:
        await session.execute(
            update(PrincipalRecord)
            .where(PrincipalRecord.tenant_id == "acme", PrincipalRecord.sub == sub)
            .values(active=False)
        )


async def test_shares_by_a_departed_owner_stay_usable_and_are_marked(
    flow: Any, ctx: AppContext
) -> None:
    app, release = await _app_in_review(flow)
    await _share(flow, app["id"], {"audience_kind": "idp_group", "principal": VERTRIEB})
    await _approve(flow, release)
    app["release"] = await _current(flow, app["id"])
    await _deactivate(ctx, flow.AUTHOR)
    assert await _resolve(flow, app, "u-ben", **BEN) == 200  # noqa: PLR2004
    listing = await _shares(flow, app["id"], flow.DEPUTY)
    assert listing["owner_active"] is False


async def test_shares_to_a_deactivated_person_no_longer_work(flow: Any, ctx: AppContext) -> None:
    app, release = await _app_in_review(flow)
    await flow.touch("u-cem", groups=("/einkauf",))
    shared = await _share(flow, app["id"], {"audience_kind": "persons", "principal": "u-cem"})
    assert shared.status_code == 201, shared.text
    await _approve(flow, release)
    assert await _resolve(flow, app, "u-cem", groups=("/einkauf",)) == 200  # noqa: PLR2004
    await _deactivate(ctx, "u-cem")
    assert await _resolve(flow, app, "u-cem", groups=("/einkauf",)) == 403  # noqa: PLR2004
    listing = await _shares(flow, app["id"])
    assert listing["owner_active"] is True


async def test_the_database_allows_one_open_share_per_audience_without_principal(
    flow: Any, ctx: AppContext
) -> None:
    """NULL principals count as equal: two open ``organisation`` rows are refused."""
    created = await flow.create_app("kpi-board")
    async with ctx.db.session() as session:
        app = await session.get(App, uuid.UUID(created["id"]))
        assert app is not None
        for _ in range(2):
            session.add(
                AppShare(
                    tenant_id="acme",
                    app_id=app.id,
                    audience_kind="organisation",
                    principal=None,
                    role="viewer",
                    state="pending_review",
                    created_by=flow.AUTHOR,
                )
            )
        with pytest.raises(IntegrityError):
            await session.flush()


async def test_the_catalog_reads_shares_once_for_all_apps(flow: Any, ctx: AppContext) -> None:
    """The catalog asks for the shares of every candidate app in one query, not one per app."""
    for index, slug in enumerate(("kpi-board", "kpi-archive", "kpi-plan")):
        app, release = await _app_in_review(flow, slug, first=index == 0)
        await _approve(flow, release)
    statements: list[str] = []

    def record(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        if "app_shares" in statement:
            statements.append(statement)

    engine = ctx.db.engine.sync_engine
    event.listen(engine, "before_cursor_execute", record)
    try:
        catalog = await flow.api.request(
            "GET", "/api/v1/apps", "u-tom", claims={"groups": (TEAM,)}, params={"view": "catalog"}
        )
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert catalog.status_code == 200, catalog.text
    assert len(catalog.json()["items"]) == 3  # noqa: PLR2004
    assert len(statements) == 1, statements


# -- rights on the app's own tables (ADR-0093) ----------------------------------------------


def test_the_launch_names_a_table_right_only_where_the_person_has_one() -> None:
    """Everyone who may open the app is a person: a service account gets nothing from it."""
    manifest = manifest_from_mapping(
        {
            "apiVersion": "papaia-studio/v1",
            "kind": "App",
            "metadata": {"slug": "loans", "name": "Loans", "team": "ops", "purpose": "Loans"},
            "spec": {
                "visibility": {"reach": "org"},
                "permissions": [{"kind": "store", "tables": ["entries", "news", "hidden"]}],
                "store": {
                    "tables": [
                        {
                            "name": name,
                            "columns": [{"name": "text", "type": "text"}],
                            "grants": [{"who": {"kind": "audience"}, **right}] if right else [],
                        }
                        for name, right in (
                            ("entries", {"read": True, "insert": True, "rows": "own"}),
                            ("news", {"read": True}),
                            ("hidden", None),
                        )
                    ]
                },
            },
        }
    )
    person = Principal(sub="u-anna", tenant="acme")
    service = Principal(sub="svc", tenant="acme", account_type=AccountType.SERVICE)
    assert store_rights(manifest, person, is_owner=False) == {
        "entries": "write",
        "news": "read",
        "hidden": None,
    }
    assert set(store_rights(manifest, service, is_owner=False).values()) == {None}
    assert store_rights(manifest, person, is_owner=True)["hidden"] == "write"


def test_a_path_names_one_group_even_when_another_bears_the_same_name() -> None:
    """The gateway adds the bare name to every path; only the path decides the id."""
    from papaia_kit.catalog import parse_groups  # noqa: PLC0415

    top, below = str(uuid.uuid4()), str(uuid.uuid4())
    directory = parse_groups(
        _directory(
            [
                _group(top, "/lager", "Lager", "Stock"),
                _group(below, "/werk/lager", "Lager", "Stock"),
            ]
        ).encode("utf-8")
    )

    def ids(*groups: str) -> frozenset[str]:
        principal = Principal(sub="u-ben", tenant="acme", groups=frozenset(groups))
        return with_group_ids(principal, directory).groups - principal.groups

    assert ids("/werk/lager", "lager") == {below}
    assert ids("/lager", "lager") == {top}
    # A client of an earlier release sends names only: the group at the top, as before.
    assert ids("lager") == {top}


async def test_the_builder_offers_a_team_once_and_by_name(flow: Any) -> None:
    """Sign-ins of the stack carry path, name and (added here) id of one and the same group."""
    held = ("/vertrieb", "vertrieb", "/buendel/studio-author", "studio-author")
    response = await flow.api.request(
        "GET",
        "/api/v1/builder/manifest-options",
        flow.AUTHOR,
        claims=flow.author_claims(groups=held),
    )
    assert response.status_code == 200, response.text
    assert [t["name"] for t in response.json()["teams"]] == ["vertrieb"]


async def test_the_list_names_who_opens_the_app_before_the_first_share(flow: Any) -> None:
    """The audience chosen when submitting is a share too, for the person who asks."""
    app, release = await _app_in_review(flow)
    before = await _shares(flow, app["id"])
    assert (before["list_decides"], before["from_release"]) == (False, [])
    # While the version waits, the list says whom it will open the app to.
    assert [(r["audience_kind"], r["principal"]) for r in before["after_review"]] == [
        ("idp_group", TEAM)
    ]
    await _approve(flow, release)
    listing = await _shares(flow, app["id"])
    assert listing["shares"] == [] and listing["list_decides"] is False
    assert listing["after_review"] == []
    assert [(r["audience_kind"], r["principal"]) for r in listing["from_release"]] == [
        ("idp_group", TEAM)
    ]
    assert (await _share(flow, app["id"], {"audience_kind": "only_me"})).status_code == 201
    restricted = await _shares(flow, app["id"])
    assert (restricted["list_decides"], restricted["from_release"]) == (True, [])


async def test_a_waiting_share_gets_its_review_although_no_right_changes(flow: Any) -> None:
    """After "only me" the way back is a share and a new version; the version is reviewed."""
    app = await _released(flow)
    await _share(flow, app["id"], {"audience_kind": "only_me"})
    waiting = await _share(
        flow, app["id"], {"audience_kind": "idp_group", "principal": BUCHHALTUNG}
    )
    assert waiting.json()["state"] == "pending_review", waiting.text
    again = await flow.request_release(app["id"])
    assert again.status_code == 201, again.text
    assert again.json()["status"] == "pending_review"
    await _approve(flow, again.json()["id"])
    states = {
        (s["audience_kind"], s["principal"]): s["state"]
        for s in (await _shares(flow, app["id"]))["shares"]
    }
    assert states[("idp_group", BUCHHALTUNG)] == "active"
    assert states[("only_me", None)] == "revoked"


async def _estimate(flow: Any, app_id: str, query: str, claims: dict[str, Any]) -> Any:
    return await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/audience-estimate?{query}", flow.AUTHOR, claims=claims
    )


async def test_the_dialog_says_how_many_people_a_choice_reaches(flow: Any) -> None:
    """Usability review: "reaches about N people", names only for those who may see them."""
    app = await flow.create_app("kpi-board")
    for sub, name in (("u-bea", "Bea Berger"), ("u-ali", "Ali Adler")):
        await flow.touch(sub, groups=("/vertrieb",), name=name)
    await flow.touch("u-cem", groups=("/buchhaltung",), name="Cem Cakir")
    author = flow.author_claims()
    counted = await _estimate(flow, app["id"], f"kind=idp_group&principal={VERTRIEB}", author)
    assert counted.status_code == 200, counted.text
    assert counted.json() == {"count": 2, "names": [], "names_state": "not_requested"}
    # Not a member of the group and no role that lists accounts: the figure, no names.
    hidden = await _estimate(
        flow, app["id"], f"kind=idp_group&principal={VERTRIEB}&names=true", author
    )
    assert hidden.json() == {"count": 2, "names": [], "names_state": "not_allowed"}
    member = flow.author_claims(groups=(TEAM, "/vertrieb"))
    named = await _estimate(
        flow, app["id"], f"kind=idp_group&principal={VERTRIEB}&names=true", member
    )
    body = named.json()
    assert body["names_state"] == "shown"
    # The author is a member now too; an account without a name counts but is not listed.
    assert (body["count"], body["names"]) == (3, ["Ali Adler", "Bea Berger"]), body
    helpdesk = flow.author_claims(roles=("helpdesk",))
    listed = await _estimate(
        flow, app["id"], f"kind=idp_group&principal={BUCHHALTUNG}&names=true", helpdesk
    )
    assert listed.json() == {"count": 1, "names": ["Cem Cakir"], "names_state": "shown"}
    # The whole organisation is counted, never listed.
    everyone = await _estimate(flow, app["id"], "kind=organisation&names=true", helpdesk)
    assert everyone.json()["names_state"] == "too_many"
    assert everyone.json()["count"] >= 4  # noqa: PLR2004
    assert (await _estimate(flow, app["id"], "kind=only_me", author)).json()["count"] == 1
    team = await _estimate(flow, app["id"], "kind=team&names=true", author)
    assert team.json()["names_state"] == "shown"
    assert team.json()["count"] >= 1
    # Unknown or technical groups are refused; strangers see no app at all.
    unknown = await _estimate(flow, app["id"], f"kind=idp_group&principal={BUENDEL}", author)
    assert unknown.status_code == 422, unknown.text
    stranger = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app['id']}/audience-estimate?kind=organisation",
        "u-mallory",
        claims={"groups": (TEAM,), "qual": "Q3"},
    )
    assert stranger.status_code == 404, stranger.text
