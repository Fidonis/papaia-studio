"""``/api/v1/apps/{app_id}/security-sheet``: what an app does with which data, in words.

The sheet is generated from the manifest of the app's current release and the
platform configuration (model catalogue), never written by hand. It reuses the
review's data sheet (tables, classes, personal columns, rights) and the review's
model rows (location and host of every backend), so a reviewer, a user and an
auditor read the same facts.

Two views, decided on the server:

* ``full`` for the app's owners, compliance readers and the inventory and
  platform administration: every table, every grant, the reasons of "not
  personal" declarations, the named targets of mail and Flow, and who approved
  which version when.
* ``user`` for everyone else who may open the app: only the tables a grant gives
  the person, which entries the person sees there, models and where they run,
  the channels data may leave through without their targets (a mail target can
  be a person's address), and the approvals without names.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import select

from papaia_studio_control_plane.api.reviews import data_sheet_of, release_models
from papaia_studio_control_plane.api.schemas import Output
from papaia_studio_control_plane.api.schemas_console import (
    DataClassName,
    ReviewDataSheetOut,
    ReviewModelOut,
)
from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.errors import not_found
from papaia_studio_control_plane.models import (
    App,
    FileSafetyReport,
    Release,
    Review,
    ReviewDecision,
)
from papaia_studio_control_plane.roles import COMPLIANCE_READERS, Role
from papaia_studio_control_plane.services import apps as app_service
from papaia_studio_control_plane.services.common import get_app, owner_subs
from papaia_studio_control_plane.services.reporting import display_names
from papaia_studio_core.manifest import (
    EgressChannel,
    EgressPermission,
    GrantSubjectKind,
    Manifest,
    MediaCapture,
    MediaPermission,
    manifest_from_mapping,
)
from papaia_studio_core.scopes import ScopeKind, format_scope, scopes_from_manifest

router = APIRouter(prefix="/apps", tags=["apps"])

#: Who reads the full sheet besides the owners (security model, section 7).
_FULL_READERS = (*COMPLIANCE_READERS, Role.INVENTORY_ADMIN, Role.PLATFORM_ADMIN)


class SheetEgressOut(Output):
    """One channel data may leave the app through; targets only in the full view."""

    channel: Literal["workflow", "mail", "web_search", "flow"]
    count: int
    targets: list[str] = Field(default_factory=list)


class SheetApprovalOut(Output):
    """One approval of a version of the app."""

    release_number: int
    role: str
    decided_at: datetime
    #: Display name of the approver; ``None`` in the user view.
    approver: str | None = None
    self_approval: bool = False


class SheetFilesOut(Output):
    """How the app keeps files people pick (ADR-0117); ``None`` on the sheet without files."""

    #: Class every stored file is labelled with (at least; the frame's label joins it).
    data_class: DataClassName
    #: Groups of permitted types as the gateway last reported them; empty when unknown.
    kinds: list[str] = Field(default_factory=list)
    #: Largest file in bytes; ``None`` when the gateway has not reported yet.
    max_bytes: int | None = None
    #: ``on`` (a malware scanner reads every file), ``off`` or ``unknown``.
    scanner: Literal["on", "off", "unknown"] = "unknown"
    #: The security profile takes no file without a scanner.
    scanner_required: bool = False
    #: Files are deleted with the app's entries after this many days; ``None``: no limit.
    retention_days: int | None = None


class SecuritySheetOut(Output):
    """The security and data-protection sheet of an app's current release."""

    view: Literal["user", "full"]
    app_id: uuid.UUID
    app_name: str
    team: str
    release_number: int
    released_at: datetime | None
    purpose: str | None
    data_class: DataClassName
    personal_data: bool
    reach: str
    #: Groups the app is shared with; empty in the user view.
    groups: list[str] = Field(default_factory=list)
    data_sheet: ReviewDataSheetOut
    models: list[ReviewModelOut]
    #: Some model that gets data runs outside the own infrastructure (configured) or has
    #: no known location. Channels to the outside are listed in ``egress``.
    data_leaves_infrastructure: bool
    #: ``<connector>/<tool>`` and views the app reads; empty in the user view.
    connectors: list[str] = Field(default_factory=list)
    connector_count: int
    egress: list[SheetEgressOut]
    exports: list[str]
    #: Tables whose new entries may wait encrypted on the device while offline.
    offline_tables: list[str]
    media: list[str]
    #: Files people pick in the app, with the platform's checks (ADR-0117).
    files: SheetFilesOut | None = None
    approvals: list[SheetApprovalOut]
    generated_at: datetime


async def _is_full_reader(actor: Actor, owners: dict[str, str]) -> bool:
    return actor.sub in owners.values() or actor.has_role(*_FULL_READERS)


async def _release_for(session: SessionDep, actor: Actor, app: App) -> tuple[Release, bool]:
    """The current release and whether the caller reads the full sheet; 404 otherwise."""
    owners = await owner_subs(session, app)
    full = await _is_full_reader(actor, owners)
    if full:
        release = (
            None
            if app.current_release_id is None
            else await session.get(Release, app.current_release_id)
        )
    else:
        release = await app_service.visible_release(session, actor, app)
    if release is None or release.tenant_id != actor.tenant:
        # The same answer for an app the caller cannot see and one without a version.
        raise not_found("app")
    return release, full


def _user_tables(sheet: ReviewDataSheetOut, actor: Actor, is_owner: bool) -> ReviewDataSheetOut:
    """Only the tables a grant gives the caller, and only the grants that reach them."""
    tables = []
    for table in sheet.tables:
        grants = [
            g
            for g in table.grants
            if g.who == GrantSubjectKind.AUDIENCE.value
            or (g.who == GrantSubjectKind.OWNER.value and is_owner)
            or (g.who == GrantSubjectKind.GROUP.value and g.group in actor.principal.groups)
        ]
        if not grants:
            continue
        tables.append(
            table.model_copy(
                update={
                    "grants": [g.model_copy(update={"group": None}) for g in grants],
                    "not_personal": [],
                }
            )
        )
    return ReviewDataSheetOut(retention_days=sheet.retention_days, tables=tables)


async def _approvals(
    session: SessionDep, actor: Actor, app: App, *, named: bool
) -> list[SheetApprovalOut]:
    rows = (
        await session.execute(
            select(ReviewDecision, Release.number)
            .join(Review, Review.id == ReviewDecision.review_id)
            .join(Release, Release.id == Review.release_id)
            .where(
                Review.tenant_id == actor.tenant,
                Review.app_id == app.id,
                ReviewDecision.tenant_id == actor.tenant,
                ReviewDecision.decision == "approve",
            )
            .order_by(ReviewDecision.created_at.desc())
            .limit(50)
        )
    ).all()
    names = (
        await display_names(session, actor.tenant, [d.approver_sub for d, _ in rows])
        if named
        else {}
    )
    return [
        SheetApprovalOut(
            release_number=number,
            role=decision.role,
            decided_at=decision.created_at,
            approver=names.get(decision.approver_sub, decision.approver_sub) if named else None,
            self_approval=decision.self_approval,
        )
        for decision, number in rows
    ]


async def _files(session: SessionDep, tenant: str, manifest: Manifest) -> SheetFilesOut | None:
    classes = [
        p.class_
        for p in manifest.permissions_of(MediaPermission)
        if MediaCapture.FILE in p.capture and p.class_ is not None
    ]
    if not classes:
        return None
    report = await session.get(FileSafetyReport, tenant)
    return SheetFilesOut(
        data_class=max(classes).value,  # type: ignore[arg-type]
        kinds=[] if report is None else [str(k) for k in report.kinds],
        max_bytes=None if report is None else report.max_bytes,
        scanner="unknown" if report is None else ("on" if report.scanner else "off"),
        scanner_required=False if report is None else report.scanner_required,
        retention_days=manifest.metadata.retention_days,
    )


@router.get("/{app_id}/security-sheet", response_model=SecuritySheetOut)
async def get_security_sheet(
    app_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> SecuritySheetOut:
    """Security and data-protection sheet of the app's current release.

    Owners, compliance readers and administrators get the full view; people who
    may open the app get the user view; everyone else gets the 404 of an
    unknown app.
    """
    app = await get_app(session, actor.tenant, app_id)
    release, full = await _release_for(session, actor, app)
    manifest = manifest_from_mapping(release.manifest)
    scopes = scopes_from_manifest(manifest)
    owners = await owner_subs(session, app)
    sheet = data_sheet_of(release)
    if not full:
        sheet = _user_tables(sheet, actor, actor.sub in owners.values())
    models = await release_models(session, actor.tenant, release)
    egress: list[SheetEgressOut] = []
    for permission in manifest.spec.permissions:
        if isinstance(permission, EgressPermission):
            egress.append(
                SheetEgressOut(
                    channel=permission.channel.value,
                    count=len(permission.targets),
                    targets=sorted(permission.targets) if full else [],
                )
            )
    egress.sort(key=lambda e: list(EgressChannel).index(EgressChannel(e.channel)))
    connectors = sorted(
        format_scope(s) for s in scopes if s.kind in {ScopeKind.TOOL, ScopeKind.VIEW}
    )
    # The builder's rule (``DataSheetOut.personal_data``): a class above "internal" is
    # personal, also when it comes from a source rather than a table column.
    personal = release.data_class not in {"public", "internal"} or any(
        t.personal_columns for t in data_sheet_of(release).tables
    )
    return SecuritySheetOut(
        view="full" if full else "user",
        app_id=app.id,
        app_name=app.name,
        team=app.team,
        release_number=release.number,
        released_at=release.promoted_at,
        purpose=manifest.metadata.purpose,
        data_class=release.data_class,  # type: ignore[arg-type]
        personal_data=personal,
        reach=manifest.spec.visibility.reach.value,
        groups=sorted(manifest.spec.visibility.groups) if full else [],
        data_sheet=sheet,
        models=models,
        # A model without a known location counts as outside: nothing proves it is inside.
        data_leaves_infrastructure=any(
            m.with_data and (not m.locations or any(loc != "local" for loc in m.locations))
            for m in models
        ),
        connectors=connectors if full else [],
        connector_count=len(connectors),
        egress=egress,
        exports=sorted(s.resource for s in scopes if s.kind is ScopeKind.EXPORT),
        offline_tables=[
            t
            for t in (() if manifest.spec.offline is None else manifest.spec.offline.tables)
            if full or t in {table.name for table in sheet.tables}
        ],
        media=sorted(s.resource for s in scopes if s.kind is ScopeKind.MEDIA),
        files=await _files(session, actor.tenant, manifest),
        approvals=await _approvals(session, actor, app, named=full),
        generated_at=ctx.clock(),
    )
