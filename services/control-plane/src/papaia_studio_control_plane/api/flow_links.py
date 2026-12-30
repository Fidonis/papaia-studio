"""Links between apps and papaia Flow ("Prozesse").

``GET /api/v1/apps/{app_id}/flow-links``  the links of one app: the release in force, or
                                          ``release_id`` (the release under review)
``GET /api/v1/flow-links``                which apps use which workflows (overview)

Both answers are derived from the releases and the flow egress targets in
force; nothing is kept and no run or person appears.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel

from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.services import flow_links
from papaia_studio_core.flow_links import FlowLink

__all__ = ["app_router", "router"]

router = APIRouter(prefix="/flow-links", tags=["flow-links"])
app_router = APIRouter(prefix="/apps", tags=["flow-links"])


class FlowLinkFieldOut(BaseModel):
    """One value that crosses."""

    name: str
    source: Literal["column", "typed", "link", "person"]
    column: str | None
    label: str | None


class FlowLinkOut(BaseModel):
    """One link between an app and Flow."""

    kind: Literal["start", "handover", "step_handover", "runs", "assign", "task"]
    direction: Literal["app_starts", "flow_uses"]
    target: str | None
    #: Workflow of the target in force; ``None`` while the target is not in force or Flow decides.
    workflow: str | None
    #: The start target is in force (approved by administrators).
    enabled: bool
    mode: str | None
    runs_as: Literal["person", "run_person", "assignee"]
    table: str | None
    step: str | None
    #: Class of the table the values come from.
    table_class: str | None
    #: Highest class the target takes.
    max_class: str | None
    reads_runs: bool
    fields: list[FlowLinkFieldOut]


class AppFlowLinksOut(BaseModel):
    """The links of one release of one app."""

    app_id: uuid.UUID
    slug: str
    name: str
    release_id: uuid.UUID | None
    release_number: int | None
    #: The files of the release were not available; fields of blocks are missing.
    manifest_only: bool
    links: list[FlowLinkOut]


def _link(link: FlowLink, targets: dict[str, flow_links.TargetInfo]) -> FlowLinkOut:
    info = targets.get(link.target or "")
    return FlowLinkOut(
        kind=link.kind,
        direction=link.direction,
        target=link.target,
        workflow=None if info is None else info.workflow,
        enabled=info is not None,
        mode=None if info is None else info.mode,
        runs_as=link.runs_as,
        table=link.table,
        step=link.step,
        table_class=link.table_class,
        max_class=None if info is None else info.max_class,
        reads_runs=link.reads_runs,
        fields=[
            FlowLinkFieldOut(name=f.name, source=f.source, column=f.column, label=f.label)
            for f in link.fields
        ],
    )


def _out(item: flow_links.AppLinks, targets: dict[str, flow_links.TargetInfo]) -> AppFlowLinksOut:
    return AppFlowLinksOut(
        app_id=item.app.id,
        slug=item.app.slug,
        name=item.app.name,
        release_id=None if item.release is None else item.release.id,
        release_number=None if item.release is None else item.release.number,
        manifest_only=item.manifest_only,
        links=[_link(link, targets) for link in item.links],
    )


@app_router.get(
    "/{app_id}/flow-links",
    response_model=AppFlowLinksOut,
    summary="Links of one app with papaia Flow",
)
async def app_flow_links(
    app_id: uuid.UUID,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    release_id: Annotated[
        uuid.UUID | None, Query(description="A release of this app; default: in force")
    ] = None,
) -> AppFlowLinksOut:
    """Owners, administrators, reviewers and compliance readers."""
    item = await flow_links.app_links(ctx, session, actor, app_id, release_id)
    return _out(item, await flow_links.flow_targets(session, actor.tenant))


@router.get("", response_model=list[AppFlowLinksOut], summary="Which apps use which workflows")
async def flow_links_overview(
    ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> list[AppFlowLinksOut]:
    """Every app the caller may see that has a link with Flow, release in force."""
    items = await flow_links.overview(ctx, session, actor)
    targets = await flow_links.flow_targets(session, actor.tenant)
    return [_out(item, targets) for item in items]
