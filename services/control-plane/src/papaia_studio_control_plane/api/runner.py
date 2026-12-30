"""``/api/v1/apps``: catalog facets, duplicate hints, launch descriptors and problem reports.

Registered *before* :mod:`papaia_studio_control_plane.api.apps` so that the
literal paths ``/apps/facets`` and ``/apps/similar`` win over
``/apps/{app_id}``.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy import select

from papaia_studio_control_plane.api.schemas_console import (
    CatalogAppOut,
    CatalogFacetsOut,
    CatalogSuggestionOut,
    DataAccessItemOut,
    FramePolicyOut,
    HomeScreenOut,
    KillNoticeOut,
    LaunchOut,
    LinkPolicyOut,
    PersonRefOut,
    ProblemReportIn,
    ProblemReportOut,
    ProblemReportReceiptOut,
    SimilarAppOut,
    SimilarAppsOut,
)
from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.errors import conflict, not_found
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import ProblemReport
from papaia_studio_control_plane.pagination import Page, PageDep, paginate
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import personal_apps, runner
from papaia_studio_control_plane.services.common import get_app, owner_subs
from papaia_studio_control_plane.services.tenant_settings import load_tenant_settings

router = APIRouter(prefix="/apps", tags=["runner"])


@router.get("/facets", response_model=CatalogFacetsOut, summary="Catalog filter values")
async def catalog_facets(session: SessionDep, actor: ActorDep) -> CatalogFacetsOut:
    """Departments, teams, sources, purposes, classes and tiers of the apps the caller can open."""
    return CatalogFacetsOut.model_validate(await runner.facets(session, actor))


@router.get("/catalog", response_model=Page[CatalogAppOut], summary="Apps the caller can open")
async def catalog(  # noqa: PLR0913, PLR0917 - filters
    session: SessionDep,
    actor: ActorDep,
    q: Annotated[str | None, Query(max_length=120)] = None,
    department: Annotated[str | None, Query(max_length=255)] = None,
    team: Annotated[str | None, Query(max_length=128)] = None,
    data_source: Annotated[str | None, Query(max_length=128)] = None,
    purpose: Annotated[str | None, Query(max_length=500)] = None,
    data_class: Annotated[str | None, Query(max_length=32)] = None,
    tier: Annotated[str | None, Query(pattern="^[GTHK]$")] = None,
    limit: Annotated[int, Query(ge=1, le=200, description="Maximum number of items")] = 50,
    page_token: Annotated[
        str | None, Query(max_length=400, description="Opaque token from a previous page")
    ] = None,
) -> Page[CatalogAppOut]:
    """Catalog cards with filters, by search rank and name (only apps the caller may open)."""
    entries, token = await runner.catalog(
        session,
        actor,
        runner.CatalogFilter(
            q=q or None,
            department=department or None,
            team=team or None,
            data_source=data_source or None,
            purpose=purpose or None,
            data_class=data_class or None,
            tier=tier,
        ),
        limit=limit,
        page_token=page_token,
    )
    items = []
    for entry in entries:
        app, release, manifest = entry.item.app, entry.item.facts.release, entry.item.facts.manifest
        items.append(
            CatalogAppOut(
                id=app.id,
                slug=app.slug,
                name=app.name,
                description=app.description,
                purpose=manifest.metadata.purpose,
                team=app.team,
                department=entry.department,
                owner=PersonRefOut(display_name=entry.owner_name) if entry.owner_name else None,
                status=entry.status,
                state=app.state,
                tier=release.tier,  # type: ignore[arg-type]
                data_class=release.data_class,  # type: ignore[arg-type]
                reach=manifest.spec.visibility.reach.value,
                criticality=manifest.metadata.criticality.value,
                release_number=release.number,
                updated_at=release.promoted_at or release.created_at,
                features=list(entry.item.facts.content.features),
            )
        )
    return Page[CatalogAppOut](items=items, next_page_token=token)


@router.get(
    "/catalog/suggestion",
    response_model=CatalogSuggestionOut,
    summary="Did-you-mean suggestion for a catalog search",
)
async def catalog_suggestion(
    session: SessionDep,
    actor: ActorDep,
    q: Annotated[str, Query(min_length=1, max_length=120)],
) -> CatalogSuggestionOut:
    """A corrected search for a query that found nothing (only words of visible apps)."""
    return CatalogSuggestionOut(suggestion=await runner.catalog_suggestion(session, actor, q))


@router.get("/similar", response_model=SimilarAppsOut, summary="Apps with a similar purpose")
async def similar(
    session: SessionDep,
    actor: ActorDep,
    purpose: Annotated[str, Query(min_length=3, max_length=500)],
) -> SimilarAppsOut:
    """Duplicate hint before building (only apps the caller may open are compared)."""
    found, legacy = await runner.similar_apps(session, actor, purpose)
    return SimilarAppsOut(
        items=[
            SimilarAppOut(
                id=item.app.id,
                slug=item.app.slug,
                name=item.app.name,
                description=item.app.description,
                purpose=item.facts.manifest.metadata.purpose,
                team=item.app.team,
                tier=item.facts.release.tier,
                score=score,
                matched_terms=terms,
                features=list(item.facts.content.features),
            )
            for item, score, terms in found
        ],
        legacy_tools=legacy,
    )


@router.get("/{app_ref}/launch", response_model=LaunchOut, summary="Signed launch descriptor")
async def launch(app_ref: str, ctx: ContextDep, session: SessionDep, actor: ActorDep) -> LaunchOut:
    """What the shell needs to start the current release for the caller (slug or id)."""
    result = await runner.build_launch(ctx, session, actor, app_ref)
    if result.kill is None:
        # "Recently used" for the caller only (ADR-0063): which app, never when.
        await personal_apps.note_use(session, actor, result.facts.app.id)
    settings = await load_tenant_settings(session, actor.tenant)
    facts = result.facts
    app, release, manifest = facts.app, facts.release, facts.manifest
    kill = result.kill
    granted = sorted(
        str(item["scope"])
        for item in runner.data_access_items(result.verdicts)
        if item["granted"] and item["scope"]
    )
    return LaunchOut(
        app_id=app.id,
        slug=app.slug,
        name=app.name,
        owner=PersonRefOut(display_name=result.owner_name) if result.owner_name else None,
        team=app.team,
        status=result.status,
        state=app.state,
        release_id=release.id,
        release_number=release.number,
        digest=release.digest,
        entry=manifest.spec.entry,
        bundle_path=result.bundle_path,
        bundle_url=result.bundle_url,
        frame_policy=FramePolicyOut(
            sandbox=runner.FRAME_SANDBOX,
            allow="",
            referrer_policy="no-referrer",
            csp_connect_src="'none'",
            network="none",
        ),
        granted_scopes=granted,
        data_access=[
            DataAccessItemOut.model_validate(i)
            for i in runner.data_access_items(result.verdicts, result.identities)
        ],
        session_label_ceiling=runner.ceiling(result.verdicts),  # type: ignore[arg-type]
        killed=(
            KillNoticeOut(
                level=kill.level,  # type: ignore[arg-type]
                support_code=f"KS-{str(kill.id)[:8].upper()}",
                since=kill.created_at,
            )
            if kill is not None
            else None
        ),
        criticality=manifest.metadata.criticality.value,
        frozen=app.frozen_at is not None,
        llm_notice=runner.llm_notice(manifest),
        link_policy=LinkPolicyOut(
            allow_hosts=list(settings.link_allow_hosts),
            allow_unlisted=settings.link_allow_unlisted,
        ),
        media_class=runner.media_class(manifest),  # type: ignore[arg-type]
        file_class=runner.file_class(manifest),  # type: ignore[arg-type]
        offline_tables=runner.offline_tables(manifest),
        home_screen=HomeScreenOut.model_validate(runner.home_screen(app.name, manifest)),
        issued_at=result.issued_at,
        expires_at=result.expires_at,
        signature=result.signature,
    )


@router.get(
    "/{app_ref}/manifest.webmanifest",
    response_class=JSONResponse,
    summary="Web app manifest of one app, for the home screen",
)
async def web_app_manifest(app_ref: str, session: SessionDep, actor: ActorDep) -> JSONResponse:
    """The web app manifest of an app the caller may open; else 404, as for an unknown app.

    Browsers read it in the background and again after the app was put on the
    home screen, so it is no use of the app: "recently used" stays as it is.
    """
    app, facts = await runner.visible_app(session, actor, app_ref)
    return JSONResponse(
        runner.web_app_manifest(app, facts.manifest),
        media_type="application/manifest+json",
        headers={"Cache-Control": "no-store"},
    )


@router.post(
    "/{app_id}/problem-reports",
    response_model=ProblemReportReceiptOut,
    status_code=status.HTTP_201_CREATED,
    summary="Report a problem with an app",
)
async def report_problem(
    app_id: uuid.UUID, body: ProblemReportIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> ProblemReportReceiptOut:
    """Store a report (message encrypted, reporter pseudonymous) and notify the owners."""
    row = await runner.report_problem(
        ctx, session, actor, app_id, body.category, body.message, body.inner_path
    )
    return ProblemReportReceiptOut(id=row.id, support_code=row.support_code)


async def _report_reader(session: SessionDep, actor: ActorDep, app_id: uuid.UUID) -> None:
    app = await get_app(session, actor.tenant, app_id)
    if actor.sub in (await owner_subs(session, app)).values():
        return
    if actor.has_role(Role.PLATFORM_ADMIN, Role.INVENTORY_ADMIN):
        return
    raise not_found("app")


def _report_out(ctx: ContextDep, row: ProblemReport) -> ProblemReportOut:
    return ProblemReportOut(
        id=row.id,
        app_id=row.app_id,
        release_id=row.release_id,
        category=row.category,
        message=runner.problem_message(ctx, row),
        inner_path=row.inner_path,
        support_code=row.support_code,
        status="resolved" if row.status == "resolved" else "open",
        created_at=row.created_at,
        resolved_at=row.resolved_at,
    )


@router.get(
    "/{app_id}/problem-reports",
    response_model=Page[ProblemReportOut],
    summary="Problem reports of an app (owners)",
)
async def list_problem_reports(
    app_id: uuid.UUID, ctx: ContextDep, session: SessionDep, actor: ActorDep, page: PageDep
) -> Page[ProblemReportOut]:
    """Reports of an app for its owners and administrators (reporters stay pseudonymous)."""
    await _report_reader(session, actor, app_id)
    query = select(ProblemReport).where(
        ProblemReport.tenant_id == actor.tenant, ProblemReport.app_id == app_id
    )
    rows, token = await paginate(session, query, ProblemReport.created_at, ProblemReport.id, page)
    return Page[ProblemReportOut](items=[_report_out(ctx, r) for r in rows], next_page_token=token)


@router.post(
    "/{app_id}/problem-reports/{report_id}:resolve",
    response_model=ProblemReportOut,
    summary="Mark a problem report as resolved",
)
async def resolve_problem_report(
    app_id: uuid.UUID,
    report_id: uuid.UUID,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
) -> ProblemReportOut:
    """Close a report (owners and administrators)."""
    await _report_reader(session, actor, app_id)
    row = (
        await session.execute(
            select(ProblemReport)
            .where(
                ProblemReport.tenant_id == actor.tenant,
                ProblemReport.app_id == app_id,
                ProblemReport.id == report_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("problem report")
    if row.status == "resolved":
        raise conflict("already_resolved", "The report is already resolved.")
    now = ctx.clock()
    row.status = "resolved"
    row.resolved_by = actor.sub
    row.resolved_at = now
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.PROBLEM_RESOLVED,
        actor_sub=actor.sub,
        now=now,
        subject={"app_id": str(app_id), "problem_report_id": str(row.id)},
    )
    return _report_out(ctx, row)
