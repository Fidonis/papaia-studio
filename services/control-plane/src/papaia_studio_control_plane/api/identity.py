"""Deprovisioning and the revocation feed (M6, SR-10, ADR-0036).

Routes:

* ``POST /api/v1/admin/users/{sub}:revoke-access`` - a platform administrator
  ends every session and sign-in of a person at once (step-up, reason);
* ``GET /internal/v1/revocations`` - the gateway's feed, read when
  ``revocation_seq`` in the kill-switch version grows;
* ``POST /internal/v1/tenants/{tenant}/revocations`` - the gateway reports an
  IdP back-channel logout so every gateway replica applies it;
* ``GET /internal/v1/tenants/{tenant}/principals/{sub}`` - current status,
  groups and roles for the gateway's grant snapshot refresh.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from papaia_studio_control_plane.auth import TENANT_PATTERN
from papaia_studio_control_plane.context import (
    ActorDep,
    ContextDep,
    SessionDep,
    internal_caller,
)
from papaia_studio_control_plane.errors import not_found
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import PrincipalRecord, SubjectRevocation
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import revocations

__all__ = ["admin_router", "internal_router"]

admin_router = APIRouter(prefix="/admin", tags=["admin"])
internal_router = APIRouter(
    prefix="/internal/v1", tags=["internal"], dependencies=[Depends(internal_caller)]
)
SubPath = Annotated[str, Path(min_length=1, max_length=255)]
TenantPath = Annotated[str, Path(pattern=TENANT_PATTERN)]


class RevokeAccessIn(BaseModel):
    """Why access ends (kept in the governance trail)."""

    model_config = ConfigDict(extra="forbid")

    reason: Annotated[str, Field(min_length=10, max_length=500)]


class RevokeAccessOut(BaseModel):
    """Sequence number of the feed entry; the gateway applies it within one poll."""

    revocation_seq: int


@admin_router.post(
    "/users/{sub}:revoke-access",
    response_model=RevokeAccessOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def revoke_access(
    sub: SubPath, body: RevokeAccessIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> RevokeAccessOut:
    """End all sessions, CLI and builder grants of a person (platform administrators)."""
    actor.require_role(Role.PLATFORM_ADMIN)
    known = (
        await session.execute(
            select(PrincipalRecord.id).where(
                PrincipalRecord.tenant_id == actor.tenant, PrincipalRecord.sub == sub
            )
        )
    ).first()
    if known is None:
        raise not_found("user")
    seq = await revocations.record(
        ctx, session, actor.tenant, sub, "logout_all", reason="admin", created_by=actor.sub
    )
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.PRINCIPAL_ACCESS_REVOKED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject={"sub": sub},
        data={"reason": body.reason, "revocation_seq": seq},
    )
    return RevokeAccessOut(revocation_seq=seq)


class RevocationItem(BaseModel):
    """One feed entry."""

    seq: int
    tenant: str
    sub: str
    kind: str
    sid: str | None
    device_id: str | None
    at: datetime


class RevocationFeed(BaseModel):
    """Entries after ``after_seq`` in order; ``last_seq`` is the highest returned (or given)."""

    items: list[RevocationItem]
    last_seq: int


@internal_router.get("/revocations", response_model=RevocationFeed)
async def revocation_feed(
    session: SessionDep,
    after_seq: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 500,
) -> RevocationFeed:
    """Revocations of all tenants after ``after_seq`` (the gateway serves every tenant)."""
    rows = (
        (
            await session.execute(
                select(SubjectRevocation)
                .where(SubjectRevocation.seq > after_seq)
                .order_by(SubjectRevocation.seq)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    items = [
        RevocationItem(
            seq=int(r.seq),
            tenant=r.tenant_id,
            sub=r.sub,
            kind=r.kind,
            sid=r.sid,
            device_id=str(r.device_id) if r.device_id else None,
            at=r.created_at,
        )
        for r in rows
    ]
    return RevocationFeed(items=items, last_seq=items[-1].seq if items else after_seq)


class LogoutReport(BaseModel):
    """A back-channel logout the gateway received from the IdP."""

    model_config = ConfigDict(extra="forbid")

    sub: Annotated[str, Field(min_length=1, max_length=255)]
    kind: Literal["logout_all", "logout_session"]
    sid: Annotated[str, Field(min_length=1, max_length=255)] | None = None


@internal_router.post(
    "/tenants/{tenant}/revocations",
    status_code=status.HTTP_202_ACCEPTED,
    response_class=Response,
)
async def report_logout(
    tenant: TenantPath, body: LogoutReport, ctx: ContextDep, session: SessionDep
) -> Response:
    """Record a logout so every gateway replica applies it."""
    await revocations.record(
        ctx,
        session,
        tenant,
        body.sub,
        body.kind,
        reason="backchannel",
        created_by="gateway",
        sid=body.sid if body.kind == "logout_session" else None,
    )
    return Response(status_code=status.HTTP_202_ACCEPTED)


class PrincipalStatus(BaseModel):
    """What the gateway needs to refresh a grant's identity snapshot."""

    active: bool
    groups: list[str]
    roles: list[str]
    department: str | None
    updated_at: datetime


@internal_router.get("/tenants/{tenant}/principals/{sub}", response_model=PrincipalStatus)
async def principal_status(
    tenant: TenantPath, sub: SubPath, session: SessionDep
) -> PrincipalStatus:
    """Current status; an unknown subject answers 404, which the gateway treats as inactive."""
    row = (
        await session.execute(
            select(PrincipalRecord).where(
                PrincipalRecord.tenant_id == tenant, PrincipalRecord.sub == sub
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("principal")
    updated = max(
        t for t in (row.created_at, row.last_seen_at, row.deactivated_at) if t is not None
    )
    return PrincipalStatus(
        active=row.active,
        groups=sorted(str(g) for g in row.groups or []),
        roles=sorted(str(r) for r in row.roles or []),
        department=row.department,
        updated_at=updated,
    )
