"""Revocation feed for the gateway (M6, SR-10, ADR-0036).

Release 0.1 let CLI and builder grants outlive an IdP deactivation by up to
twelve hours, and browser sessions until they expired. The control plane now
writes one row per event that must end access (deactivation, deletion,
logout, group change, kiosk device revocation) and the gateway polls the
feed with the kill-switch version it already reads every second.

Ordering matters: the gateway reads ``after_seq`` and would silently skip a
row whose sequence number was drawn earlier but committed later. Writers
therefore take one global transaction-scoped advisory lock before drawing the
number, so commit order equals sequence order. Revocations are rare (people
leaving, group changes), so the serialisation costs nothing measurable.
"""

from __future__ import annotations

import uuid
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane import governance_trail
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.db import advisory_xact_lock
from papaia_studio_control_plane.models import SubjectRevocation
from papaia_studio_control_plane.services import killswitches

__all__ = ["RevocationKind", "last_seq", "record", "record_many"]

RevocationKind = Literal[
    "deactivated",
    "deleted",
    "logout_all",
    "logout_session",
    "groups_changed",
    "kiosk_device_revoked",
]
_LOCK = ("papaia-studio", "revocations")


async def record_many(  # noqa: PLR0913 - one revocation's facts
    ctx: AppContext,
    session: AsyncSession,
    tenant: str,
    subs: list[str],
    kind: RevocationKind,
    *,
    reason: str,
    created_by: str,
    sid: str | None = None,
    device_id: uuid.UUID | None = None,
) -> int:
    """Append one row per subject and bump the tenant's kill version; returns the last seq.

    Returns the current last sequence number when ``subs`` is empty.

    Lock order: the tenant's trail lock first, then the global revocation
    lock (RT-07, third review round). SCIM leavers append to the trail before
    they record; an administrator's revocation recorded first and appended
    after. The two orders deadlocked, and PostgreSQL aborted one of them with a
    500, so a deprovisioning depended on the IdP retrying. Advisory
    transaction locks are re-entrant, so the later trail append and the
    counter bump take the trail lock again without waiting.
    """
    await governance_trail.lock_tenant_state(session, tenant)
    await advisory_xact_lock(session, *_LOCK)
    rows = [
        SubjectRevocation(
            tenant_id=tenant,
            sub=sub,
            kind=kind,
            sid=sid,
            device_id=device_id,
            reason=reason[:32],
            created_by=created_by[:64],
            created_at=ctx.clock(),
        )
        for sub in dict.fromkeys(subs)
    ]
    if not rows:
        return await last_seq(session)
    session.add_all(rows)
    await session.flush()
    await killswitches.bump_version(session, tenant)
    # Under the lock the highest number is ours (no lazy attribute refresh needed).
    return await last_seq(session)


async def record(  # noqa: PLR0913 - one revocation's facts
    ctx: AppContext,
    session: AsyncSession,
    tenant: str,
    sub: str,
    kind: RevocationKind,
    *,
    reason: str,
    created_by: str,
    sid: str | None = None,
    device_id: uuid.UUID | None = None,
) -> int:
    """Append one revocation; returns its sequence number."""
    return await record_many(
        ctx,
        session,
        tenant,
        [sub],
        kind,
        reason=reason,
        created_by=created_by,
        sid=sid,
        device_id=device_id,
    )


async def last_seq(session: AsyncSession) -> int:
    """Highest sequence number written so far (0 when the feed is empty)."""
    value = (await session.execute(select(func.max(SubjectRevocation.seq)))).scalar_one()
    return int(value or 0)
