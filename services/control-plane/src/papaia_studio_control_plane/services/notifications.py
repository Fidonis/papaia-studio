"""In-platform notifications.

Notifications are app-related and never state personal reasons (works-council
requirement, docs/governance/lifecycle.md): "App X needs a new owner", never
"because Y left". ``data`` therefore only carries identifiers and dates.
Delivery channels (mail, chat) are out of scope for the control plane; the
console reads ``/api/v1/notifications`` and operators may forward them.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.models import Notification
from papaia_studio_control_plane.roles import Role, review_recipients
from papaia_studio_core.approvals import alternatives_of

__all__ = ["notify", "notify_approvers", "notify_role"]


async def notify(
    session: AsyncSession,
    tenant: str,
    recipient_sub: str,
    kind: str,
    *,
    app_id: uuid.UUID | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    """Queue a notification for one person."""
    session.add(
        Notification(
            tenant_id=tenant,
            recipient_sub=recipient_sub,
            kind=kind,
            app_id=app_id,
            data=data or {},
        )
    )


async def notify_role(
    session: AsyncSession,
    tenant: str,
    role: Role,
    kind: str,
    *,
    app_id: uuid.UUID | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    """Queue a notification for every holder of ``role`` (resolved when read)."""
    session.add(
        Notification(
            tenant_id=tenant,
            recipient_role=role.value,
            kind=kind,
            app_id=app_id,
            data=data or {},
        )
    )


async def notify_approvers(  # noqa: PLR0913 - the facts of one notice
    session: AsyncSession,
    tenant: str,
    entries: Iterable[Mapping[str, Any]],
    fallback_roles: Iterable[str],
    kind: str,
    *,
    app_id: uuid.UUID | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    """Tell everybody who may decide one of ``entries``, each once.

    Groups are resolved when the notice is read, so it reaches who is a member
    then. ``fallback_roles`` stand for peers, who hold no role.
    """
    fallback = list(fallback_roles)
    found = [(str(a["kind"]), str(a["id"])) for e in entries for a in alternatives_of(e)]
    roles = {
        r: None for kind_, i in found if kind_ == "role" for r in review_recipients(i, fallback)
    }
    for role in roles:
        await notify_role(session, tenant, role, kind, app_id=app_id, data=data)
    for who, ident in dict.fromkeys(f for f in found if f[0] != "role"):
        target = {"recipient_sub": ident} if who == "person" else {"recipient_group": ident}
        session.add(
            Notification(
                tenant_id=tenant, kind=kind, app_id=app_id, data=dict(data or {}), **target
            )
        )
