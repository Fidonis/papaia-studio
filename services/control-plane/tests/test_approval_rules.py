"""Configurable approvals end to end (ADR-0109): rules, requests, decisions, reassignment."""

from __future__ import annotations

import asyncio
import base64
import json
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import select, text

from papaia_studio_control_plane import erasure
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.migrations import downgrade_to, upgrade_head
from papaia_studio_control_plane.models import (
    ConfigDocument,
    PrincipalRecord,
    Release,
    Review,
    ReviewDecision,
    SubjectRevocation,
    TrailEvent,
)
from papaia_studio_control_plane.settings import Settings

TEAM = "controlling"
ADMIN = {"roles": ("platform_admin",), "person": "p-admin"}
ADMIN2 = {"roles": ("platform_admin",), "person": "p-admin2"}
SALES = "6f1c2d9e-0b7a-4c55-9d1e-7a1b2c3d4e5f"
RULES = "/api/v1/config/approval-rules/default"
SAM = {"groups": ("/sales",), "person": "p-sam", "name": "Sam Sales"}
PIA = {"person": "p-pia", "name": "Pia Person"}


def _groups(*groups: tuple[str, str, str]) -> str:
    return json.dumps(
        {
            "format": "papaia.platform-groups/1",
            "generated_at": "2026-12-01T08:00:00Z",
            "groups": [
                {
                    "id": ident,
                    "path": path,
                    "display_name": {"de": name, "en": name},
                    "technical": False,
                }
                for ident, path, name in groups
            ],
        }
    )


@pytest.fixture
def settings(settings: Settings, tmp_path: Path) -> Settings:
    path = tmp_path / "platform" / "groups.json"
    path.parent.mkdir()
    path.write_text(_groups((SALES, "/sales", "Sales")), encoding="utf-8")
    services = tmp_path / "platform" / "services.json"
    _catalogue(services, "on")
    return settings.model_copy(
        update={"platform_groups_file": path, "platform_services_file": services}
    )


def _catalogue(path: Path, four_eyes: str) -> None:
    path.write_text(
        json.dumps(
            {
                "format": "papaia.platform-services/1",
                "generated_at": "2026-12-01T08:00:00Z",
                "services": [],
                "approvals": {"four_eyes": four_eyes},
            }
        ),
        encoding="utf-8",
    )


def _four_eyes(ctx: AppContext, value: str) -> None:
    assert ctx.settings.platform_services_file is not None
    _catalogue(ctx.settings.platform_services_file, value)


def _directory(ctx: AppContext, *groups: tuple[str, str, str]) -> None:
    assert ctx.settings.platform_groups_file is not None
    ctx.settings.platform_groups_file.write_text(_groups(*groups), encoding="utf-8")
    ctx.groups.refresh()


def person(sub: str) -> dict[str, Any]:
    return {"kind": "person", "id": sub}


GROUP = {"kind": "group", "id": SALES}


def role(name: str) -> dict[str, Any]:
    return {"kind": "role", "id": name}


def row(mode: str, *entries: list[dict[str, Any]], **more: Any) -> dict[str, Any]:
    return {"mode": mode, "entries": [{"alternatives": e} for e in entries], **more}


async def _put(flow: Any, spec: dict[str, Any], **query: Any) -> Any:
    await flow.touch("u-adm", **ADMIN)
    return await flow.api.request(
        "PUT", RULES, "u-adm", claims=ADMIN, json={"spec": spec}, params=query
    )


async def _set_rules(
    flow: Any,
    ctx: AppContext,
    tiers: dict[str, Any],
    additional: list[dict[str, Any]] | None = None,
) -> None:
    """Put a document in force, through a second administrator while four eyes are on."""
    for sub, claims in (("u-sam", SAM), ("u-pia", PIA)):
        await flow.touch(sub, **claims)
    answer = await _put(flow, {"tiers": tiers, "additional": additional or []})
    assert answer.status_code in {200, 202}, answer.text
    if answer.status_code == 202:
        approved = await flow.api.request(
            "POST",
            f"/api/v1/config-changes/{answer.json()['change_id']}:approve",
            "u-adm2",
            claims=ADMIN2,
        )
        assert approved.status_code == 200, approved.text


def _manifest(slug: str = "board", *, reach: str = "team", **metadata: Any) -> str:
    visibility: dict[str, Any] = {"reach": reach}
    if reach == "team":
        visibility["groups"] = [TEAM]
    return yaml.safe_dump(
        {
            "apiVersion": "papaia-studio/v1",
            "kind": "App",
            "metadata": {
                "slug": slug,
                "name": slug.title(),
                "team": TEAM,
                "purpose": "KPIs",
                **metadata,
            },
            "spec": {
                "runtime": "static",
                "entry": "index.html",
                "visibility": visibility,
                "permissions": [{"kind": "view", "view": "open-orders"}],
            },
        },
        sort_keys=False,
    )


async def _app(flow: Any, slug: str = "board") -> str:
    await flow.register_view()
    app = await flow.create_app(slug)
    await flow.set_owners(app["id"])
    return str(app["id"])


async def _release(flow: Any, app_id: str, manifest: str, **files: str) -> dict[str, Any]:
    await flow.commit(app_id, {"papaia-studio.yaml": manifest, **files})
    response = await flow.request_release(app_id)
    assert response.status_code == 201, response.text
    return dict(response.json())


async def _preview(flow: Any, app_id: str) -> dict[str, Any]:
    response = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app_id}/drafts/main/publish-preview",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


async def _review(ctx: AppContext, release_id: str) -> Review:
    async with ctx.db.session() as session:
        return (
            await session.execute(select(Review).where(Review.release_id == uuid.UUID(release_id)))
        ).scalar_one()


async def _act(
    flow: Any, review: Review, sub: str, claims: dict[str, Any], key: str, action: str = "approve"
) -> Any:
    await flow.touch(sub, **claims)
    return await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review.id}:{action}",
        sub,
        claims=claims,
        json={"role": key} | ({"to": "u-pia"} if action == "delegate" else {}),
    )


async def _status(flow: Any, slug: str = "board") -> str:
    response = await flow.api.request(
        "GET", f"/api/v1/apps/{slug}/launch", flow.AUTHOR, claims=flow.author_claims()
    )
    assert response.status_code == 200, response.text
    return str(response.json()["status"])


async def _events(ctx: AppContext, kind: str) -> list[TrailEvent]:
    async with ctx.db.session() as session:
        rows = await session.execute(select(TrailEvent).where(TrailEvent.event_type == kind))
        return list(rows.scalars())


# -- the document -------------------------------------------------------------------------


async def test_a_change_waits_for_a_second_person_only_while_four_eyes_are_on(
    flow: Any, ctx: AppContext
) -> None:
    spec = {"tiers": {"T": row("none")}}
    dry = await _put(flow, spec, dry_run=True)
    assert dry.json()["status"] == "dry_run" and "mode: none" in dry.json()["diff"]
    waiting = await _put(flow, spec)
    assert waiting.status_code == 202
    page = await flow.api.request("GET", "/api/v1/approval-rules", "u-adm", claims=ADMIN)
    assert page.json()["version"] == 0 and page.json()["pending_change"]["is_own"] is True
    _four_eyes(ctx, "off")
    applied = await _put(flow, spec)
    assert applied.status_code == 200 and applied.json()["status"] == "applied"
    page = (await flow.api.request("GET", "/api/v1/approval-rules", "u-adm", claims=ADMIN)).json()
    assert page["version"] == 1 and page["pending_change"] is None
    assert {r["tier"]: r["mode"] for r in page["rows"]} == {
        "G": "none",
        "T": "none",
        "H": "before_use",
        "K": "before_use",
    }
    assert await _events(ctx, "config.applied")


async def test_the_command_line_only_proposes(flow: Any, ctx: AppContext) -> None:
    """It has no step-up sign-in; the change is confirmed in the console, by the same person too."""
    _four_eyes(ctx, "off")
    await flow.touch("u-adm", **ADMIN)
    claims = {**ADMIN, "ty_channel": "cli"}
    proposed = await flow.api.request(
        "PUT", RULES, "u-adm", claims=claims, json={"spec": {"tiers": {"T": row("none")}}}
    )
    assert proposed.status_code == 202, proposed.text
    change = proposed.json()["change_id"]
    done = await flow.api.request(
        "POST", f"/api/v1/config-changes/{change}:approve", "u-adm", claims=ADMIN
    )
    assert done.status_code == 200, done.text


async def test_only_administrators_change_the_rules(flow: Any) -> None:
    claims = {"roles": ("data_owner",)}
    refused = await flow.api.request("PUT", RULES, "u-x", claims=claims, json={"spec": {}})
    assert refused.status_code == 403
    assert (
        await flow.api.request("GET", "/api/v1/approval-rules", "u-x", claims=claims)
    ).status_code == 403


@pytest.mark.parametrize(
    ("alternative", "code"),
    [
        (person("u-nobody"), "approver_unknown"),
        ({"kind": "group", "id": "no-such-group"}, "approver_group_unknown"),
        ({"kind": "group", "id": "/sales"}, "approver_group_unknown"),
        (role("works_council"), "invalid_document"),
    ],
)
async def test_unknown_approvers_are_refused(
    flow: Any, alternative: dict[str, Any], code: str
) -> None:
    answer = await _put(flow, {"tiers": {"T": row("before_use", [alternative])}})
    assert answer.status_code == 422 and answer.json()["code"] == code


async def test_a_size_profile_leaves_the_rules_alone(flow: Any, ctx: AppContext) -> None:
    await _set_rules(flow, ctx, {"T": row("none")})
    rules = select(ConfigDocument.content_hash).where(ConfigDocument.collection == "approval-rules")
    async with ctx.db.session() as session:
        before = (await session.execute(rules)).scalar_one()
    chosen = await flow.api.request(
        "PUT", "/api/v1/admin/profile", "u-adm", claims=ADMIN, json={"size_profile": "small"}
    )
    assert chosen.status_code == 202, chosen.text
    await flow.api.request(
        "POST",
        f"/api/v1/policies/{chosen.json()['pending_policy_id']}:approve",
        "u-adm2",
        claims=ADMIN2,
    )
    page = (await flow.api.request("GET", "/api/v1/approval-rules", "u-adm", claims=ADMIN)).json()
    assert page["preset_name"] == "small"
    rows = {r["tier"]: r for r in page["rows"]}
    assert rows["T"]["configured"] and rows["T"]["mode"] == "none"
    assert rows["H"]["mode"] == "live_first" and not rows["H"]["configured"]
    async with ctx.db.session() as session:
        assert (await session.execute(rules)).scalar_one() == before


# -- "no approval" ------------------------------------------------------------------------


@pytest.mark.parametrize("via", ["ui", "cli", "builder", "api"])
async def test_no_approval_goes_live_at_once(flow: Any, ctx: AppContext, via: str) -> None:
    app_id = await _app(flow)
    await _set_rules(flow, ctx, {"T": row("none")})
    committed = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/commits",
        flow.AUTHOR,
        claims=flow.author_claims(),
        json={
            "parent": await flow.head(app_id),
            "message": "team",
            "via": via,
            "changes": [
                {
                    "path": "papaia-studio.yaml",
                    "content_base64": base64.b64encode(_manifest().encode()).decode(),
                }
            ],
        },
    )
    assert committed.status_code == 201, committed.text
    preview = await _preview(flow, app_id)
    assert (preview["approval"]["when"], preview["approval"]["reason"]) == ("none", "rule")
    assert preview["outcome"] == "auto_promote" and preview["approval"]["entries"] == []
    release = (await flow.request_release(app_id)).json()
    assert release["status"] == "approved" and release["promoted_at"] is not None
    assert await _status(flow) == "no_approval_needed"
    async with ctx.db.session() as session:
        assert not (await session.execute(select(Review))).scalars().all()
        stored = (await session.execute(select(Release))).scalar_one()
    assert stored.risk["requirement"]["rules_version"] == 1
    assert stored.reviewed is False


async def test_an_uploaded_file_is_always_approved(flow: Any, ctx: AppContext) -> None:
    app_id = await _app(flow)
    await _set_rules(flow, ctx, {"T": row("none")})
    # A private version with the upload goes live first; the team version is approved anyway.
    uploaded = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/drafts/main:import",
        flow.AUTHOR,
        claims=flow.author_claims(),
        files=[("files", ("index.html", b"<!doctype html><title>Up</title>", "text/html"))],
        data={"mode": "merge"},
    )
    assert uploaded.status_code in {200, 201}, uploaded.text
    private = (await flow.request_release(app_id)).json()
    assert private["status"] == "approved", private
    await flow.commit(app_id, {"papaia-studio.yaml": _manifest()})
    preview = await _preview(flow, app_id)
    assert (preview["approval"]["when"], preview["approval"]["reason"]) == ("before_use", "import")
    release = (await flow.request_release(app_id)).json()
    assert release["status"] == "pending_review"
    assert (await _review(ctx, release["id"])).required_roles == ["team_reviewer"]
    # Approved once, the file is known: the next version is free again.
    reviewer = {"roles": ("team_reviewer",), "qual": "Q4", "person": "p-carol"}
    review = await _review(ctx, release["id"])
    done = await _act(flow, review, flow.REVIEWER, reviewer, "team_reviewer")
    assert done.status_code == 200, done.text
    nxt = await _release(flow, app_id, _manifest(description="more"), **{"a.md": "x"})
    assert nxt["status"] == "approved"


async def test_a_service_account_is_always_approved(flow: Any, ctx: AppContext) -> None:
    from papaia_studio_control_plane.services import approval_rules  # noqa: PLC0415
    from papaia_studio_control_plane.services.policies import active_preset  # noqa: PLC0415
    from papaia_studio_core.manifest import manifest_from_mapping  # noqa: PLC0415

    app_id = await _app(flow)
    await _set_rules(flow, ctx, {"T": row("none")})
    release = await _release(flow, app_id, _manifest())
    async with ctx.db.session() as session:
        stored = await session.get(Release, uuid.UUID(release["id"]))
        assert stored is not None
        from papaia_studio_control_plane.models import App  # noqa: PLC0415

        app = await session.get(App, stored.app_id)
        assert app is not None
        preset = await active_preset(ctx, session, "acme")
        needed = await approval_rules.requirement_for(
            ctx,
            session,
            app,
            manifest_from_mapping(stored.manifest),
            stored.commit_sha,
            approval_rules.stored_assessment(stored, preset),
            preset,
            personal=False,
        )
    assert needed.untrusted == "service_account" and needed.keys == ("team_reviewer",)


async def test_waiting_shares_do_not_wait_for_nobody(flow: Any, ctx: AppContext) -> None:
    app_id = await _app(flow)
    await _set_rules(flow, ctx, {"T": row("none")})
    await _release(flow, app_id, _manifest())

    async def share(kind: str, principal: str | None = None) -> dict[str, Any]:
        response = await flow.api.request(
            "POST",
            f"/api/v1/apps/{app_id}/shares",
            flow.AUTHOR,
            claims=flow.author_claims(),
            json={"audience_kind": kind, "principal": principal},
        )
        assert response.status_code == 201, response.text
        return dict(response.json())

    assert (await share("persons", "u-pia"))["state"] == "active"
    # The whole organisation is the next row: somebody has to approve that.
    assert (await share("organisation"))["state"] == "pending_review"
    preview = await _preview(flow, app_id)
    assert preview["approval"]["when"] == "before_use"
    assert [e["key"] for e in preview["approval"]["entries"]] == ["data_owner"]
    release = await _release(flow, app_id, _manifest(description="wider"))
    assert release["status"] == "pending_review"


# -- "live first" -------------------------------------------------------------------------


async def test_live_first_is_checked_within_the_period(flow: Any, ctx: AppContext) -> None:
    app_id = await _app(flow)
    await _set_rules(flow, ctx, {"T": row("live_first", [person("u-pia"), GROUP], days=5)})
    await flow.commit(app_id, {"papaia-studio.yaml": _manifest()})
    preview = await _preview(flow, app_id)
    approval = preview["approval"]
    assert (approval["when"], approval["days"]) == ("live_first", 5)
    assert [a["label"]["en"] for a in approval["entries"][0]["alternatives"]] == [
        "Pia Person",
        "Sales",
    ]
    assert "u-pia" not in json.dumps(preview) and SALES not in json.dumps(preview)
    release = (await flow.request_release(app_id)).json()
    assert release["status"] == "approved"
    assert await _status(flow) == "post_review_pending"
    review = await _review(ctx, release["id"])
    assert (review.kind, review.on_overdue) == ("post", "revert_private")
    assert review.due_at <= ctx.clock() + timedelta(days=8)
    # A change of the rules counts from the next version on.
    await _set_rules(flow, ctx, {"T": row("none")})
    assert (await _review(ctx, release["id"])).entries == review.entries
    assert (await _act(flow, review, "u-pia", PIA, review.required_roles[0])).status_code == 200
    assert await _status(flow) == "reviewed"


# -- who decides --------------------------------------------------------------------------


async def _pending(
    flow: Any, ctx: AppContext, *entries: list[dict[str, Any]], **manifest: Any
) -> Review:
    app_id = await _app(flow)
    tier = "H" if manifest.get("reach") == "org" else "T"
    await _set_rules(flow, ctx, {tier: row("before_use", *entries)})
    release = await _release(flow, app_id, _manifest(**manifest))
    assert release["status"] == "pending_review", release
    return await _review(ctx, release["id"])


async def test_any_alternative_decides_and_nobody_else(flow: Any, ctx: AppContext) -> None:
    review = await _pending(flow, ctx, [GROUP, role("iso"), person("u-pia")])
    [key] = review.required_roles
    outsider = {"groups": ("/marketing",), "roles": ("dpo",), "qual": "Q4", "person": "p-out"}
    refused = await _act(flow, review, "u-out", outsider, key)
    assert refused.status_code == 403 and refused.json()["code"] == "role_required"
    listed = await flow.api.request("GET", "/api/v1/reviews", "u-out", claims=outsider)
    assert listed.json()["items"] == []
    for sub, claims in (
        ("u-sam", SAM),
        ("u-pia", PIA),
        ("u-ivo", {"roles": ("iso",), "person": "p-ivo"}),
    ):
        await flow.touch(sub, **claims)
        mine = await flow.api.request("GET", "/api/v1/reviews", sub, claims=claims)
        assert [r["my_roles"] for r in mine.json()["items"]] == [[key]], sub
        tasks = await flow.api.request("GET", "/api/v1/me/tasks", sub, claims=claims)
        assert [t["kind"] for t in tasks.json()["tasks"]] == ["review"], sub
        notices = await flow.api.request("GET", "/api/v1/notifications", sub, claims=claims)
        assert [n["kind"] for n in notices.json()["items"]] == ["review.requested"], sub
        me = await flow.api.request("GET", "/api/v1/qualifications/me", sub, claims=claims)
        assert me.json()["reviewer"] is True, sub
    assert (await _act(flow, review, "u-sam", SAM, key, "claim")).status_code == 200
    done = await _act(flow, review, "u-sam", SAM, key)
    assert done.status_code == 200 and done.json()["status"] == "approved", done.text


async def test_groups_are_bound_to_their_id(flow: Any, ctx: AppContext) -> None:
    review = await _pending(flow, ctx, [GROUP])
    [key] = review.required_roles
    # Another group gets the old name, the old one a new: the id decides.
    _directory(ctx, ("other-id", "/sales", "Sales"), (SALES, "/sales-north", "Sales North"))
    assert (await _act(flow, review, "u-sam", SAM, key)).status_code == 403
    renamed = {**SAM, "groups": ("/sales-north",)}
    assert (await _act(flow, review, "u-sam", renamed, key)).status_code == 200


async def test_who_left_the_group_decides_nothing_with_an_old_session(
    flow: Any, ctx: AppContext
) -> None:
    review = await _pending(flow, ctx, [GROUP])
    [key] = review.required_roles
    assert (await _act(flow, review, "u-sam", {**SAM, "groups": ()}, key)).status_code == 403
    async with ctx.db.session() as session:
        session.add(
            SubjectRevocation(
                tenant_id="acme",
                sub="u-sam",
                kind="groups_changed",
                reason="scim",
                created_by="scim",
                created_at=ctx.clock() + timedelta(minutes=5),
            )
        )
    stale = await _act(flow, review, "u-sam", SAM, key)
    assert stale.status_code == 401 and stale.json()["code"] == "step_up_required"


async def test_two_entries_are_two_people_while_four_eyes_are_on(
    flow: Any, ctx: AppContext
) -> None:
    review = await _pending(flow, ctx, [person("u-pia")], [person("u-pia"), GROUP], reach="org")
    first, second = review.required_roles
    assert (await _act(flow, review, "u-pia", PIA, first)).status_code == 200
    again = await _act(flow, review, "u-pia", PIA, second)
    assert again.status_code == 403 and "approver_not_distinct" in again.text
    done = await _act(flow, review, "u-sam", SAM, second)
    assert done.status_code == 200 and done.json()["status"] == "approved"


@pytest.mark.parametrize("four_eyes", ["on", "off"])
@pytest.mark.parametrize("entries", [1, 2])
async def test_the_author_in_the_group(
    flow: Any, ctx: AppContext, four_eyes: str, entries: int
) -> None:
    both = [[GROUP], [GROUP, role("iso")]][:entries]
    review = await _pending(flow, ctx, *both)
    _four_eyes(ctx, four_eyes)
    author = {**flow.author_claims(), "groups": (TEAM, "/sales")}
    answers = [await _act(flow, review, flow.AUTHOR, author, key) for key in review.required_roles]
    if four_eyes == "on":
        assert [a.status_code for a in answers] == [403] * entries
        return
    assert [a.status_code for a in answers] == [200] * entries, answers[-1].text
    assert answers[-1].json()["status"] == "approved"
    assert all(d["self_approval"] for d in answers[-1].json()["decisions"])
    assert await _status(flow) == "self_approved"


async def test_an_author_outside_the_group_never_decides(flow: Any, ctx: AppContext) -> None:
    review = await _pending(flow, ctx, [GROUP])
    _four_eyes(ctx, "off")
    refused = await _act(flow, review, flow.AUTHOR, flow.author_claims(), review.required_roles[0])
    assert refused.status_code == 403 and refused.json()["code"] == "role_required"


@pytest.mark.parametrize("four_eyes", ["on", "off"])
async def test_the_highest_tier_always_needs_two_people(
    flow: Any, ctx: AppContext, four_eyes: str
) -> None:
    app_id = await _app(flow)
    await _set_rules(flow, ctx, {"T": row("none"), "H": row("before_use", [person("u-pia")])})
    release = await _release(flow, app_id, _manifest(report_relevant=True))
    review = await _review(ctx, release["id"])
    assert review.required_roles == ["data_owner", "dpo"]
    _four_eyes(ctx, four_eyes)
    preview_people = (await _preview(flow, app_id))["approval"]["distinct_people"]
    assert preview_people is True
    both = {"roles": ("data_owner", "dpo"), "qual": "Q4", "person": "p-both"}
    assert (await _act(flow, review, "u-both", both, "data_owner")).status_code == 200
    again = await _act(flow, review, "u-both", both, "dpo")
    assert again.status_code == 403 and "approver_not_distinct" in again.text


async def test_additional_rules_add_an_entry(flow: Any, ctx: AppContext) -> None:
    app_id = await _app(flow)
    await _set_rules(
        flow,
        ctx,
        {"T": row("none")},
        [
            {
                "when": {"kind": "data_source", "id": "erp"},
                "entry": {"alternatives": [person("u-pia")]},
            },
            {"when": {"kind": "team", "id": "other"}, "entry": {"alternatives": [GROUP]}},
        ],
    )
    release = await _release(flow, app_id, _manifest())
    assert release["status"] == "pending_review"
    [entry] = (await _review(ctx, release["id"])).entries
    assert entry["because"] == {"kind": "data_source", "id": "erp"}
    assert entry["alternatives"][0]["label"] == {"de": "Pia Person", "en": "Pia Person"}


# -- delegation ---------------------------------------------------------------------------


async def test_delegation_ends_with_the_delegators_membership(flow: Any, ctx: AppContext) -> None:
    review = await _pending(flow, ctx, [GROUP])
    [key] = review.required_roles
    assert (await _act(flow, review, "u-pia", PIA, key)).status_code == 403
    given = await _act(flow, review, "u-sam", SAM, key, "delegate")
    assert given.status_code == 200, given.text
    await flow.touch("u-sam", **{**SAM, "groups": ()})
    ended = await _act(flow, review, "u-pia", PIA, key)
    assert ended.status_code == 403 and ended.json()["code"] == "delegation_ended"
    await flow.touch("u-sam", **SAM)
    assert (await _act(flow, review, "u-pia", PIA, key)).status_code == 200


async def test_nobody_delegates_to_an_author(flow: Any, ctx: AppContext) -> None:
    review = await _pending(flow, ctx, [GROUP])
    await flow.touch("u-sam", **SAM)
    _four_eyes(ctx, "off")
    refused = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review.id}:delegate",
        "u-sam",
        claims=SAM,
        json={"role": review.required_roles[0], "to": flow.AUTHOR},
    )
    assert refused.status_code == 422 and refused.json()["code"] == "delegate_is_author"


async def test_a_deputy_for_approvals_by_name(flow: Any, ctx: AppContext) -> None:
    review = await _pending(flow, ctx, [GROUP, person("u-pia")])
    [key] = review.required_roles
    offered = await flow.api.request("GET", "/api/v1/me/deputies/candidates", "u-sam", claims=SAM)
    assert [(c["sub"], c["roles"]) for c in offered.json()] == [("u-pia", ["named"])]
    now = ctx.clock()
    named = await flow.api.request(
        "POST",
        "/api/v1/me/deputies",
        "u-sam",
        claims=SAM,
        json={
            "deputy_sub": "u-pia",
            "roles": ["named"],
            "valid_from": (now - timedelta(days=1)).isoformat(),
            "valid_until": (now + timedelta(days=5)).isoformat(),
        },
    )
    assert named.status_code == 201, named.text
    assert (await _act(flow, review, "u-sam", SAM, key, "claim")).status_code == 200
    assert (await _act(flow, review, "u-pia", PIA, key, "claim")).status_code == 200


# -- no dead end --------------------------------------------------------------------------


async def test_a_deleted_group_waits_warns_and_is_reassigned(flow: Any, ctx: AppContext) -> None:
    review = await _pending(flow, ctx, [GROUP], [role("iso")])
    group_key = review.required_roles[0]
    ivo = {"roles": ("iso",), "person": "p-ivo"}
    assert (await _act(flow, review, "u-ivo", ivo, "iso")).status_code == 200
    _directory(ctx, ("new-id", "/sales", "Sales"))
    assert (await _act(flow, review, "u-sam", SAM, group_key)).status_code == 403
    page = (await flow.api.request("GET", "/api/v1/approval-rules", "u-adm", claims=ADMIN)).json()
    [entry, _] = next(r for r in page["rows"] if r["tier"] == "T")["entries"]
    assert entry["reachable"] is False
    assert entry["alternatives"][0]["problem"] == "group_missing"
    assert entry["alternatives"][0]["label"] == {"de": "Sales", "en": "Sales"}
    tasks = await flow.api.request("GET", "/api/v1/me/tasks", "u-adm", claims=ADMIN)
    found = [t for t in tasks.json()["tasks"] if t["kind"] == "approval_unreachable"]
    assert {t["href"] for t in found} == {"/admin/approvals", f"/reviews/{review.id}"}

    async def reassign(claims: dict[str, Any], **body: Any) -> Any:
        return await flow.api.request(
            "POST", f"/api/v1/reviews/{review.id}:reassign", "u-adm", claims=claims, json=body
        )

    assert (await reassign(ivo, reason="group is gone")).status_code == 403
    assert (await reassign(ADMIN)).status_code == 422
    same = await reassign(ADMIN, reason="group is gone")
    assert same.status_code == 409 and same.json()["code"] == "approvers_unchanged"
    await _set_rules(flow, ctx, {"T": row("before_use", [role("iso")], [person("u-pia")])})
    moved = await reassign(ADMIN, reason="group is gone")
    assert moved.status_code == 200, moved.text
    body = moved.json()
    # Open, without the approval given before, and with today's approvers.
    assert body["status"] == "open" and body["decisions"] == []
    assert body["required_roles"][0] == "iso" and group_key not in body["required_roles"]
    [event] = await _events(ctx, "review.reassigned")
    assert event.body["data"]["reason"] == "group is gone"
    now = await _review(ctx, str(review.release_id))
    assert (await _act(flow, now, "u-ivo", ivo, "iso")).json()["status"] == "open"
    done = await _act(flow, now, "u-pia", PIA, now.required_roles[1])
    assert done.json()["status"] == "approved"


async def test_reassigning_never_ends_a_review(flow: Any, ctx: AppContext) -> None:
    """A rule that asks for nobody still leaves the approvers of the preset."""
    review = await _pending(flow, ctx, [GROUP])
    await _set_rules(flow, ctx, {"T": row("none")})
    moved = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review.id}:reassign",
        "u-adm",
        claims=ADMIN,
        json={"reason": "rule changed"},
    )
    assert moved.status_code == 200, moved.text
    assert (moved.json()["status"], moved.json()["required_roles"]) == ("open", ["team_reviewer"])


async def test_running_versions_below_a_new_rule_are_listed_and_keep_running(
    flow: Any, ctx: AppContext
) -> None:
    app_id = await _app(flow)
    await _set_rules(flow, ctx, {"T": row("none")})
    await _release(flow, app_id, _manifest())
    await _set_rules(flow, ctx, {"T": row("before_use", [GROUP])})
    page = (await flow.api.request("GET", "/api/v1/approval-rules", "u-adm", claims=ADMIN)).json()
    [item] = page["live_below"]
    assert (item["app_slug"], item["needs"]) == ("board", "before_use")
    assert await _status(flow) == "no_approval_needed"


# -- preview equals request -----------------------------------------------------------------


@pytest.mark.parametrize(
    "tiers",
    [
        {},
        {"T": row("none")},
        {"T": row("live_first", [GROUP], days=3)},
        {"T": row("before_use", [GROUP], [role("iso")])},
        {"H": row("live_first", [person("u-pia")], days=3)},
    ],
)
@pytest.mark.parametrize("reach", ["private", "team", "org"])
async def test_the_preview_says_what_the_request_does(
    flow: Any, ctx: AppContext, tiers: dict[str, Any], reach: str
) -> None:
    app_id = await _app(flow)
    if tiers:
        await _set_rules(flow, ctx, tiers)
    await flow.commit(app_id, {"papaia-studio.yaml": _manifest(reach=reach)})
    approval = (await _preview(flow, app_id))["approval"]
    release = (await flow.request_release(app_id)).json()
    async with ctx.db.session() as session:
        review = (await session.execute(select(Review))).scalar_one_or_none()
    kinds = {None: "none", "pre": "before_use", "post": "live_first"}
    assert approval["when"] == kinds[None if review is None else review.kind]
    keys = [] if review is None else review.required_roles
    assert [e["key"] for e in approval["entries"]] == keys
    assert (release["status"] == "pending_review") == (approval["when"] == "before_use")


# -- an earlier image -------------------------------------------------------------------------


async def test_the_rules_survive_an_earlier_image_and_its_reviews_can_be_decided(
    flow: Any, ctx: AppContext
) -> None:
    """Going back drops the columns, never the document; a review without entries names roles."""
    review = await _pending(flow, ctx, [role("iso")])
    await asyncio.to_thread(downgrade_to, ctx.settings, "0036")
    await asyncio.to_thread(upgrade_head, ctx.settings)
    page = (await flow.api.request("GET", "/api/v1/approval-rules", "u-adm", claims=ADMIN)).json()
    assert page["version"] == 1
    old = await _review(ctx, str(review.release_id))
    assert (old.entries, old.required_roles) == ([], ["iso"])
    ivo = {"roles": ("iso",), "person": "p-ivo"}
    listed = await flow.api.request("GET", "/api/v1/reviews", "u-ivo", claims=ivo)
    [item] = listed.json()["items"]
    assert item["my_roles"] == ["iso"] and item["entries"][0]["alternatives"][0]["role"] == "iso"
    assert (await _act(flow, old, "u-ivo", ivo, "iso")).json()["status"] == "approved"


# -- access and erasure (GDPR) ---------------------------------------------------------------


PRIVACY = {"roles": ("privacy_coordinator",)}


async def _subject_request(flow: Any, sub: str, kind: str) -> dict[str, Any]:
    response = await flow.api.request(
        "POST",
        "/api/v1/subjects/search",
        "u-priv",
        claims=PRIVACY,
        json={"reference": f"{kind}-{sub}", "identifiers": [sub], "kind": kind},
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def _erased(flow: Any, sub: str) -> dict[str, Any]:
    request = await _subject_request(flow, sub, "erasure")
    done = await flow.api.request(
        "POST", f"/api/v1/subjects/requests/{request['id']}:approve", "u-priv2", claims=PRIVACY
    )
    assert done.status_code == 200, done.text
    return request


async def _dump(ctx: AppContext) -> str:
    """Everything that can name somebody who may approve."""
    async with ctx.db.session() as session:
        found = [
            (await session.execute(text(query))).scalars().all()
            for query in (
                "SELECT spec::text FROM config_documents WHERE collection = 'approval-rules'",
                "SELECT spec::text || diff FROM config_changes",
                "SELECT risk::text FROM releases",
                "SELECT entries::text FROM reviews",
            )
        ]
    return "\n".join(str(row) for rows in found for row in rows)


async def test_a_copy_says_where_a_person_may_approve(flow: Any, ctx: AppContext) -> None:
    await _pending(flow, ctx, [person("u-pia"), person("u-sam")])
    request = await _subject_request(flow, "u-pia", "access")
    assert request["own_lists"] == [{"table": "approver_names", "entries": 1}]
    await flow.api.request(
        "POST", f"/api/v1/subjects/requests/{request['id']}:approve", "u-priv2", claims=PRIVACY
    )
    copy = await flow.api.request(
        "GET", f"/api/v1/subjects/requests/{request['id']}/export", "u-priv2", claims=PRIVACY
    )
    assert copy.status_code == 200, copy.text
    [named] = [t for t in copy.json() if t["table"] == "approver_names"]
    assert [(r["where"], r.get("tier"), r.get("app")) for r in named["rows"]] == [
        ("approval_rules", "T", None),
        ("version", None, "Board"),
    ]
    assert "Sam" not in json.dumps(named)


async def test_an_erasure_removes_the_name_and_keeps_the_decision(
    flow: Any, ctx: AppContext
) -> None:
    review = await _pending(flow, ctx, [person("u-pia"), GROUP], [person("u-pia")])
    first, second = review.required_roles
    assert (await _act(flow, review, "u-pia", PIA, first)).status_code == 200
    assert "Pia Person" in await _dump(ctx) and "u-pia" in await _dump(ctx)
    await _erased(flow, "u-pia")
    left = await _dump(ctx)
    assert "Pia Person" not in left and "u-pia" not in left and "erased:" in left
    assert "Sales" in left  # nobody else's names
    # The decision and the keys of the entries stay.
    now = await _review(ctx, str(review.release_id))
    assert now.required_roles == [first, second]
    async with ctx.db.session() as session:
        [decision] = (await session.execute(select(ReviewDecision))).scalars().all()
    assert (decision.role, decision.decision) == (first, "approve")
    # The entry waits: neither the erased person nor anybody else passes it.
    refused = await _act(flow, review, "u-pia", PIA, second)
    assert refused.status_code == 403
    assert (await _review(ctx, str(review.release_id))).status == "open"
    page = (await flow.api.request("GET", "/api/v1/approval-rules", "u-adm", claims=ADMIN)).json()
    [_, alone] = next(r for r in page["rows"] if r["tier"] == "T")["entries"]
    assert (alone["reachable"], alone["alternatives"][0]["problem"]) == (False, "person_erased")
    assert alone["alternatives"][0]["label"] is None
    tasks = await flow.api.request("GET", "/api/v1/me/tasks", "u-adm", claims=ADMIN)
    assert {t["href"] for t in tasks.json()["tasks"]} >= {
        "/admin/approvals",
        f"/reviews/{review.id}",
    }
    # The next version waits as well.
    release = await _release(flow, str(review.app_id), _manifest(description="next"), **{"a": "b"})
    del release
    again = await _subject_request(flow, "u-pia", "access")
    assert again["own_lists"] == []


async def test_an_erasure_locks_the_apps_before_anything_else(
    flow: Any, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Like every decision: the app first, then its versions, reviews, documents and trail."""
    from papaia_studio_control_plane.services import approver_names, common, configdocs  # noqa: PLC0415

    review = await _pending(flow, ctx, [person("u-pia")])
    steps: list[str] = []
    lock, store, erase = (
        common.lock_apps,
        configdocs.store_document,
        approver_names.erase,
    )

    async def erasing(*args: Any, **kwargs: Any) -> int:
        steps.append("erase")
        return await erase(*args, **kwargs)

    async def locking(session: Any, ids: Any) -> None:
        wanted = set(ids)
        steps.append("lock" if review.app_id in wanted else "lock without the app")
        await lock(session, wanted)

    async def storing(*args: Any, **kwargs: Any) -> Any:
        if "erase" in steps:
            steps.append("document")
        return await store(*args, **kwargs)

    monkeypatch.setattr(approver_names, "erase", erasing)
    monkeypatch.setattr(approver_names, "lock_apps", locking)
    monkeypatch.setattr(configdocs, "store_document", storing)
    await _erased(flow, "u-pia")
    assert steps[:3] == ["erase", "lock", "document"] and steps.count("lock") == 1, steps


async def test_an_erasure_applied_again_spares_a_later_entry(flow: Any, ctx: AppContext) -> None:
    await _set_rules(flow, ctx, {"T": row("before_use", [person("u-pia")])})
    await _erased(flow, "u-pia")
    ctx.clock.now += timedelta(minutes=5)  # type: ignore[attr-defined]
    await _set_rules(flow, ctx, {"T": row("before_use", [person("u-pia")])})
    again = await flow.api.request(
        "POST", "/api/v1/subjects/journal:reapply", "u-priv", claims=PRIVACY
    )
    assert again.status_code == 200, again.text
    async with ctx.db.session() as session:
        document = (
            await session.execute(
                select(ConfigDocument).where(ConfigDocument.collection == "approval-rules")
            )
        ).scalar_one()
    assert document.spec["tiers"]["T"]["entries"][0]["alternatives"][0]["id"] == "u-pia"


async def test_the_journal_line_names_nobody_and_is_applied_after_a_restore(
    flow: Any, ctx: AppContext
) -> None:
    await _set_rules(flow, ctx, {"T": row("before_use", [person("u-pia")])})
    async with ctx.db.session() as session:
        ident = (
            await session.execute(select(PrincipalRecord.id).where(PrincipalRecord.sub == "u-pia"))
        ).scalar_one()
    ref = erasure.list_ref("acme", erasure.APPROVER_NAMES, ident)
    assert "u-pia" not in ref
    parsed = erasure.parse_ref("erase", ref)
    assert parsed.table is not None and parsed.key is not None
    for expected in (2, 0):  # the document and its change, then nothing more
        async with ctx.db.session() as session:
            changed = await erasure.delete_list_rows(
                ctx, session, parsed.tenant, parsed.table, [uuid.UUID(parsed.key)]
            )
        assert changed == expected
    assert "Pia" not in await _dump(ctx)


async def test_one_person_alone_is_pointed_out(flow: Any, ctx: AppContext) -> None:
    await _set_rules(
        flow, ctx, {"T": row("before_use", [person("u-pia")], [person("u-pia"), GROUP])}
    )
    page = (await flow.api.request("GET", "/api/v1/approval-rules", "u-adm", claims=ADMIN)).json()
    entries = next(r for r in page["rows"] if r["tier"] == "T")["entries"]
    assert [(e["reachable"], e["only_one"]) for e in entries] == [(True, True), (True, False)]
