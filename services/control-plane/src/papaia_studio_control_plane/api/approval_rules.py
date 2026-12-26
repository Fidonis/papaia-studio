"""``GET /api/v1/approval-rules``: what the settings page for approvals shows (ADR-0109).

One read answers the whole page: the document in force, who approves which tier
under it, what is wrong with it and which running versions are below it.
``/options`` lists what the page offers. Rules are written like every other
configuration document: ``PUT /api/v1/config/approval-rules/default``
(``?dry_run=true`` for the diff), approved under ``/config-changes`` while four
eyes are on.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter
from sqlalchemy import select

from papaia_studio_control_plane.api.schemas import ApprovalBecauseOut, NameOut, Output
from papaia_studio_control_plane.api.schemas_admin import ConfigChangeOut
from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.models import (
    App,
    ConfigChange,
    Connector,
    DataSource,
    PrincipalRecord,
    Team,
)
from papaia_studio_control_plane.roles import COMPLIANCE_READERS, Role
from papaia_studio_control_plane.services import approval_rules, configdocs, four_eyes
from papaia_studio_control_plane.services.policies import active_preset
from papaia_studio_core.approvals import (
    CONFIGURABLE_ROLES,
    ApprovalEntry,
    ApprovalMode,
    ApprovalRequirement,
    ApprovalRules,
    alternatives_of,
    tier_requirement,
)
from papaia_studio_core.risk import RiskTier

router = APIRouter(prefix="/approval-rules", tags=["config"])

Tier = Literal["G", "T", "H", "K"]
Mode = Literal["none", "live_first", "before_use"]

#: What an administrator may choose per tier; one choice means the tier is fixed.
CHOICES: dict[RiskTier, tuple[Mode, ...]] = {
    RiskTier.G: ("none",),
    RiskTier.T: ("none", "live_first", "before_use"),
    RiskTier.H: ("live_first", "before_use"),
    RiskTier.K: ("before_use",),
}


class RuleApproverOut(Output):
    """An alternative with its id, for the people who edit the rules."""

    kind: Literal["person", "group", "role"]
    id: str
    label: NameOut | None = None
    #: Why this alternative decides nothing at the moment.
    #: ``group_empty``: nobody of the group has signed in yet.
    problem: (
        Literal["person_inactive", "person_erased", "group_missing", "group_empty", "role_empty"]
        | None
    ) = None


class RuleEntryOut(Output):
    """One entry; ``reachable`` is false when nobody can decide it: such versions wait.

    ``only_one``: a single person can decide it. While four eyes are on, that
    person's own versions wait, and everybody's while the person is away.
    """

    key: str
    origin: Literal["preset", "rule", "additional", "egress", "works_council"]
    because: ApprovalBecauseOut | None = None
    alternatives: list[RuleApproverOut]
    reachable: bool
    only_one: bool


class RuleRowOut(Output):
    """What a version of one tier needs under the rules and the active preset."""

    tier: Tier
    choices: list[Mode]
    #: The document has a row for this tier; else the preset answers.
    configured: bool
    mode: Mode
    #: Working days to check a version that went live first.
    days: int | None
    on_overdue: Literal["notify", "revert_private"] | None
    entries: list[RuleEntryOut]


class AdditionalRuleOut(Output):
    """One additional rule with its entry."""

    when: ApprovalBecauseOut
    #: The connection, data source, target or team exists.
    known: bool
    entry: RuleEntryOut


class LiveBelowOut(Output):
    """A running version the rules of today would not let run without an approval."""

    app_id: uuid.UUID
    app_name: str
    app_slug: str
    release_number: int
    tier: Tier
    needs: Mode


class ApprovalRulesOut(Output):
    """The rules, their effect and what needs attention."""

    #: 0: no document, the preset decides everything.
    version: int
    updated_at: datetime | None
    updated_by_name: str | None
    #: The document as ``PUT /config/approval-rules/default`` takes it; ``None`` without one.
    document: dict[str, Any] | None
    #: The platform's four eyes: a change waits for a second administrator, the
    #: author decides nothing, and two entries need two people.
    four_eyes: Literal["on", "off"]
    preset_name: str
    rows: list[RuleRowOut]
    #: What the organisation profile alone says for T and H: a row the document
    #: leaves out follows it.
    profile_rows: list[RuleRowOut]
    additional: list[AdditionalRuleOut]
    pending_change: ConfigChangeOut | None
    #: The document the waiting change would put in force.
    pending_document: dict[str, Any] | None
    live_below: list[LiveBelowOut]


class RuleOptionOut(Output):
    """Something a rule can name: ``id`` goes into the document."""

    id: str
    label: NameOut


class ApprovalRuleOptionsOut(Output):
    """What the editor offers. People are searched with ``GET /admin/users?active=true&q=``."""

    roles: list[str]
    #: ``absent``: the platform names no groups, so only people and roles can be chosen.
    directory: Literal["ok", "absent", "invalid"]
    groups: list[RuleOptionOut]
    connections: list[RuleOptionOut]
    data_sources: list[RuleOptionOut]
    targets: list[RuleOptionOut]
    teams: list[RuleOptionOut]


async def _entry(
    ctx: ContextDep, session: SessionDep, tenant: str, entry: ApprovalEntry
) -> RuleEntryOut:
    frozen = entry.to_dict()
    found, problems = await approval_rules.deciders(ctx, session, tenant, alternatives_of(frozen))
    return RuleEntryOut(
        key=entry.key,
        origin=entry.origin,
        because=None
        if entry.because is None
        else ApprovalBecauseOut.model_validate(entry.because.model_dump()),
        alternatives=[
            RuleApproverOut(
                kind=a.kind,
                id=a.id,
                label=None if a.label is None else NameOut(de=a.label.de, en=a.label.en),
                problem=problems.get((a.kind, a.id)),
            )
            for a in entry.alternatives
        ],
        reachable=found is None or bool(found),
        only_one=found is not None and len(found) == 1,
    )


async def _names(session: SessionDep, tenant: str) -> dict[str, dict[str, str]]:
    """What exists today, by kind of condition: id and display name."""
    connections = await session.execute(
        select(Connector.name).where(Connector.tenant_id == tenant, Connector.state == "active")
    )
    sources = await session.execute(
        select(DataSource.name).where(DataSource.tenant_id == tenant, DataSource.state == "active")
    )
    teams = await session.execute(
        select(Team.name, Team.display_name).where(Team.tenant_id == tenant)
    )
    app_teams = await session.execute(
        select(App.team).where(App.tenant_id == tenant, App.team != "").distinct()
    )
    targets = {
        f"{d.spec.get('channel')}/{d.spec.get('target')}": f"{d.spec.get('target')}"
        for d in await configdocs.list_documents(session, tenant, "egress-targets")
    }
    return {
        "connection": {n: n for n in connections.scalars()},
        "data_source": {n: n for n in sources.scalars()},
        "target": targets,
        "team": {n: n for n in app_teams.scalars()}
        | {name: shown or name for name, shown in teams.all()},
    }


@router.get("", response_model=ApprovalRulesOut)
async def read_rules(ctx: ContextDep, session: SessionDep, actor: ActorDep) -> ApprovalRulesOut:
    """The approval rules with their effect (administrators and compliance readers)."""
    actor.require_role(Role.PLATFORM_ADMIN, *COMPLIANCE_READERS)
    tenant = actor.tenant
    rules = await approval_rules.load(session, tenant)
    preset = await active_preset(ctx, session, tenant)

    async def named(requirement: ApprovalRequirement) -> list[RuleEntryOut]:
        shown = await approval_rules.with_labels(ctx, session, tenant, requirement)
        return [await _entry(ctx, session, tenant, e) for e in shown.entries]

    async def row(tier: RiskTier, spec: ApprovalRules | None) -> RuleRowOut:
        needed = tier_requirement(tier, preset, spec)
        live_first = needed.mode is ApprovalMode.LIVE_FIRST
        return RuleRowOut(
            tier=tier.value,
            choices=list(CHOICES[tier]),
            configured=spec is not None and spec.row(tier) is not None,
            mode=needed.mode.value,
            days=needed.days if live_first else None,
            on_overdue=(needed.on_overdue or preset.post_review.on_overdue) if live_first else None,
            entries=await named(needed),
        )

    exists = await _names(session, tenant)
    additional = []
    for rule in rules.spec.additional if rules.spec is not None else ():
        [entry] = await named(ApprovalRequirement(ApprovalMode.BEFORE_USE, (rule.as_entry(),)))
        additional.append(
            AdditionalRuleOut(
                when=ApprovalBecauseOut.model_validate(rule.when.model_dump()),
                known=rule.when.id in exists[rule.when.kind],
                entry=entry,
            )
        )
    pending = (
        await session.execute(
            select(ConfigChange).where(
                ConfigChange.tenant_id == tenant,
                ConfigChange.collection == approval_rules.COLLECTION,
                ConfigChange.status == "pending",
            )
        )
    ).scalar_one_or_none()
    updated_by = None
    if rules.updated_by is not None:
        updated_by = await session.scalar(
            select(PrincipalRecord.display_name).where(
                PrincipalRecord.tenant_id == tenant, PrincipalRecord.sub == rules.updated_by
            )
        )
    return ApprovalRulesOut(
        version=rules.version,
        updated_at=rules.updated_at,
        updated_by_name=updated_by,
        document=None
        if rules.spec is None
        else rules.spec.model_dump(mode="json", exclude_none=True),
        four_eyes=four_eyes.current(ctx.settings).value,
        preset_name=preset.name,
        rows=[await row(tier, rules.spec) for tier in RiskTier],
        profile_rows=[await row(tier, None) for tier in (RiskTier.T, RiskTier.H)],
        additional=additional,
        pending_change=None
        if pending is None
        else ConfigChangeOut(
            id=pending.id,
            collection=pending.collection,
            name=pending.name,
            diff=pending.diff,
            status=pending.status,
            proposed_at=pending.created_at,
            decided_at=None,
            is_own=pending.proposed_by == actor.sub,
        ),
        pending_document=None if pending is None else dict(pending.spec),
        live_below=[
            LiveBelowOut(
                app_id=item.app.id,
                app_name=item.app.name,
                app_slug=item.app.slug,
                release_number=item.release.number,
                tier=RiskTier(item.release.tier).value,
                needs=item.mode.value,
            )
            for item in await approval_rules.live_below(ctx, session, tenant, preset)
        ],
    )


def _options(names: dict[str, str]) -> list[RuleOptionOut]:
    return [
        RuleOptionOut(id=ident, label=NameOut(de=name, en=name))
        for ident, name in sorted(names.items(), key=lambda n: (n[1].casefold(), n[0]))
    ]


@router.get("/options", response_model=ApprovalRuleOptionsOut)
async def rule_options(
    ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> ApprovalRuleOptionsOut:
    """Roles, groups, connections, data sources, targets and teams a rule can name."""
    actor.require_role(Role.PLATFORM_ADMIN)
    directory = ctx.groups.current()
    names = await _names(session, actor.tenant)
    return ApprovalRuleOptionsOut(
        roles=sorted(r.value for r in CONFIGURABLE_ROLES),
        directory=ctx.groups.state,
        groups=[
            RuleOptionOut(id=g.id, label=NameOut(de=g.display_name["de"], en=g.display_name["en"]))
            for g in sorted(
                directory.offerable() if directory else (),
                key=lambda g: (g.display_name["de"].casefold(), g.id),
            )
        ],
        connections=_options(names["connection"]),
        data_sources=_options(names["data_source"]),
        targets=_options(names["target"]),
        teams=_options(names["team"]),
    )
