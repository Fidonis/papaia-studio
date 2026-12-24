"""Principals known from the cache (for checks on people other than the caller).

Owner qualification, deputy checks and separation of duties need facts about
people who are not making the current request. They come from the principal
cache (groups, roles and person id as last asserted by the gateway or SCIM)
plus the signed qualification evidence. Unknown or deactivated subjects
yield ``None`` so that callers fail closed.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.crypto import AttributeSigner
from papaia_studio_control_plane.models import PrincipalRecord, Team, TeamMember
from papaia_studio_control_plane.services.qualifications import load_valid_evidence
from papaia_studio_core.manifest import Reach, Visibility
from papaia_studio_core.principal import AccountType, Principal

__all__ = ["audience_size", "identity_links", "is_team_member", "principal_from_cache", "teams_of"]


async def principal_from_cache(
    session: AsyncSession, signer: AttributeSigner, tenant: str, sub: str
) -> Principal | None:
    """Principal of an active cached subject, or ``None``."""
    record = (
        await session.execute(
            select(PrincipalRecord).where(
                PrincipalRecord.tenant_id == tenant, PrincipalRecord.sub == sub
            )
        )
    ).scalar_one_or_none()
    if record is None or not record.active:
        return None
    evidence = await load_valid_evidence(session, signer, tenant, sub)
    try:
        account_type = AccountType(record.account_type)
    except ValueError:
        account_type = AccountType.SHARED
    return Principal(
        sub=sub,
        tenant=tenant,
        groups=frozenset(str(g) for g in record.groups),
        roles=frozenset(str(r) for r in record.roles),
        qualifications=evidence,
        person_id=record.person_id,
        account_type=account_type,
    )


async def identity_links(session: AsyncSession, tenant: str, subs: Iterable[str]) -> dict[str, str]:
    """``{sub: person_id}`` for subjects with a known person id."""
    wanted = sorted(set(subs))
    if not wanted:
        return {}
    rows = await session.execute(
        select(PrincipalRecord.sub, PrincipalRecord.person_id).where(
            PrincipalRecord.tenant_id == tenant,
            PrincipalRecord.sub.in_(wanted),
            PrincipalRecord.person_id.is_not(None),
        )
    )
    return {sub: person for sub, person in rows.all() if person}


async def teams_of(session: AsyncSession, tenant: str, sub: str) -> frozenset[str]:
    """Names of the teams a person belongs to by SCIM membership."""
    rows = await session.execute(
        select(Team.name)
        .join(TeamMember, Team.id == TeamMember.team_id)
        .where(TeamMember.tenant_id == tenant, TeamMember.sub == sub)
    )
    return frozenset(rows.scalars())


async def is_team_member(
    session: AsyncSession, tenant: str, team: str, principal: Principal
) -> bool:
    """Membership by IdP group of the same name or by SCIM team membership."""
    if team in principal.groups:
        return True
    row = (
        await session.execute(
            select(TeamMember.id)
            .join(Team, Team.id == TeamMember.team_id)
            .where(
                TeamMember.tenant_id == tenant,
                Team.name == team,
                TeamMember.sub == principal.sub,
            )
            .limit(1)
        )
    ).first()
    return row is not None


async def audience_size(
    session: AsyncSession, tenant: str, team: str, visibility: Visibility
) -> int:
    """Number of active principals the visibility resolves to (known to the cache)."""
    if visibility.reach is Reach.PRIVATE:
        return 1
    if visibility.reach is Reach.TESTGROUP:
        return max(1, len(visibility.users))
    active = (PrincipalRecord.tenant_id == tenant, PrincipalRecord.active.is_(True))
    if visibility.reach is Reach.ORG:
        total = await session.execute(
            select(func.count()).select_from(PrincipalRecord).where(*active)
        )
        return int(total.scalar_one())
    groups = sorted({team, *visibility.groups})
    group_match = or_(*(PrincipalRecord.groups.contains([g]) for g in groups))
    members = (
        select(TeamMember.sub)
        .join(Team, Team.id == TeamMember.team_id)
        .where(TeamMember.tenant_id == tenant, Team.name == team)
    )
    count = await session.execute(
        select(func.count())
        .select_from(PrincipalRecord)
        .where(*active, or_(group_match, PrincipalRecord.sub.in_(members)))
    )
    return int(count.scalar_one())
