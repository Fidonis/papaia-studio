"""Review queue, claim, approve, reject and delegate (spec 6.2, 6.3).

Who may act under an approver role:

* ``team_reviewer``: holders of the ``team_reviewer`` role, or Q4 reviewers
  who are members of the app's team (the "champion").
* ``data_owner``, ``iso``, ``dpo``, ``works_council``: holders of the role.
* anyone a role holder delegated the role to *for this review*.

Since ADR-0109 a review lists **entries**, each with alternatives: people, groups
of the directory by id, and the roles above. Any one of them decides an entry.
An entry of one role keeps the role's name as its key, so earlier reviews,
clients and the works council's feed read it as before.

``team_reviewer`` and ``data_owner`` approvals are builder-facing reviews and
additionally need a valid Q4 that covers the release's data class ("approve
up to own class"). ``iso``, ``dpo`` and ``works_council`` are functional
offices that decide by role (recorded in ADR-0017).

Separation of duties is enforced with :func:`papaia_studio_core.sod.check_separation_of_duties`
on every approval *and* rejection: the approver is neither the requester nor
any commit author in the reviewed range (newly added commits since the last
release; for the first release of a fork also the commits of the fork
origin), people are matched by identity key across accounts, and delegation
from an involved person does not help. Two entries need two people while the
platform's four eyes are on, and in tier K always.
"""

from __future__ import annotations

import dataclasses
import uuid
from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, Select, and_, column, func, literal, or_, select, true
from sqlalchemy.dialects.postgresql import JSONB, array
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext, recorded_evidence
from papaia_studio_control_plane.errors import (
    ProblemError,
    conflict,
    denied,
    forbidden,
    not_found,
    unprocessable,
)
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import (
    App,
    Commit,
    PrincipalRecord,
    Release,
    Review,
    ReviewDecision,
    ReviewDelegation,
    SubjectRevocation,
)
from papaia_studio_control_plane.roles import COMPLIANCE_READERS, Role, approver_platform_role
from papaia_studio_control_plane.services import (
    approval_debt,
    approval_rules,
    deputies,
    four_eyes,
    free_shares,
    provenance,
    studio_notices,
    works_council,
)
from papaia_studio_control_plane.services.apps import (
    AppState,
    ReleaseStatus,
    get_release,
    overtaken,
    promote_unless_held,
    set_frozen,
)
from papaia_studio_control_plane.services.common import authorize, get_app, owner_subs
from papaia_studio_control_plane.services.notifications import notify, notify_approvers
from papaia_studio_control_plane.services.policies import active_preset
from papaia_studio_control_plane.services.principals import (
    identity_links,
    is_team_member,
    principal_from_cache,
)
from papaia_studio_core.approvals import alternatives_of
from papaia_studio_core.classes import parse_data_class
from papaia_studio_core.decision import ReasonCode
from papaia_studio_core.four_eyes import (
    KIT_SELF_REVIEW_CODE,
    SELF_REVIEW_CODE,
    SELF_REVIEW_MESSAGE_KEY,
    self_approval_detail,
    waivable,
)
from papaia_studio_core.manifest import manifest_from_mapping
from papaia_studio_core.presets import Preset
from papaia_studio_core.principal import Principal
from papaia_studio_core.qualification import (
    AuthorAction,
    AuthorActionKind,
    QualificationLevel,
    authorize_author_action,
)
from papaia_studio_core.risk import ApproverRole, RiskTier
from papaia_studio_core.sod import (
    CommitRef,
    SodContext,
    SodViolation,
    check_separation_of_duties,
)

__all__ = [
    "actionable_roles",
    "approve",
    "claim",
    "delegate",
    "get_review",
    "last_approved_release",
    "may_review",
    "may_read_release_under_review",
    "queue_query",
    "reassign",
    "reject",
    "release_team",
    "request_changes",
]

_QUALIFIED_ROLES = frozenset({ApproverRole.TEAM_REVIEWER.value, ApproverRole.DATA_OWNER.value})


async def get_review(
    session: AsyncSession, tenant: str, review_id: uuid.UUID, *, for_update: bool = False
) -> Review:
    """Review of ``tenant`` or 404."""
    query = select(Review).where(Review.tenant_id == tenant, Review.id == review_id)
    if for_update:
        query = query.with_for_update().execution_options(populate_existing=True)
    review = (await session.execute(query)).scalar_one_or_none()
    if review is None:
        raise not_found("review")
    return review


async def last_approved_release(session: AsyncSession, release: Release) -> Release | None:
    """The newest earlier version of the app that people approved in a review.

    Not the version before: a private app and a change without new rights go
    live without a review, so nobody has looked at those versions yet.
    """
    return (
        await session.execute(
            select(Release)
            .join(Review, Review.release_id == Release.id)
            .where(
                Release.tenant_id == release.tenant_id,
                Release.app_id == release.app_id,
                Release.number < release.number,
                Review.status == "approved",
            )
            .order_by(Release.number.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


def _entry(review: Review, key: str) -> Mapping[str, Any]:
    """The entry ``key`` of a review."""
    for entry in approval_rules.entries_of(review):
        if entry["key"] == key:
            return entry
    raise unprocessable("role_not_required", "This review does not need that approval.")


def _subject(review: Review) -> dict[str, str]:
    """What a trail event about a review concerns; the app makes it part of the app's history."""
    return {
        "app_id": str(review.app_id),
        "release_id": str(review.release_id),
        "review_id": str(review.id),
    }


async def _delegation(
    session: AsyncSession, review: Review, key: str, sub: str
) -> ReviewDelegation | None:
    return (
        await session.execute(
            select(ReviewDelegation)
            .where(
                ReviewDelegation.tenant_id == review.tenant_id,
                ReviewDelegation.review_id == review.id,
                ReviewDelegation.role == key,
                ReviewDelegation.to_sub == sub,
            )
            .order_by(ReviewDelegation.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


def peer_qualified(principal: Principal, release: Release, preset: Preset, now: datetime) -> bool:
    """Whether ``principal`` may approve as a peer: qualified to share at the release's reach.

    A peer is "any other person" who could have shared the release themselves
    (Q2 for team reach); the separation-of-duties check that follows keeps the
    author and everyone who contributed out.
    """
    manifest = manifest_from_mapping(release.manifest)
    decision = authorize_author_action(
        principal,
        AuthorAction(
            AuthorActionKind.SHARE,
            data_class=parse_data_class(release.data_class),
            reach=manifest.spec.visibility.reach,
        ),
        preset.author_context(now),
    )
    return decision.allow


def release_team(release: Release, app: App) -> str:
    """The team a release belongs to: its own manifest's, else the app record's.

    A release that moves the app to another team is reviewed by that team's
    reviewers; the record follows only when the release goes live (ADR-0060).
    """
    metadata = (release.manifest or {}).get("metadata")
    team = metadata.get("team") if isinstance(metadata, dict) else None
    return team if isinstance(team, str) and team else app.team


async def _held(  # noqa: PLR0913 - the facts of one question
    session: AsyncSession,
    principal: Principal,
    entry: Mapping[str, Any],
    release: Release,
    app: App,
    preset: Preset,
    now: datetime,
) -> list[Mapping[str, Any]]:
    """The alternatives of ``entry`` that ``principal`` meets.

    Groups are compared by directory id only: the caller's principal carries
    the ids of the groups it holds by path (``GroupDirectory.enrich``).
    """
    held: list[Mapping[str, Any]] = []
    for alternative in alternatives_of(entry):
        kind, ident = alternative["kind"], str(alternative["id"])
        if kind == "person":
            meets = ident == principal.sub
        elif kind == "group":
            meets = ident in principal.groups
        else:
            meets = await _holds_role(session, principal, ident, release, app, preset, now)
        if meets:
            held.append(alternative)
    return held


async def _holds_role(  # noqa: PLR0913 - role facts
    session: AsyncSession,
    principal: Principal,
    name: str,
    release: Release,
    app: App,
    preset: Preset,
    now: datetime,
) -> bool:
    try:
        role = ApproverRole(name)
    except ValueError:
        return False
    if role is ApproverRole.PEER:
        return peer_qualified(principal, release, preset, now)
    platform_role = approver_platform_role(role)
    if platform_role is not None and platform_role.value in principal.roles:
        return True
    if role is not ApproverRole.TEAM_REVIEWER:
        return False
    level = principal.qualification(
        now, baseline=preset.baseline_level, grace_days=preset.qualification.grace_days
    ).level
    return level >= QualificationLevel.Q4 and await is_team_member(
        session, principal.tenant, release_team(release, app), principal
    )


async def _delegator(
    ctx: AppContext, session: AsyncSession, tenant: str, sub: str
) -> Principal | None:
    """The person who delegated, as the last sign-in described them; ``None`` once inactive."""
    principal = await principal_from_cache(session, ctx.signer, tenant, sub)
    if principal is None:
        return None
    record = (
        await session.execute(
            select(PrincipalRecord).where(
                PrincipalRecord.tenant_id == tenant, PrincipalRecord.sub == sub
            )
        )
    ).scalar_one()
    evidence = principal.qualifications + recorded_evidence(record)
    return ctx.groups.enrich(dataclasses.replace(principal, qualifications=evidence))


def _from_groups(held: Sequence[Mapping[str, Any]]) -> bool:
    """Whether only groups say that the person may decide.

    Roles come from groups of the directory too, and a team reviewer from the
    team. A person named, or qualified as a colleague, needs no group.
    """
    return all(
        a["kind"] == "group" or (a["kind"] == "role" and a["id"] != ApproverRole.PEER.value)
        for a in held
    )


async def _groups_changed_at(session: AsyncSession, tenant: str, sub: str) -> datetime | None:
    """When the identity provider last reported a change of the person's groups."""
    changed: datetime | None = await session.scalar(
        select(func.max(SubjectRevocation.created_at)).where(
            SubjectRevocation.tenant_id == tenant,
            SubjectRevocation.sub == sub,
            SubjectRevocation.kind == "groups_changed",
        )
    )
    return changed


async def _groups_changed_since(
    session: AsyncSession, tenant: str, sub: str, since: datetime
) -> bool:
    """Whether a delegation by group is out of date: the giver's groups changed after it."""
    changed = await _groups_changed_at(session, tenant, sub)
    return changed is not None and changed >= since


async def _check_fresh_groups(session: AsyncSession, actor: Actor) -> None:
    """Refuse a decision by group membership from a sign-in older than a change of groups.

    The assertion carries the groups of the sign-in. When the identity provider
    reported a change since, they may be out of date: the person signs in again.
    """
    changed = await _groups_changed_at(session, actor.tenant, actor.sub)
    if changed is None:
        return
    signed_in = actor.claims.auth_time
    if signed_in is None or changed.timestamp() > signed_in:
        raise ProblemError(
            401, "step_up_required", "Your groups have changed. Please sign in again."
        )


async def _eligibility(  # noqa: PLR0913 - the facts of one decision
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    review: Review,
    app: App,
    release: Release,
    key: str,
) -> str | None:
    """Check that the caller may decide the entry ``key``; returns the delegating subject, if any.

    Everything is checked now, not when the review was opened: a person who left
    the group, and a delegation by somebody who no longer belongs, count for nothing.
    """
    entry = _entry(review, key)
    preset = await active_preset(ctx, session, actor.tenant)
    now = ctx.clock()
    held = await _held(session, actor.principal, entry, release, app, preset, now)
    delegated_from: str | None = None
    if not held:
        delegation = await _delegation(session, review, key, actor.sub)
        if delegation is None:
            raise forbidden("role_required", "You cannot decide this approval.")
        source = await _delegator(ctx, session, actor.tenant, delegation.from_sub)
        if source is not None:
            held = await _held(session, source, entry, release, app, preset, now)
            if _from_groups(held) and await _groups_changed_since(
                session, actor.tenant, delegation.from_sub, delegation.created_at
            ):
                # What the cache says about the giver's groups may be out of date.
                held = []
        if not held:
            raise forbidden(
                "delegation_ended",
                "The person who delegated this approval may no longer decide it.",
            )
        delegated_from = delegation.from_sub
    elif _from_groups(held):
        await _check_fresh_groups(session, actor)
    if all(a["kind"] == "role" and a["id"] in _QUALIFIED_ROLES for a in held):
        authorize(
            actor.principal,
            AuthorAction(AuthorActionKind.APPROVE, data_class=parse_data_class(release.data_class)),
            preset,
            now,
        )
    return delegated_from


async def _decisions(session: AsyncSession, review: Review) -> list[ReviewDecision]:
    """Decisions of the current round; those from before a reassignment do not count."""
    return list(
        (
            await session.execute(
                select(ReviewDecision)
                .where(
                    ReviewDecision.tenant_id == review.tenant_id,
                    ReviewDecision.review_id == review.id,
                    ReviewDecision.round == review.round,
                )
                .order_by(ReviewDecision.created_at)
            )
        ).scalars()
    )


async def may_read_release_under_review(
    ctx: AppContext, session: AsyncSession, actor: Actor, app: App, release: Release
) -> bool:
    """Whether the caller is a reviewer of an open review of exactly this release.

    The reviewer must see what they decide on, also while the app is private
    or still belongs to another team (a release that moves the app is
    reviewed by the new team, ADR-0060, but the app's live release is only
    visible to the old one). Reviewer means: claimed the review, was
    delegated a role for it, or passes :func:`_eligibility` for one of its
    required roles, the same check as claim and approve. Being in the review
    queue is not enough, and this opens neither other releases of the app
    nor its drafts or history.
    """
    reviews = (
        (
            await session.execute(
                select(Review).where(
                    Review.tenant_id == actor.tenant,
                    Review.release_id == release.id,
                    Review.status == "open",
                )
            )
        )
        .scalars()
        .all()
    )
    for review in reviews:
        if review.claimed_by == actor.sub:
            return True
        for role in review.required_roles:
            try:
                await _eligibility(ctx, session, actor, review, app, release, str(role))
            except (ProblemError, ValueError):
                continue
            return True
    return False


async def actionable_roles(
    ctx: AppContext, session: AsyncSession, actor: Actor, review: Review, app: App, release: Release
) -> list[str]:
    """Required roles of an open review the caller may act under now.

    Runs :func:`_eligibility` per role, so delegation, Q4 team membership and
    peers count exactly as on claim and approve. The requester gets no role
    while the platform four-eyes setting is on (separation of duties); while
    it is off she may approve her own version (Fidonis/papaia#808). Commit
    authorship is only checked on the decision itself, because it needs the
    repository.
    """
    if review.status != "open":
        return []
    if release.requested_by == actor.sub and four_eyes.current(ctx.settings).required:
        return []
    decided = {d.role for d in await _decisions(session, review)}
    roles: list[str] = []
    for role in review.required_roles:
        if role in decided:
            continue
        try:
            await _eligibility(ctx, session, actor, review, app, release, str(role))
        except (ProblemError, ValueError):
            continue
        roles.append(role)
    return roles


async def _commit_refs(
    session: AsyncSession, tenant: str, app_id: uuid.UUID, shas: Collection[str]
) -> tuple[tuple[CommitRef, ...], bool]:
    """The authors of the commits, and whether every one of them is known."""
    if not shas:
        return (), True
    rows = (
        (
            await session.execute(
                select(Commit).where(
                    Commit.tenant_id == tenant, Commit.app_id == app_id, Commit.sha.in_(shas)
                )
            )
        )
        .scalars()
        .all()
    )
    refs = [
        CommitRef(
            author_sub=row.author_sub,
            co_author_subs=frozenset(str(s) for s in row.co_author_subs),
        )
        for row in rows
    ]
    return tuple(refs), {row.sha for row in rows} == set(shas)


async def _authors(  # noqa: PLR0913 - the facts of one question
    ctx: AppContext,
    session: AsyncSession,
    app: App,
    release: Release,
    people: Sequence[str],
    *,
    refusing: bool = False,
) -> tuple[tuple[CommitRef, ...], tuple[CommitRef, ...]]:
    """Who wrote what no review approved yet, and for a copy who of ``people`` wrote the original.

    Not the commits since the last approved version: that version may be newer
    than this one, or have dropped files this one brings back, and whoever wrote
    them must not be the one who approves them now. The authors of an original
    are kept as pseudonyms, so the people the question is about are compared.
    """
    behind = await provenance.commits_behind(
        ctx, session, app, release.commit_sha, without=release.id
    )
    commits, known = await _commit_refs(session, app.tenant_id, app.id, behind.commits)
    if not refusing and not (known and behind.origin.complete):
        # An unknown author: separation of duties cannot be shown, so fail closed.
        raise conflict("history_incomplete", "The commit history of this release is incomplete.")
    names = await provenance.names_of(ctx, session, app.tenant_id, people)
    origin = tuple(CommitRef(author_sub=p) for p in people if names[p] & behind.origin.authors)
    return commits, origin


async def _sod(  # noqa: PLR0913 - the facts of one decision
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    review: Review,
    app: App,
    release: Release,
    delegated_from: str | None,
    *,
    refusing: bool = False,
) -> dict[str, bool]:
    """Separation of duties for one decision; returns the audit detail of a self-approval.

    Two entries are two people, unless the platform's four eyes are off: then
    one person may decide both, except in tier K (ADR-0109). ``refusing``: a
    version whose authors are not all known can still be sent back.
    """
    people = [actor.sub, *([delegated_from] if delegated_from else [])]
    commits, origin = await _authors(ctx, session, app, release, people, refusing=refusing)
    decisions = [d for d in await _decisions(session, review) if d.decision == "approve"]
    involved = {
        release.requested_by,
        actor.sub,
        *(s for c in (*commits, *origin) for s in c.subjects),
        *(d.approver_sub for d in decisions),
    }
    if delegated_from:
        involved.add(delegated_from)
    links = await identity_links(session, app.tenant_id, involved)
    result = check_separation_of_duties(
        actor.principal,
        SodContext(
            requester_sub=release.requested_by,
            commits=commits,
            fork_origin_commits=origin,
            identity_links=links,
            delegated_from=delegated_from,
        ),
    )
    setting = four_eyes.current(ctx.settings)
    found: tuple[SodViolation, ...] = result.violations
    self_approval = not setting.required and waivable(found)
    if self_approval:
        found = ()
    violations = [v.value for v in found]
    my_key = actor.principal.identity_key
    distinct = setting.required or review.tier == RiskTier.K.value
    for decision in decisions if distinct else ():
        other = links.get(decision.approver_sub)
        other_key = f"person:{other}" if other else f"sub:{decision.approver_sub}"
        if decision.approver_sub == actor.sub or other_key == my_key:
            violations.append("approver_not_distinct")
            break
    if violations:
        own_version = any(v is not SodViolation.NON_PERSONAL_ACCOUNT for v in found)
        error = denied(
            ReasonCode.SEPARATION_OF_DUTIES,
            message_key=SELF_REVIEW_MESSAGE_KEY if own_version else None,
            violations=sorted(set(violations)),
        )
        if own_version:
            # STUDIO-REVIEW-001 names the missing second person (S-14 Nr. 2).
            error.extra.update({"error_code": SELF_REVIEW_CODE, "kit_code": KIT_SELF_REVIEW_CODE})
        error.audit.append(
            {
                "tenant": review.tenant_id,
                "event_type": TrailEventType.REVIEW_SOD_DENIED,
                "actor_sub": actor.sub,
                "now": ctx.clock(),
                "subject": _subject(review),
                "data": {"violations": sorted(set(violations)), "four_eyes": setting.value},
            }
        )
        raise error
    return dict(self_approval_detail(setting, self_approval=self_approval))


async def _load(
    session: AsyncSession, actor: Actor, review_id: uuid.UUID
) -> tuple[Review, App, Release]:
    """The open review with its app and version, locked in the order of every other change.

    App first (:func:`~papaia_studio_control_plane.services.common.lock_apps`), then the
    version, then the review; each as it is once the lock is held.
    """
    ids = (
        await session.execute(
            select(Review.app_id, Review.release_id).where(
                Review.tenant_id == actor.tenant, Review.id == review_id
            )
        )
    ).one_or_none()
    if ids is None:
        raise not_found("review")
    app = await get_app(session, actor.tenant, ids.app_id, for_update=True)
    release = await get_release(session, app, ids.release_id, for_update=True)
    review = await get_review(session, actor.tenant, review_id, for_update=True)
    if review.status != "open":
        raise conflict("review_closed", "The review is already decided.")
    return review, app, release


async def claim(
    ctx: AppContext, session: AsyncSession, actor: Actor, review_id: uuid.UUID, role: str
) -> Review:
    """Claim an open review (signals work in progress; grants nothing)."""
    review, app, release = await _load(session, actor, review_id)
    await _eligibility(ctx, session, actor, review, app, release, role)
    if review.claimed_by not in {None, actor.sub} and not await deputies.is_deputy(
        session,
        review.tenant_id,
        str(review.claimed_by),
        actor.sub,
        deputies.names_of([_entry(review, role)]),
        ctx.clock(),
    ):
        # A named deputy may take over (S2); eligibility was checked above.
        raise conflict("review_claimed", "Someone else is working on this review.")
    review.claimed_by = actor.sub
    review.claimed_at = ctx.clock()
    await ctx.trail.append(
        session,
        tenant=review.tenant_id,
        event_type=TrailEventType.REVIEW_CLAIMED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject=_subject(review),
        data={"role": role},
    )
    await session.flush()
    return review


async def approve(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    review_id: uuid.UUID,
    role: str,
    comment: str | None,
) -> Review:
    """Approve one entry; the review completes when every entry is approved."""
    review, app, release = await _load(session, actor, review_id)
    delegated_from = await _eligibility(ctx, session, actor, review, app, release, role)
    self_approval = await _sod(ctx, session, actor, review, app, release, delegated_from)
    done = {d.role for d in await _decisions(session, review) if d.decision == "approve"}
    if role in done:
        raise conflict("role_already_approved", "This approval has already been given.")
    now = ctx.clock()
    session.add(
        ReviewDecision(
            tenant_id=review.tenant_id,
            review_id=review.id,
            approver_sub=actor.sub,
            role=role,
            decision="approve",
            reason=comment,
            delegated_from=delegated_from,
            round=review.round,
            self_approval=bool(self_approval),
        )
    )
    await ctx.trail.append(
        session,
        tenant=review.tenant_id,
        event_type=TrailEventType.REVIEW_APPROVED,
        actor_sub=actor.sub,
        now=now,
        subject=_subject(review),
        data={
            "role": role,
            "delegated": delegated_from is not None,
            **self_approval,
        },
    )
    if set(review.required_roles) <= {*done, role}:
        review.status = "approved"
        review.closed_at = now
        release.reviewed = True
        release.self_approved = bool(self_approval) or any(
            d.self_approval for d in await _decisions(session, review)
        )
        await approval_debt.settle_successors(session, release)
        if review.kind == "pre":
            release.status = ReleaseStatus.APPROVED
            await works_council.mirror_review_approval(session, release, now)
            if release.promote_on_approval and await overtaken(session, app, release, review):
                # Its owners decide whether it still replaces what runs now.
                release.promote_on_approval = False
            if release.promote_on_approval:
                await promote_unless_held(ctx, session, app, release, release.requested_by, now)
            elif app.state == AppState.IN_REVIEW:
                app.state = AppState.RELEASED if app.current_release_id else AppState.DRAFT
        # Shares waiting for review take effect with the approved version (S-13 no. 3).
        activated = await free_shares.put_in_force(
            ctx, session, app, release, review, actor.sub, now
        )
        # One notice to the author, one to the people the shares newly reach (S-14 no. 5, 6).
        labels, organisation = await studio_notices.queue_app_shared(
            session, app, release, actor.sub, activated
        )
        await studio_notices.queue_review_result(
            session,
            app,
            release,
            actor.sub,
            approved=True,
            shared_with=labels,
            shared_with_organisation=organisation,
            waits_for_owner=waits_for_owner(app, release, review),
        )
        await notify(
            session,
            review.tenant_id,
            release.requested_by,
            "review.approved",
            app_id=app.id,
            data={"release_id": str(release.id)},
        )
        if waits_for_owner(app, release, review):
            for sub in sorted(set((await owner_subs(session, app)).values())):
                await notify(
                    session,
                    review.tenant_id,
                    sub,
                    "release.approved_not_live",
                    app_id=app.id,
                    data={"release_id": str(release.id), "number": release.number},
                )
    await session.flush()
    return review


def waits_for_owner(app: App, release: Release, review: Review) -> bool:
    """Whether the approved version runs only once an owner puts it live."""
    return (
        review.kind == "pre"
        and review.status == "approved"
        and release.status == ReleaseStatus.APPROVED
        and not release.promote_on_approval
        and release.promoted_at is None
        and app.current_release_id != release.id
    )


async def reject(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    review_id: uuid.UUID,
    role: str,
    reason: str,
) -> Review:
    """Reject with a reason. A rejected post/sample review freezes the live release."""
    review, app, release = await _load(session, actor, review_id)
    delegated_from = await _eligibility(ctx, session, actor, review, app, release, role)
    await _sod(ctx, session, actor, review, app, release, delegated_from, refusing=True)
    now = ctx.clock()
    session.add(
        ReviewDecision(
            tenant_id=review.tenant_id,
            review_id=review.id,
            approver_sub=actor.sub,
            role=role,
            decision="reject",
            reason=reason,
            delegated_from=delegated_from,
            round=review.round,
        )
    )
    review.status = "rejected"
    review.closed_at = now
    if review.kind == "pre":
        release.status = ReleaseStatus.REJECTED
        if app.state == AppState.IN_REVIEW:
            app.state = AppState.RELEASED if app.current_release_id else AppState.DRAFT
    elif app.current_release_id == release.id:
        await set_frozen(
            ctx, session, app, frozen=True, actor_sub=actor.sub, reason="review_rejected"
        )
    await ctx.trail.append(
        session,
        tenant=review.tenant_id,
        event_type=TrailEventType.REVIEW_REJECTED,
        actor_sub=actor.sub,
        now=now,
        subject=_subject(review),
        data={"role": role, "kind": review.kind},
    )
    # The reason stays in Studio; the notice says only where to read it (S-14 no. 5).
    await studio_notices.queue_review_result(session, app, release, actor.sub, approved=False)
    await notify(
        session,
        review.tenant_id,
        release.requested_by,
        "review.rejected",
        app_id=app.id,
        data={"release_id": str(release.id)},
    )
    await session.flush()
    return review


async def request_changes(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    review_id: uuid.UUID,
    role: str,
    comment: str,
) -> Review:
    """Send a pre-release review back to the author with a comment (ADR-0065).

    Same eligibility and separation of duties as a rejection. The review is
    closed as ``returned`` and the release does not go live; the author
    answers with a new version, which gets a new review. Post and sample
    reviews concern a live release and still need approve or reject, so a
    reviewer cannot close them without a verdict.
    """
    review, app, release = await _load(session, actor, review_id)
    if review.kind != "pre":
        raise conflict(
            "review_not_returnable", "Only reviews before release can be sent back for changes."
        )
    delegated_from = await _eligibility(ctx, session, actor, review, app, release, role)
    await _sod(ctx, session, actor, review, app, release, delegated_from, refusing=True)
    now = ctx.clock()
    session.add(
        ReviewDecision(
            tenant_id=review.tenant_id,
            review_id=review.id,
            approver_sub=actor.sub,
            role=role,
            decision="changes",
            reason=comment,
            delegated_from=delegated_from,
            round=review.round,
        )
    )
    review.status = "returned"
    review.closed_at = now
    release.status = ReleaseStatus.RETURNED
    if app.state == AppState.IN_REVIEW:
        app.state = AppState.RELEASED if app.current_release_id else AppState.DRAFT
    await ctx.trail.append(
        session,
        tenant=review.tenant_id,
        event_type=TrailEventType.REVIEW_CHANGES_REQUESTED,
        actor_sub=actor.sub,
        now=now,
        subject=_subject(review),
        data={"role": role, "delegated": delegated_from is not None},
    )
    await notify(
        session,
        review.tenant_id,
        release.requested_by,
        "review.changes_requested",
        app_id=app.id,
        data={"release_id": str(release.id), "comment": comment},
    )
    await session.flush()
    return review


async def delegate(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    review_id: uuid.UUID,
    role: str,
    to_sub: str,
) -> ReviewDelegation:
    """Delegate one role of one review to another active person."""
    review, app, release = await _load(session, actor, review_id)
    preset = await active_preset(ctx, session, actor.tenant)
    held = await _held(
        session, actor.principal, _entry(review, role), release, app, preset, ctx.clock()
    )
    if not held:
        raise forbidden("role_required", "Only somebody who may decide can delegate it.")
    if _from_groups(held):
        await _check_fresh_groups(session, actor)
    if to_sub == actor.sub:
        raise unprocessable("delegate_to_self", "Delegate to another person.")
    target = await principal_from_cache(session, ctx.signer, actor.tenant, to_sub)
    if target is None:
        raise unprocessable("delegate_unknown", "The delegate must be an active, known account.")
    commits, origin = await _authors(ctx, session, app, release, [to_sub])
    authors = {release.requested_by, *(s for c in (*commits, *origin) for s in c.subjects)}
    links = await identity_links(session, actor.tenant, authors)
    if to_sub in authors or (target.person_id and target.person_id in links.values()):
        raise unprocessable(
            "delegate_is_author", "Whoever worked on this version cannot decide for somebody else."
        )
    row = await _delegation(session, review, role, to_sub)
    if row is None:
        row = ReviewDelegation(
            tenant_id=review.tenant_id,
            review_id=review.id,
            role=role,
            from_sub=actor.sub,
            to_sub=to_sub,
        )
        session.add(row)
    else:
        # Given again, for example after a change of groups: it counts from now.
        row.from_sub = actor.sub
        row.created_at = func.now()
    await ctx.trail.append(
        session,
        tenant=review.tenant_id,
        event_type=TrailEventType.REVIEW_DELEGATED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject=_subject(review),
        data={
            "role": role,
            "to": await ctx.trail.pseudonymize(session, actor.tenant, to_sub),
        },
    )
    await notify(
        session,
        review.tenant_id,
        to_sub,
        "review.delegated",
        app_id=app.id,
        data={"review_id": str(review.id), "role": role},
    )
    await session.flush()
    return row


async def may_review(ctx: AppContext, session: AsyncSession, actor: Actor) -> bool:
    """Whether the caller may have reviews to decide without holding a review role.

    Colleagues where the active preset lets a peer approve, people whom the
    approval rules or an open review name (also through a group), and people a
    review was delegated to or who claimed one.
    """
    if await approval_rules.named_somewhere(session, actor):
        return True
    preset = await active_preset(ctx, session, actor.tenant)
    level = actor.principal.qualification(
        ctx.clock(), baseline=preset.baseline_level, grace_days=preset.qualification.grace_days
    ).level
    if level >= QualificationLevel.Q2 and any(
        ApproverRole.PEER in preset.review_requirement(tier).approver_roles for tier in RiskTier
    ):
        return True
    query = queue_query(actor, None, q4=level >= QualificationLevel.Q4)
    return (await session.execute(query.limit(1))).first() is not None


def queue_query(actor: Actor, status: str | None, *, q4: bool, q2: bool = False) -> Select[Review]:
    """Reviews the caller can act on (compliance readers see all).

    ``q2``: the caller is qualified to share with a team, so reviews that a
    peer may decide are listed too (the exact reach is checked on decision).
    """
    query = select(Review).where(Review.tenant_id == actor.tenant)
    if status:
        query = query.where(Review.status == status)
    if actor.has_role(*COMPLIANCE_READERS):
        return query
    roles = [
        r.value
        for r in ApproverRole
        if (platform := approver_platform_role(r)) is not None
        and platform.value in actor.principal.roles
    ]
    if q4 and ApproverRole.TEAM_REVIEWER.value not in roles:
        roles.append(ApproverRole.TEAM_REVIEWER.value)
    if q2:
        roles.append(ApproverRole.PEER.value)
    delegated = select(ReviewDelegation.review_id).where(
        ReviewDelegation.tenant_id == actor.tenant, ReviewDelegation.to_sub == actor.sub
    )
    conditions = [
        Review.id.in_(delegated),
        Review.claimed_by == actor.sub,
        _names(actor, roles),
    ]
    if roles:
        # Reviews of earlier releases name roles only.
        conditions.append(Review.required_roles.op("?|")(array(roles)))
    return query.where(and_(or_(*conditions)))


def _names(actor: Actor, roles: Sequence[str]) -> ColumnElement[bool]:
    """An alternative of the review names the caller, one of their groups or ``roles``."""
    entry = func.jsonb_array_elements(Review.entries).table_valued(
        column("value", JSONB), name="entry"
    )
    alternative = func.jsonb_array_elements(entry.c.value.op("->")("alternatives")).table_valued(
        column("value", JSONB), name="alternative"
    )
    kind, ident = (alternative.c.value.op("->>")(name) for name in ("kind", "id"))
    return (
        select(literal(1))
        .select_from(entry.join(alternative, true()))
        .where(
            or_(
                and_(kind == "person", ident == actor.sub),
                and_(kind == "group", ident.in_(sorted(actor.principal.groups))),
                and_(kind == "role", ident.in_(list(roles))),
            )
        )
        .correlate(Review)
        .exists()
    )


async def reassign(
    ctx: AppContext, session: AsyncSession, actor: Actor, review_id: uuid.UUID, reason: str
) -> Review:
    """Move an open review to the approvers of the rule in force today (ADR-0109).

    For a review nobody can decide any more: the group is gone, the person left.
    It never decides anything: the review stays open, approvals given so far no
    longer count, and a rule that asks for nobody still leaves the preset's
    approvers. What the version was requested under stays with the version.
    """
    actor.require_role(Role.PLATFORM_ADMIN)
    review, app, release = await _load(session, actor, review_id)
    preset = await active_preset(ctx, session, actor.tenant)
    requirement = await approval_rules.requirement_for(
        ctx,
        session,
        app,
        manifest_from_mapping(release.manifest),
        release.commit_sha,
        approval_rules.stored_assessment(release, preset),
        preset,
        personal=True,
        always=True,
    )
    before = approval_rules.entries_of(review)
    entries = [e.to_dict() for e in requirement.entries]
    if [e["key"] for e in before] == [e["key"] for e in entries]:
        raise conflict(
            "approvers_unchanged",
            "The rule in force names the same approvers. Change the approval rules first.",
        )
    review.entries = entries
    review.required_roles = [e["key"] for e in entries]
    review.round += 1
    review.claimed_by = None
    review.claimed_at = None
    review.overdue_notified_at = None
    review.escalated_at = None
    await ctx.trail.append(
        session,
        tenant=review.tenant_id,
        event_type=TrailEventType.REVIEW_REASSIGNED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject=_subject(review),
        data={
            "before": [e["key"] for e in before],
            "after": review.required_roles,
            "rules_version": requirement.rules_version,
            "reason": reason,
        },
    )
    await notify_approvers(
        session,
        review.tenant_id,
        entries,
        preset.review_fallback.notify_roles,
        "review.requested",
        app_id=app.id,
        data={"review_id": str(review.id), "due_at": review.due_at.isoformat()},
    )
    await session.flush()
    return review
