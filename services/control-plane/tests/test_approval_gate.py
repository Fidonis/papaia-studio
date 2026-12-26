"""No way around an approval: every path to a running version and to a share in force (ADR-0109)."""

from __future__ import annotations

import ast
import uuid
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from test_approval_rules import (
    GROUP,
    PIA,
    SAM,
    TEAM,
    _act,
    _app,
    _directory,
    _manifest,
    _pending,
    _preview,
    _release,
    _review,
    _set_rules,
    person,
    role,
    row,
    settings,
)

import papaia_studio_control_plane
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import (
    App,
    AppShare,
    Release,
    Review,
    SubjectRevocation,
)
from papaia_studio_control_plane.services import approval_rules, shares
from papaia_studio_control_plane.services.lifecycle import run_post_review_revert
from papaia_studio_control_plane.services.policies import active_preset
from papaia_studio_core.risk import RiskTier

__all__ = ["settings"]

CAROL = {"roles": ("team_reviewer",), "qual": "Q4", "person": "p-carol"}
DORA = {"roles": ("data_owner",), "qual": "Q4", "person": "p-dora"}
BOARD = "/api/v1/apps/board/launch"
LIVE_FIRST = row("live_first", [person("u-pia")], days=5)


def _html(title: str) -> str:
    return f"<!doctype html><title>{title}</title>"


async def _share(flow: Any, app_id: str, kind: str, principal: str | None = None) -> str:
    response = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/shares",
        flow.AUTHOR,
        claims=flow.author_claims(),
        json={"audience_kind": kind, "principal": principal},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["state"])


async def _share_states(ctx: AppContext, app_id: str) -> dict[str, str]:
    async with ctx.db.session() as session:
        rows = await session.execute(
            select(AppShare.audience_kind, AppShare.state).where(
                AppShare.app_id == uuid.UUID(app_id)
            )
        )
        return {kind: state for kind, state in rows.all()}


async def _running(ctx: AppContext, app_id: str) -> int | None:
    async with ctx.db.session() as session:
        return (
            await session.execute(
                select(Release.number)
                .join(App, App.current_release_id == Release.id)
                .where(App.id == uuid.UUID(app_id))
            )
        ).scalar_one_or_none()


async def _open(ctx: AppContext, release_id: str) -> Review | None:
    async with ctx.db.session() as session:
        return (
            await session.execute(
                select(Review).where(
                    Review.release_id == uuid.UUID(release_id), Review.status == "open"
                )
            )
        ).scalar_one_or_none()


async def _request(flow: Any, app_id: str, **body: Any) -> dict[str, Any]:
    response = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/releases",
        flow.AUTHOR,
        claims=flow.author_claims(),
        json=body,
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def _move(flow: Any, app_id: str, release_id: str, action: str) -> Any:
    return await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/releases/{release_id}:{action}",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )


async def _upload(flow: Any, app_id: str, html: str) -> None:
    response = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/drafts/main:import",
        flow.AUTHOR,
        claims=flow.author_claims(),
        files=[("files", ("index.html", html.encode(), "text/html"))],
        data={"mode": "merge"},
    )
    assert response.status_code in {200, 201}, response.text


async def _launch(flow: Any, sub: str) -> int:
    response = await flow.api.request("GET", BOARD, sub, claims={"person": f"p-{sub}"})
    return int(response.status_code)


async def _overdue(ctx: AppContext, app_id: str) -> int:
    async with ctx.db.session() as session:
        rows = await session.execute(select(Review).where(Review.app_id == uuid.UUID(app_id)))
        for review in rows.scalars():
            review.due_at = ctx.clock() - timedelta(days=30)
    async with ctx.db.session() as session:
        return await run_post_review_revert(ctx, session, ctx.clock())


# -- 1: shares -----------------------------------------------------------------------------


async def test_a_private_version_opens_the_app_to_nobody_without_a_review(
    flow: Any, ctx: AppContext
) -> None:
    app_id = await _app(flow)
    await _release(flow, app_id, _manifest(reach="private"))
    assert await _share(flow, app_id, "organisation") == "pending_review"
    await flow.commit(app_id, {"a.md": "x"})
    preview = await _preview(flow, app_id)
    assert preview["outcome"] == "review"
    assert preview["approval"]["when"] == "before_use"
    wanted = preview["approvers"]
    answer = await _request(flow, app_id)
    assert answer["status"] == "pending_review"
    assert (await _share_states(ctx, app_id))["organisation"] == "pending_review"
    assert await _launch(flow, "u-stranger") == 404
    review = await _review(ctx, answer["id"])
    assert review.required_roles == wanted == ["data_owner"]
    done = await _act(flow, review, "u-dora", DORA, "data_owner")
    assert done.status_code == 200, done.text
    assert (await _share_states(ctx, app_id))["organisation"] == "active"
    assert await _launch(flow, "u-stranger") == 200


async def test_a_private_version_of_a_shared_app_is_no_way_past_the_review(
    flow: Any, ctx: AppContext
) -> None:
    """The shares in force decide who opens the app, whatever reach the new manifest names."""
    app_id = await _app(flow)
    await _share(flow, app_id, "organisation")
    first = await _release(flow, app_id, _manifest())
    review = await _review(ctx, first["id"])
    for key in review.required_roles:
        claims, sub = (CAROL, flow.REVIEWER) if key == "team_reviewer" else (DORA, "u-dora")
        assert (await _act(flow, review, sub, claims, key)).status_code == 200
    assert (await _share_states(ctx, app_id))["organisation"] == "active"
    private = await _release(flow, app_id, _manifest(reach="private"))
    assert private["status"] == "pending_review"
    assert await _running(ctx, app_id) == 1


async def test_a_share_made_during_a_review_needs_its_own_approvers(
    flow: Any, ctx: AppContext
) -> None:
    app_id = await _app(flow)
    await _set_rules(
        flow,
        ctx,
        {"T": row("before_use", [person("u-pia")]), "H": row("before_use", [role("data_owner")])},
    )
    release = await _release(flow, app_id, _manifest())
    await _share(flow, app_id, "organisation")
    review = await _review(ctx, release["id"])
    assert (await _act(flow, review, "u-pia", PIA, review.required_roles[0])).status_code == 200
    assert await _running(ctx, app_id) == 1
    assert (await _share_states(ctx, app_id))["organisation"] == "pending_review"
    await flow.commit(app_id, {"a.md": "x"})
    assert (await _preview(flow, app_id))["approvers"] == ["data_owner"]


async def test_a_share_opens_the_approved_version_and_not_the_one_before(
    flow: Any, ctx: AppContext
) -> None:
    app_id = await _app(flow)
    await _release(flow, app_id, _manifest(reach="private"))
    await _share(flow, app_id, "organisation")
    await flow.commit(app_id, {"papaia-studio.yaml": _manifest(reach="private"), "a.md": "x"})
    asked = await _request(flow, app_id, promote_on_approval=False)
    review = await _review(ctx, asked["id"])
    assert (await _act(flow, review, "u-dora", DORA, "data_owner")).status_code == 200
    assert await _running(ctx, app_id) == 1
    assert (await _share_states(ctx, app_id))["organisation"] == "pending_review"
    assert (await _move(flow, app_id, asked["id"], "promote")).status_code == 200
    assert await _running(ctx, app_id) == 2
    assert (await _share_states(ctx, app_id))["organisation"] == "active"


async def test_a_group_nobody_was_seen_of_is_not_small(flow: Any, ctx: AppContext) -> None:
    large = "0a1b2c3d-0b7a-4c55-9d1e-7a1b2c3d4e5f"
    _directory(ctx, (GROUP["id"], "/sales", "Sales"), (large, "/everybody", "Everybody"))
    app_id = await _app(flow)
    await _set_rules(flow, ctx, {"T": row("none")})
    await _release(flow, app_id, _manifest())
    assert await _share(flow, app_id, "idp_group", GROUP["id"]) == "active"
    assert await _share(flow, app_id, "idp_group", large) == "pending_review"
    async with ctx.db.session() as session:
        app = await session.get(App, uuid.UUID(app_id))
        assert app is not None
        preset = await active_preset(ctx, session, app.tenant_id)
        assert await approval_rules.share_tier(ctx, session, app, preset) is RiskTier.H
        assert (
            await approval_rules.share_tier(ctx, session, app, preset, waiting=False) is RiskTier.T
        )


# -- 2: rollback and promotion of a version that owes its review ---------------------------


async def test_a_rollback_takes_the_open_review_along(flow: Any, ctx: AppContext) -> None:
    app_id = await _app(flow)
    await _set_rules(flow, ctx, {"T": LIVE_FIRST})
    first = await _release(flow, app_id, _manifest())
    second = await _release(flow, app_id, _manifest(description="x"), **{"a.md": "x"})
    back = await _move(flow, app_id, second["id"], "rollback")
    assert back.status_code == 200 and back.json()["id"] == first["id"]
    assert await _running(ctx, app_id) == 1
    assert await _open(ctx, first["id"]) is not None
    assert await _overdue(ctx, app_id) == 1
    assert await _launch(flow, "u-pia") == 404


@pytest.mark.parametrize("path", ["rollback", "promote", "restore", "request"])
async def test_a_version_nobody_approved_owes_its_review_again(
    flow: Any, ctx: AppContext, path: str
) -> None:
    """Its successor was approved, which says nothing about the files it replaced."""
    app_id = await _app(flow)
    await _set_rules(flow, ctx, {"T": LIVE_FIRST})
    first = await _release(flow, app_id, _manifest(), **{"index.html": _html("bad")})
    before = await _review(ctx, first["id"])
    second = await _release(flow, app_id, _manifest(), **{"index.html": _html("clean")})
    review = await _review(ctx, second["id"])
    assert (await _act(flow, review, "u-pia", PIA, review.required_roles[0])).status_code == 200
    if path == "rollback":
        answer = await _move(flow, app_id, second["id"], path)
    elif path == "request":
        answer = await flow.api.request(
            "POST",
            f"/api/v1/apps/{app_id}/releases",
            flow.AUTHOR,
            claims=flow.author_claims(),
            json={"commit": first["commit_sha"]},
        )
    else:
        answer = await _move(flow, app_id, first["id"], path)
    assert answer.status_code in {200, 201}, answer.text
    owed = await _open(ctx, answer.json()["id"])
    assert owed is not None and owed.kind == "post"
    assert owed.due_at <= before.due_at, "going live once more starts no new period"
    assert await _overdue(ctx, app_id) == 1


async def test_a_version_whose_period_passed_is_reviewed_before_it_runs_again(
    flow: Any, ctx: AppContext
) -> None:
    app_id = await _app(flow)
    await _set_rules(flow, ctx, {"T": LIVE_FIRST})
    first = await _release(flow, app_id, _manifest(), **{"index.html": _html("bad")})
    second = await _release(flow, app_id, _manifest(), **{"index.html": _html("clean")})
    review = await _review(ctx, second["id"])
    assert (await _act(flow, review, "u-pia", PIA, review.required_roles[0])).status_code == 200
    async with ctx.db.session() as session:
        old = await session.get(Review, (await _review(ctx, first["id"])).id)
        assert old is not None
        old.due_at = ctx.clock() - timedelta(days=1)
    back = await _move(flow, app_id, second["id"], "rollback")
    assert back.json()["status"] == "pending_review"
    assert await _running(ctx, app_id) == 2


async def test_an_approved_version_comes_back_at_once(flow: Any, ctx: AppContext) -> None:
    app_id = await _app(flow)
    first = await _release(flow, app_id, _manifest())
    review = await _review(ctx, first["id"])
    assert (await _act(flow, review, flow.REVIEWER, CAROL, "team_reviewer")).status_code == 200
    second = await _release(flow, app_id, _manifest(), **{"a.md": "x"})
    back = await _move(flow, app_id, second["id"], "rollback")
    assert back.json()["status"] == "approved"
    assert await _running(ctx, app_id) == 1
    assert await _open(ctx, first["id"]) is None


async def test_an_overdue_version_is_closed_although_the_app_is_shared(
    flow: Any, ctx: AppContext
) -> None:
    app_id = await _app(flow)
    await _set_rules(flow, ctx, {"T": LIVE_FIRST})
    await _share(flow, app_id, "persons", "u-sam")
    first = await _release(flow, app_id, _manifest())
    review = await _review(ctx, first["id"])
    assert (await _act(flow, review, "u-pia", PIA, review.required_roles[0])).status_code == 200
    assert await _launch(flow, "u-sam") == 200
    await _release(flow, app_id, _manifest(retention_days=30, audit_relevant=True))
    assert await _running(ctx, app_id) == 2
    assert await _overdue(ctx, app_id) == 1
    assert await _launch(flow, "u-sam") == 404
    assert "active" not in (await _share_states(ctx, app_id)).values()


# -- 3, 4 and 6: whose work is in the version ----------------------------------------------


async def _bad_upload_then_clean(flow: Any, ctx: AppContext) -> tuple[str, str]:
    """An app whose approved version replaced an uploaded file; returns (app, older commit)."""
    app_id = await _app(flow)
    await _set_rules(flow, ctx, {"T": row("none")})
    await flow.commit(app_id, {"papaia-studio.yaml": _manifest()})
    await _upload(flow, app_id, _html("bad"))
    older = await flow.head(app_id)
    await flow.commit(app_id, {"index.html": _html("clean")})
    release = await _request(flow, app_id)
    assert release["status"] == "pending_review"
    review = await _review(ctx, release["id"])
    assert (await _act(flow, review, flow.REVIEWER, CAROL, "team_reviewer")).status_code == 200
    return app_id, older


async def test_an_older_commit_is_not_the_approved_version(flow: Any, ctx: AppContext) -> None:
    app_id, older = await _bad_upload_then_clean(flow, ctx)
    again = await _request(flow, app_id, draft="main", commit=older)
    assert again["status"] == "pending_review" and again["reviewed"] is False
    assert await _running(ctx, app_id) == 1


@pytest.mark.parametrize("path", ["restore", "draft"])
async def test_an_old_state_in_a_new_commit_keeps_its_mark(
    flow: Any, ctx: AppContext, path: str
) -> None:
    app_id, older = await _bad_upload_then_clean(flow, ctx)
    if path == "restore":
        made = await flow.api.request(
            "POST",
            f"/api/v1/apps/{app_id}/commits/{older}:restore",
            flow.AUTHOR,
            claims=flow.author_claims(),
            json={"note": "back to the older state"},
        )
        assert made.status_code in {200, 201}, made.text
        body = {}
    else:
        made = await flow.api.request(
            "POST",
            f"/api/v1/apps/{app_id}/drafts",
            flow.AUTHOR,
            claims=flow.author_claims(),
            json={"name": "second", "from_commit": older},
        )
        assert made.status_code == 201, made.text
        body = {"draft": "second"}
    assert (await _request(flow, app_id, **body))["status"] == "pending_review"


async def test_the_approved_files_stay_approved(flow: Any, ctx: AppContext) -> None:
    app_id, _ = await _bad_upload_then_clean(flow, ctx)
    await flow.commit(app_id, {"a.md": "x"})
    assert (await _request(flow, app_id))["status"] == "approved"


async def test_an_author_does_not_approve_own_work_from_an_older_commit(
    flow: Any, ctx: AppContext
) -> None:
    app_id = await _app(flow)
    bob, roles = flow.DEPUTY, {"roles": ("team_reviewer",), "qual": "Q4"}
    claims = {**flow.author_claims(bob), **roles}
    await flow.touch(bob, **claims)
    await flow.commit(
        app_id, {"papaia-studio.yaml": _manifest(), "index.html": _html("bad")}, sub=bob
    )
    older = await flow.head(app_id)
    await flow.commit(app_id, {"index.html": _html("ok"), "papaia-studio.yaml": _manifest()})
    release = await _request(flow, app_id)
    review = await _review(ctx, release["id"])
    assert (await _act(flow, review, bob, claims, "team_reviewer")).status_code == 403
    assert (await _act(flow, review, flow.REVIEWER, CAROL, "team_reviewer")).status_code == 200
    await flow.touch("u-pia", **PIA)
    await _share(flow, app_id, "persons", "u-pia")  # asks for a review without new rights
    again = await _request(flow, app_id, draft="main", commit=older)
    second = await _review(ctx, again["id"])
    refused = await _act(flow, second, bob, claims, "team_reviewer")
    assert refused.status_code == 403, refused.text
    assert await _running(ctx, app_id) == 1
    assert (await _act(flow, second, flow.REVIEWER, CAROL, "team_reviewer")).status_code == 200


async def test_a_copy_of_a_copy_keeps_the_mark_of_the_upload(flow: Any, ctx: AppContext) -> None:
    app_id = await _app(flow)
    await _set_rules(flow, ctx, {"T": row("none")})
    await _upload(flow, app_id, _html("up"))
    source = app_id
    for slug in ("copy-one", "copy-two", "copy-three"):
        made = await flow.api.request(
            "POST",
            f"/api/v1/apps/{source}:fork",
            flow.AUTHOR,
            claims=flow.author_claims(),
            json={"slug": slug, "name": slug, "team": TEAM},
        )
        assert made.status_code == 201, made.text
        source = made.json()["id"]
        await flow.set_owners(source)
        await flow.commit(source, {"papaia-studio.yaml": _manifest(slug)})
        assert (await _request(flow, source))["status"] == "pending_review", slug


# -- 5: a rejected version -----------------------------------------------------------------


async def test_a_rejected_version_never_runs(flow: Any, ctx: AppContext) -> None:
    app_id = await _app(flow)
    await _set_rules(flow, ctx, {"T": LIVE_FIRST})
    await flow.commit(app_id, {"papaia-studio.yaml": _manifest()})
    asked = await _request(flow, app_id, promote_on_approval=False)
    review = await _review(ctx, asked["id"])
    refused = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review.id}:reject",
        "u-pia",
        claims=PIA,
        json={"role": review.required_roles[0], "reason": "not like this"},
    )
    assert refused.status_code == 200, refused.text
    for path in ("promote", "restore"):
        answer = await _move(flow, app_id, asked["id"], path)
        assert answer.status_code == 409 and answer.json()["code"] == "release_rejected", path
    assert (await _preview(flow, app_id))["outcome"] == "review"
    assert (await _request(flow, app_id))["status"] == "pending_review", "the same files again"
    assert await _running(ctx, app_id) is None


async def test_a_rollback_passes_over_a_rejected_version(flow: Any, ctx: AppContext) -> None:
    app_id = await _app(flow)
    first = await _release(flow, app_id, _manifest())
    review = await _review(ctx, first["id"])
    assert (await _act(flow, review, flow.REVIEWER, CAROL, "team_reviewer")).status_code == 200
    second = await _release(flow, app_id, _manifest(), **{"a.md": "x"})
    third = await _release(flow, app_id, _manifest(), **{"a.md": "y"})
    async with ctx.db.session() as session:
        session.add(
            Review(
                tenant_id="acme",
                app_id=uuid.UUID(app_id),
                release_id=uuid.UUID(second["id"]),
                kind="sample",
                tier="T",
                required_roles=["team_reviewer"],
                status="rejected",
                due_at=ctx.clock(),
            )
        )
    back = await _move(flow, app_id, third["id"], "rollback")
    assert back.json()["id"] == first["id"], back.text


# -- 7: delegation -------------------------------------------------------------------------


async def test_a_delegation_ends_with_a_reported_change_of_groups(
    flow: Any, ctx: AppContext
) -> None:
    review = await _pending(flow, ctx, [GROUP])
    [key] = review.required_roles
    assert (await _act(flow, review, "u-sam", SAM, key, "delegate")).status_code == 200
    async with ctx.db.session() as session:
        change = SubjectRevocation(
            tenant_id="acme",
            sub="u-sam",
            kind="groups_changed",
            reason="scim",
            created_by="scim",
        )
        session.add(change)
    refused = await _act(flow, review, "u-pia", PIA, key)
    assert refused.status_code == 403 and refused.json()["code"] == "delegation_ended"
    # After a new sign-in the giver can delegate again.
    fresh = {**SAM, "auth_time": int((ctx.clock() + timedelta(days=3650)).timestamp())}
    given = await _act(flow, review, "u-sam", fresh, key, "delegate")
    assert given.status_code == 200, given.text
    assert (await _act(flow, review, "u-pia", PIA, key)).status_code == 200


# -- today's rules count for versions that are not live yet --------------------------------


@pytest.mark.parametrize("path", ["promote", "rollback", "restore"])
async def test_a_tightened_rule_counts_for_a_version_not_live_yet(
    flow: Any, ctx: AppContext, path: str
) -> None:
    app_id = await _app(flow)
    await _set_rules(flow, ctx, {"T": row("none")})
    first = await _release(flow, app_id, _manifest())
    if path == "promote":
        manifest = _manifest(retention_days=30, audit_relevant=True)
        await flow.commit(app_id, {"papaia-studio.yaml": manifest})
        target = await _request(flow, app_id, promote_on_approval=False)
        moved, running = target, 1
    else:
        # Fewer rights now, so that the earlier version has more than the running one.
        less = _manifest().replace("- kind: view\n    view: open-orders", "[]")
        less = less.replace("permissions:\n  []", "permissions: []")
        second = await _release(flow, app_id, less)
        target, moved, running = first, second if path == "rollback" else first, 2
    assert await _running(ctx, app_id) == running
    await _set_rules(flow, ctx, {"T": row("before_use", [person("u-pia")])})
    answer = await _move(flow, app_id, moved["id"], path)
    assert answer.status_code in {200, 201}, answer.text
    waits = answer.json()
    assert waits["status"] == "pending_review"
    assert path == "restore" or waits["id"] == target["id"]
    assert await _running(ctx, app_id) == running, "the running version stays as decided"
    review = await _open(ctx, waits["id"])
    assert review is not None and review.kind == "pre"
    assert (await _act(flow, review, "u-pia", PIA, review.required_roles[0])).status_code == 200
    assert await _running(ctx, app_id) == waits["number"]


async def test_a_rule_tightened_during_the_review_counts_at_the_approval(
    flow: Any, ctx: AppContext
) -> None:
    app_id = await _app(flow)
    release = await _release(flow, app_id, _manifest())
    review = await _review(ctx, release["id"])
    both = row("before_use", [role("team_reviewer")], [person("u-pia")])
    await _set_rules(flow, ctx, {"T": both})
    assert (await _act(flow, review, flow.REVIEWER, CAROL, "team_reviewer")).status_code == 200
    assert await _running(ctx, app_id) is None
    more = await _open(ctx, release["id"])
    assert more is not None and len(more.required_roles) == 2


# -- the next path cannot forget the gate --------------------------------------------------


def _functions() -> Iterator[tuple[str, ast.AST]]:
    root = Path(papaia_studio_control_plane.__file__).parent
    for path in sorted(root.rglob("*.py")):
        if "migrations" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                yield f"{path.stem}.{node.name}", node


def _assigning(attribute: str) -> set[str]:
    return {
        name
        for name, function in _functions()
        for node in ast.walk(function)
        if isinstance(node, ast.Assign | ast.AnnAssign | ast.AugAssign)
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        if isinstance(target, ast.Attribute) and target.attr == attribute
    }


def _calling(called: str) -> set[str]:
    return {
        name
        for name, function in _functions()
        for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and called in {getattr(node.func, "id", None), getattr(node.func, "attr", None)}
    }


def test_every_way_to_a_running_version_passes_the_gate() -> None:
    """A new caller here is a new way: it must ask ``_go_live``, and be listed with a test."""
    assert _assigning("current_release_id") == {"apps._set_running"}
    assert _calling("_set_running") == {"apps._go_live", "apps.turn_private"}
    assert _calling("turn_private") == {"lifecycle.run_post_review_revert"}
    assert _calling("_go_live") == {"apps._promote", "apps.rollback_release"}
    assert _calling("_promote") == {"apps.promote_unless_held", "apps.promote_release"}
    assert _calling("promote_unless_held") == {
        "apps._new_release",
        "apps.continue_held",
        "reviews.approve",
    }
    assert _calling("_new_release") == {"apps.request_release", "apps.restore_release"}
    assert _calling("_clear") == {"apps._go_live"}


def test_every_way_to_an_active_share_passes_the_gate() -> None:
    source = Path(shares.__file__).read_text(encoding="utf-8")
    assert source.count('.state = "active"') == 1, "only activate_pending puts a share in force"
    assert _calling("activate_pending") == {"free_shares.put_in_force"}
    assert _calling("put_in_force") == {
        "apps._share_approved",
        "free_shares.activate",
        "reviews.approve",
    }
    # Rows made active at once: "only me", and the reach the running version has already.
    assert _calling("AppShare") == {"shares._adopt_manifest_reach", "shares.create_share"}
    assert _calling("_adopt_manifest_reach") == {"shares.activate_pending", "shares.create_share"}
