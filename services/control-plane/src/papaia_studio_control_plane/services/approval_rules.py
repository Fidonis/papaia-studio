"""The administrators' approval rules: document, effective requirement, reachability (ADR-0109).

The rules are the configuration document ``approval-rules/default``, stored and
versioned by :mod:`~papaia_studio_control_plane.services.configdocs` like the
other documents, and deliberately not part of the preset: choosing a size
profile replaces the preset and would erase them, and an older image refuses a
preset with a field it does not know.

:func:`requirement_for` is the one answer to "who approves this version, and
when". The preview the author reads, the release request and an
administrator's reassignment all call it.
"""

from __future__ import annotations

import dataclasses
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Literal

from pydantic import ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import unprocessable
from papaia_studio_control_plane.models import (
    App,
    AppShare,
    ConfigDocument,
    DataView,
    PrincipalRecord,
    Release,
    Review,
)
from papaia_studio_control_plane.services import configdocs, provenance
from papaia_studio_control_plane.services.group_directory import with_group_ids
from papaia_studio_core.approvals import (
    ERASED_PREFIX,
    ApprovalFacts,
    ApprovalMode,
    ApprovalRequirement,
    ApprovalRules,
    Approver,
    Label,
    alternatives_of,
    effective_requirement,
    entries_from_roles,
    facts_from_manifest,
)
from papaia_studio_core.classes import parse_data_class
from papaia_studio_core.manifest import Manifest, manifest_from_mapping
from papaia_studio_core.presets import Preset
from papaia_studio_core.principal import Principal
from papaia_studio_core.risk import (
    ApproverRole,
    ReviewRequirement,
    RiskAssessment,
    RiskTier,
    TriggerCode,
    WorksCouncilRoute,
)
from papaia_studio_core.scopes import ScopeKind, scopes_from_manifest

__all__ = [
    "COLLECTION",
    "NAME",
    "Rules",
    "approvals_of",
    "covers",
    "deciders",
    "entries_of",
    "entries_out",
    "facts_of",
    "load",
    "members",
    "prepare",
    "reachable",
    "requirement_for",
    "share_requirement",
    "share_tier",
    "stored_assessment",
    "stored_requirement",
    "with_labels",
]

COLLECTION: Final = "approval-rules"
NAME: Final = "default"
#: People named from the cache per group; a warning needs one, a mail a few.
_MEMBER_LIMIT = 500


@dataclass(frozen=True, slots=True)
class Rules:
    """The document in force; ``spec`` is ``None`` without one."""

    spec: ApprovalRules | None = None
    version: int = 0
    updated_at: datetime | None = None
    updated_by: str | None = None


async def load(session: AsyncSession, tenant: str) -> Rules:
    """The rules in force."""
    row: ConfigDocument | None = await configdocs.get_document(session, tenant, COLLECTION, NAME)
    if row is None:
        return Rules()
    return Rules(
        ApprovalRules.model_validate(row.spec), row.version, row.updated_at, row.updated_by
    )


# -- names and checks -------------------------------------------------------------------


async def _people(
    session: AsyncSession, tenant: str, subs: Iterable[str]
) -> dict[str, PrincipalRecord]:
    wanted = sorted(set(subs))
    if not wanted:
        return {}
    rows = await session.execute(
        select(PrincipalRecord).where(
            PrincipalRecord.tenant_id == tenant,
            PrincipalRecord.sub.in_(wanted),
            PrincipalRecord.active.is_(True),
            PrincipalRecord.account_type == "personal",
        )
    )
    return {r.sub: r for r in rows.scalars()}


def _group_labels(ctx: AppContext) -> dict[str, Label]:
    directory = ctx.groups.current()
    if directory is None:
        return {}
    return {
        g.id: Label(de=g.display_name["de"][:200], en=g.display_name["en"][:200])
        for g in directory.groups
    }


async def _current_labels(
    ctx: AppContext, session: AsyncSession, tenant: str, approvers: Collection[Approver]
) -> dict[tuple[str, str], Label]:
    """Names of today for the people and groups that still exist."""
    groups = _group_labels(ctx)
    people = await _people(session, tenant, (a.id for a in approvers if a.kind == "person"))
    found: dict[tuple[str, str], Label] = {}
    for approver in approvers:
        if approver.kind == "group" and approver.id in groups:
            found["group", approver.id] = groups[approver.id]
        elif approver.kind == "person" and approver.id in people:
            name = (people[approver.id].display_name or approver.id)[:200]
            found["person", approver.id] = Label(de=name, en=name)
    return found


async def prepare(
    ctx: AppContext,
    session: AsyncSession,
    tenant: str,
    spec: Mapping[str, Any],
    stored: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """The document as it is stored: people and groups checked and named.

    A person or group nobody knows is refused, unless the document in force
    names it already: an administrator can then change another row before
    replacing the approver who left.
    """
    rules = ApprovalRules.model_validate(spec)
    approvers = rules.approvers()
    labels = await _current_labels(ctx, session, tenant, approvers)
    kept: dict[tuple[str, str], Label | None] = {}
    if stored is not None:
        try:
            kept = {
                (a.kind, a.id): a.label for a in ApprovalRules.model_validate(stored).approvers()
            }
        except ValidationError:  # pragma: no cover - stored documents were checked
            kept = {}
    for approver in approvers:
        key = (approver.kind, approver.id)
        if approver.kind == "role" or key in labels or key in kept:
            continue
        if approver.kind == "person":
            raise unprocessable(
                "approver_unknown", "No active person has this account id.", approver=approver.id
            )
        raise unprocessable(
            "approver_group_unknown",
            "The directory of the platform has no group with this id.",
            approver=approver.id,
        )

    def named(approver: Approver) -> Approver:
        key = (approver.kind, approver.id)
        return approver.model_copy(update={"label": labels.get(key) or kept.get(key)})

    return _renamed(rules, named).model_dump(mode="json", exclude_none=True)


def _renamed(rules: ApprovalRules, named: Any) -> ApprovalRules:
    def entry(value: Any) -> Any:
        return value.model_copy(
            update={"alternatives": tuple(named(a) for a in value.alternatives)}
        )

    return rules.model_copy(
        update={
            "tiers": {
                tier: row.model_copy(update={"entries": tuple(entry(e) for e in row.entries)})
                for tier, row in rules.tiers.items()
            },
            "additional": tuple(
                r.model_copy(update={"entry": entry(r.entry)}) for r in rules.additional
            ),
        }
    )


async def with_labels(
    ctx: AppContext, session: AsyncSession, tenant: str, requirement: ApprovalRequirement
) -> ApprovalRequirement:
    """``requirement`` with the names of today; a vanished approver keeps the last one."""
    approvers = [a for e in requirement.entries for a in e.alternatives]
    labels = await _current_labels(ctx, session, tenant, approvers)
    return dataclasses.replace(
        requirement,
        entries=tuple(
            dataclasses.replace(
                e,
                alternatives=tuple(
                    a.model_copy(update={"label": labels.get((a.kind, a.id), a.label)})
                    for a in e.alternatives
                ),
            )
            for e in requirement.entries
        ),
    )


# -- the effective requirement ----------------------------------------------------------


async def facts_of(session: AsyncSession, tenant: str, manifest: Manifest) -> ApprovalFacts:
    """What the additional rules ask about a version."""
    views = {s.resource for s in scopes_from_manifest(manifest) if s.kind is ScopeKind.VIEW}
    sources: dict[str, str] = {}
    if views:
        rows = await session.execute(
            select(DataView.name, DataView.definition["source"].astext).where(
                DataView.tenant_id == tenant, DataView.name.in_(sorted(views))
            )
        )
        sources = {view: source for view, source in rows.all() if source}
    return facts_from_manifest(manifest, sources)


async def _untrusted(
    ctx: AppContext, session: AsyncSession, app: App, sha: str, *, personal: bool
) -> Literal["import", "service_account"] | None:
    """Why nobody may skip the approval: files from outside, or no person asked for it.

    An uploaded file counts until a review approved a version that contains
    it, also when a private version went live in between, and in a copy of the
    app and its copies (:mod:`~papaia_studio_control_plane.services.provenance`).
    """
    if not personal:
        return "service_account"
    return "import" if await provenance.contains_upload(ctx, session, app, sha) else None


async def share_tier(
    ctx: AppContext, session: AsyncSession, app: App, preset: Preset, *, waiting: bool = True
) -> RiskTier:
    """The tier the people reached by the app's shares ask for; G without such a share.

    A share widens the audience outside the manifest, so the classification of
    the version does not know it: a team at least, the organisation or many
    people the next tier. The size of a group is only known from sign-ins. A
    group nobody of which was seen counts as many, never as few. ``waiting``:
    count the shares that wait for a review too, not only those in force.
    """
    states = ("active", "pending_review") if waiting else ("active",)
    rows = (
        await session.execute(
            select(AppShare.audience_kind, AppShare.principal, AppShare.from_manifest).where(
                AppShare.tenant_id == app.tenant_id,
                AppShare.app_id == app.id,
                AppShare.state.in_(states),
                AppShare.audience_kind != "only_me",
            )
        )
    ).all()
    if not rows:
        return RiskTier.G
    if any(kind == "organisation" for kind, _, _ in rows):
        return RiskTier.H
    reached = {who for kind, who, _ in rows if kind == "persons" and who}
    for kind, who, from_manifest in rows:
        if kind == "idp_group" and who:
            known = await members(ctx, session, app.tenant_id, who)
            if not known and not from_manifest:
                return RiskTier.H
            reached |= known
    return RiskTier.H if len(reached) > preset.reach_review_threshold else RiskTier.T


async def _widened(  # noqa: PLR0913 - the facts of one version
    ctx: AppContext,
    session: AsyncSession,
    app: App,
    risk: RiskAssessment,
    preset: Preset,
    rules: Rules,
    *,
    waiting: bool,
) -> RiskAssessment:
    """``risk`` with the people the shares reach counted in.

    A version for its author alone is harmless only while the app is shared
    with nobody: the shares decide who opens it, not the manifest. Above that,
    the tier of the shares counts where the administrators set a row; without
    one, the approvers of the version decide its shares too (S-13 no. 3).
    """
    if risk.tier > RiskTier.G and not (rules.spec is not None and rules.spec.tiers):
        return risk
    return _at_tier(risk, await share_tier(ctx, session, app, preset, waiting=waiting), preset)


def _at_tier(risk: RiskAssessment, tier: RiskTier, preset: Preset) -> RiskAssessment:
    """``risk`` raised to ``tier``, with the preset's approvers of that tier."""
    if tier <= risk.tier:
        return risk
    needed: ReviewRequirement = preset.review_requirement(tier)
    extra = [r for r in risk.required_approver_roles if r is ApproverRole.WORKS_COUNCIL]
    return dataclasses.replace(
        risk,
        tier=tier,
        required_approver_roles=(*needed.approver_roles, *extra),
        sla_working_days=needed.sla_working_days,
        post_review_allowed=preset.post_review_allowed(tier),
    )


async def requirement_for(  # noqa: PLR0913 - the facts of one version
    ctx: AppContext,
    session: AsyncSession,
    app: App,
    manifest: Manifest,
    sha: str,
    risk: RiskAssessment,
    preset: Preset,
    *,
    personal: bool,
    always: bool = False,
    waiting: bool = True,
) -> ApprovalRequirement:
    """Who approves the version ``sha`` of ``app``, and when (preview, request, reassignment).

    ``personal``: a person requested it, not a service account. ``always``: see
    :func:`~papaia_studio_core.approvals.effective_requirement`. ``waiting``:
    whether shares that wait count (a version that goes live takes none along).
    """
    rules = await load(session, app.tenant_id)
    risk = await _widened(ctx, session, app, risk, preset, rules, waiting=waiting)
    if rules.spec is None:
        return await with_labels(ctx, session, app.tenant_id, effective_requirement(risk, preset))
    facts = await facts_of(session, app.tenant_id, manifest)
    if risk.tier > RiskTier.G:
        facts = dataclasses.replace(
            facts, untrusted=await _untrusted(ctx, session, app, sha, personal=personal)
        )
    return await with_labels(
        ctx,
        session,
        app.tenant_id,
        effective_requirement(
            risk, preset, rules.spec, facts, rules_version=rules.version, always=always
        ),
    )


async def share_requirement(
    ctx: AppContext, session: AsyncSession, app: App, release: Release, preset: Preset
) -> ApprovalRequirement:
    """Who approves the waiting shares of the version that runs already."""
    rules = await load(session, app.tenant_id)
    risk = await _widened(
        ctx, session, app, stored_assessment(release, preset), preset, rules, waiting=True
    )
    facts = await facts_of(session, app.tenant_id, manifest_from_mapping(release.manifest))
    if rules.spec is not None:
        untrusted = await _untrusted(ctx, session, app, release.commit_sha, personal=True)
        facts = dataclasses.replace(facts, untrusted=untrusted)
    return effective_requirement(risk, preset, rules.spec, facts, rules_version=rules.version)


# -- frozen requirements ----------------------------------------------------------------


def stored_assessment(release: Release, preset: Preset) -> RiskAssessment:
    """The tier and triggers frozen with ``release``, with the approvers ``preset`` asks for now."""
    risk = release.risk or {}
    tier = RiskTier(release.tier)
    needed = preset.review_requirement(tier)
    roles = list(needed.approver_roles)
    codes = {t.get("code") for t in risk.get("triggers") or [] if isinstance(t, dict)}
    try:
        council = WorksCouncilRoute(str(risk.get("works_council")))
    except ValueError:
        council = WorksCouncilRoute.NOT_REQUIRED
    if TriggerCode.EGRESS.value in codes and ApproverRole.ISO not in roles:
        roles.append(ApproverRole.ISO)
    if council is WorksCouncilRoute.APPROVAL and ApproverRole.WORKS_COUNCIL not in roles:
        roles.append(ApproverRole.WORKS_COUNCIL)
    return RiskAssessment(
        tier=tier,
        triggers=(),
        required_approver_roles=tuple(roles),
        sla_working_days=needed.sla_working_days,
        post_review_allowed=preset.post_review_allowed(tier),
        data_class=parse_data_class(release.data_class),
        works_council=council,
    )


def stored_requirement(release: Release) -> dict[str, Any] | None:
    """The requirement frozen with ``release``; ``None`` for versions of earlier releases."""
    found = (release.risk or {}).get("requirement")
    return found if isinstance(found, dict) else None


def entries_of(review: Review) -> list[dict[str, Any]]:
    """The entries of a review; a review of an earlier release names roles only."""
    found = [e for e in review.entries or [] if isinstance(e, dict) and e.get("key")]
    return found or entries_from_roles(str(r) for r in review.required_roles)


def approvals_of(entries: Iterable[Mapping[str, Any]]) -> Counter[tuple[tuple[str, str], ...]]:
    """What entries ask for, however they are named, and how often: two of a group are two."""
    return Counter(_identity(alternatives_of(e)) for e in entries)


def covers(review: Review, requirement: ApprovalRequirement) -> bool:
    """Whether the entries of ``review`` include everything ``requirement`` asks for."""
    if requirement.mode is ApprovalMode.NONE:
        return True
    return approvals_of(e.to_dict() for e in requirement.entries) <= approvals_of(
        entries_of(review)
    )


def entries_out(entries: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Wire shape of frozen entries (``ApprovalEntryOut``): names, no account or group ids."""
    return [
        {
            "key": e["key"],
            "origin": e.get("origin", "preset"),
            "because": e.get("because"),
            "alternatives": [
                {
                    "kind": a["kind"],
                    "role": a["id"] if a["kind"] == "role" else None,
                    "label": a.get("label"),
                }
                for a in alternatives_of(e)
            ],
        }
        for e in entries
    ]


# -- who can decide ---------------------------------------------------------------------


def _names_of_group(ctx: AppContext, group_id: str) -> list[str]:
    """What a sign-in may carry for the group: its id and path."""
    directory = ctx.groups.current()
    group = next((g for g in directory.groups if g.id == group_id), None) if directory else None
    return [group_id] if group is None else [group_id, group.path, group.path.lstrip("/")]


async def members(ctx: AppContext, session: AsyncSession, tenant: str, group_id: str) -> set[str]:
    """Active people known to be in the group (from their last sign-in)."""
    rows = await session.execute(
        select(PrincipalRecord.sub, PrincipalRecord.groups)
        .where(
            PrincipalRecord.tenant_id == tenant,
            PrincipalRecord.active.is_(True),
            PrincipalRecord.account_type == "personal",
            PrincipalRecord.groups.op("?|")(array(_names_of_group(ctx, group_id))),
        )
        .limit(_MEMBER_LIMIT)
    )
    directory = ctx.groups.current()
    return {
        sub
        for sub, groups in rows.all()
        if group_id
        in with_group_ids(
            Principal(sub=sub, tenant=tenant, groups=frozenset(str(g) for g in groups)), directory
        ).groups
    }


#: Roles without a list of holders: whoever is qualified may decide.
_OPEN_ROLES = frozenset({ApproverRole.PEER.value, ApproverRole.TEAM_REVIEWER.value})

Problem = Literal["person_inactive", "person_erased", "group_missing", "group_empty", "role_empty"]


async def deciders(
    ctx: AppContext, session: AsyncSession, tenant: str, alternatives: Sequence[Mapping[str, Any]]
) -> tuple[set[str] | None, dict[tuple[str, str], Problem]]:
    """Who can decide an entry, and what is wrong with each alternative.

    ``None`` instead of people: whoever is qualified may decide (a colleague, a
    reviewer of the team). Membership is what the last sign-ins said, so an
    empty group means "nobody of it has signed in yet".
    """
    groups = _group_labels(ctx)
    problems: dict[tuple[str, str], Problem] = {}
    found: set[str] = set()
    anyone = False
    people = await _people(
        session, tenant, (str(a["id"]) for a in alternatives if a["kind"] == "person")
    )
    for alternative in alternatives:
        kind, ident = str(alternative["kind"]), str(alternative["id"])
        subs: set[str] = set()
        if kind == "person":
            if ident in people:
                subs = {ident}
            else:
                erased = ident.startswith(ERASED_PREFIX)
                problems[kind, ident] = "person_erased" if erased else "person_inactive"
        elif kind == "group":
            if ident not in groups:
                problems[kind, ident] = "group_missing"
                continue
            subs = await members(ctx, session, tenant, ident)
            if not subs:
                problems[kind, ident] = "group_empty"
        elif ident in _OPEN_ROLES:
            anyone = True
        else:
            holders = await session.execute(
                select(PrincipalRecord.sub)
                .where(
                    PrincipalRecord.tenant_id == tenant,
                    PrincipalRecord.active.is_(True),
                    PrincipalRecord.roles.contains([ident]),
                )
                .limit(_MEMBER_LIMIT)
            )
            subs = set(holders.scalars())
            if not subs:
                problems[kind, ident] = "role_empty"
        found |= subs
    return (None if anyone else found), problems


async def reachable(
    ctx: AppContext,
    session: AsyncSession,
    tenant: str,
    alternatives: Sequence[Mapping[str, Any]],
    *,
    without: Collection[str] = (),
) -> bool:
    """Whether anybody but ``without`` can decide an entry (the author while four eyes are on)."""
    found, _ = await deciders(ctx, session, tenant, alternatives)
    return found is None or bool(found - set(without))


async def dead_entries(
    ctx: AppContext, session: AsyncSession, tenant: str, spec: ApprovalRules
) -> bool:
    """Whether an entry of the rules has no alternative left that anybody meets."""
    entries = [e for row in spec.tiers.values() for e in row.entries]
    entries.extend(r.entry for r in spec.additional)
    for entry in entries:
        if not await reachable(ctx, session, tenant, [a.model_dump() for a in entry.alternatives]):
            return True
    return False


async def named_somewhere(session: AsyncSession, actor: Actor) -> bool:
    """Whether the rules in force name the caller or one of the caller's groups."""
    rules = await load(session, actor.tenant)
    return rules.spec is not None and any(
        (a.kind == "person" and a.id == actor.sub)
        or (a.kind == "group" and a.id in actor.principal.groups)
        for a in rules.spec.approvers()
    )


async def named_with(ctx: AppContext, session: AsyncSession, actor: Actor) -> set[str]:
    """Others who may decide an entry of the rules that the caller may decide, by name or group."""
    rules = await load(session, actor.tenant)
    if rules.spec is None:
        return set()
    entries = [e for row in rules.spec.tiers.values() for e in row.entries]
    entries.extend(r.entry for r in rules.spec.additional)
    found: set[str] = set()
    for entry in entries:
        people = {a.id for a in entry.alternatives if a.kind == "person"}
        groups = {a.id for a in entry.alternatives if a.kind == "group"}
        if actor.sub not in people and groups.isdisjoint(actor.principal.groups):
            continue
        found |= people
        for group in groups:
            found |= await members(ctx, session, actor.tenant, group)
    return found - {actor.sub}


# -- live versions below the rule in force ----------------------------------------------


@dataclass(frozen=True, slots=True)
class LiveBelow:
    """A running version the rules of today would not let run like this."""

    app: App
    release: Release
    mode: ApprovalMode


async def live_below(
    ctx: AppContext, session: AsyncSession, tenant: str, preset: Preset, *, limit: int = 200
) -> list[LiveBelow]:
    """Shared live versions that lack an approval today's rules ask for (nothing is stopped)."""
    rules = await load(session, tenant)
    if rules.spec is None or not (rules.spec.tiers or rules.spec.additional):
        return []
    rows = await session.execute(
        select(App, Release)
        .join(Release, Release.id == App.current_release_id)
        .where(
            App.tenant_id == tenant,
            App.state.in_(("released", "in_review", "frozen")),
            or_(Release.tier != RiskTier.G.value, App.tier != RiskTier.G.value),
        )
        .order_by(func.lower(App.name))
    )
    found: list[LiveBelow] = []
    for app, release in rows.all():
        manifest = manifest_from_mapping(release.manifest)
        today = effective_requirement(
            stored_assessment(release, preset),
            preset,
            rules.spec,
            await facts_of(session, tenant, manifest),
        )
        if today.mode is ApprovalMode.NONE:
            continue
        frozen = stored_requirement(release)
        had = (
            frozen["entries"]
            if frozen is not None
            else entries_from_roles((release.risk or {}).get("required_approver_roles") or [])
        )
        given = approvals_of(had) if release.reviewed else Counter()
        wanted = approvals_of(e.to_dict() for e in today.entries)
        if not wanted <= given:
            found.append(LiveBelow(app, release, today.mode))
            if len(found) >= limit:
                break
    return found


def _identity(alternatives: Iterable[Mapping[str, Any]]) -> tuple[tuple[str, str], ...]:
    return tuple(sorted((str(a["kind"]), str(a["id"])) for a in alternatives))
