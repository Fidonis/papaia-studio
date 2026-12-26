"""When a waiting share takes effect, also without a review nobody has to give (ADR-0109).

A share waits for the next review of its app. Where the approval rules say "no
approval" for a version of this kind, no review would ever come, so the share
takes effect at once: under the same rule, with the wider audience counted in.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import App, AppShare, Release, Review
from papaia_studio_control_plane.services import (
    approval_debt,
    approval_rules,
    shares,
    studio_notices,
)
from papaia_studio_control_plane.services.common import get_app
from papaia_studio_control_plane.services.policies import active_preset
from papaia_studio_core.approvals import ApprovalMode
from papaia_studio_core.classes import parse_data_class
from papaia_studio_core.manifest import Reach
from papaia_studio_core.qualification import (
    AuthorAction,
    AuthorActionKind,
    authorize_author_action,
)

__all__ = ["activate", "put_in_force"]


async def put_in_force(  # noqa: PLR0913 - the facts of one activation
    ctx: AppContext,
    session: AsyncSession,
    app: App,
    release: Release,
    review: Review | None,
    actor_sub: str | None,
    now: datetime,
) -> list[AppShare]:
    """The one way a waiting share takes effect; returns the shares that did.

    What counts is who has to approve the wider audience
    (:func:`~papaia_studio_control_plane.services.approval_rules.share_requirement`),
    never what the version alone needs: nobody, or everybody who approved
    ``review``. ``release`` must be the running version, because that is what the
    share opens. Otherwise the shares go on waiting for the next review.
    """
    if app.current_release_id != release.id or not await shares.has_waiting(session, app):
        return []
    preset = await active_preset(ctx, session, app.tenant_id)
    needed = await approval_rules.share_requirement(ctx, session, app, release, preset)
    if review is not None:
        if review.status != "approved" or not approval_rules.covers(review, needed):
            return []
    elif needed.mode is not ApprovalMode.NONE or not await approval_debt.met_requirement(
        session, release
    ):
        return []
    return await shares.activate_pending(ctx, session, app, release, actor_sub, now)


async def activate(ctx: AppContext, session: AsyncSession, actor: Actor, app_id: uuid.UUID) -> bool:
    """Put the waiting shares of a live app in force if nobody has to approve them.

    Needs a live version that owes no review, and a person who may share with a
    team: without a reviewer, nobody else would notice a missing qualification.
    """
    app = await get_app(session, actor.tenant, app_id, for_update=True)
    if app.current_release_id is None or app.state not in {"released", "in_review"}:
        return False
    release = await session.get(Release, app.current_release_id)
    if release is None or not await approval_debt.met_requirement(session, release):
        return False
    preset = await active_preset(ctx, session, actor.tenant)
    now = ctx.clock()
    allowed = authorize_author_action(
        actor.principal,
        AuthorAction(
            AuthorActionKind.SHARE,
            data_class=parse_data_class(release.data_class),
            reach=Reach.TEAM,
        ),
        preset.author_context(now),
    ).allow
    if not allowed or not actor.principal.is_personal_account:
        return False
    activated = await put_in_force(ctx, session, app, release, None, actor.sub, now)
    await studio_notices.queue_app_shared(session, app, release, actor.sub, activated)
    return bool(activated)
