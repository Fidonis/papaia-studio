"""In-platform notifications.

Notifications are app-related and never state personal reasons (works-council
requirement, docs/governance/lifecycle.md): "App X needs a new owner", never
"because Y left". ``data`` therefore only carries identifiers and dates.
Delivery channels (mail, chat) are out of scope for the control plane; the
console reads ``/api/v1/notifications`` and operators may forward them.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.models import Notification
from papaia_studio_control_plane.roles import Role

__all__ = ["notify", "notify_role"]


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
