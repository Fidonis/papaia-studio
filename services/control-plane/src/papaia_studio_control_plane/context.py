"""Process-wide service container and FastAPI dependencies.

:class:`AppContext` is built once at startup and stored on ``app.state``.
Handlers receive it, a transactional session and the authenticated
:class:`~papaia_studio_control_plane.auth.Actor` through dependencies, which keeps
every endpoint explicit about what it touches and lets tests swap pieces
(for example the JWKS provider or the clock) without monkeypatching.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Annotated

from fastapi import Depends, Request
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import (
    PRINCIPAL_HEADER,
    Actor,
    JwksProvider,
    PrincipalClaims,
    PrincipalVerifier,
    build_principal,
    check_internal_caller,
    claim_evidence,
)
from papaia_studio_control_plane.bundlestore import BundleStore
from papaia_studio_control_plane.crypto import AttributeSigner, Sealer
from papaia_studio_control_plane.db import Database, utcnow
from papaia_studio_control_plane.erasure import ErasureState, journal_from_settings
from papaia_studio_control_plane.errors import ProblemError
from papaia_studio_control_plane.gitstore import GitStore
from papaia_studio_control_plane.governance_trail import TrailService
from papaia_studio_control_plane.models import PrincipalRecord
from papaia_studio_control_plane.ratelimit import SlidingWindowLimiter
from papaia_studio_control_plane.services.group_directory import GroupDirectory
from papaia_studio_control_plane.settings import Settings
from papaia_studio_core.channels import caller_query_allowed, channel_allows, needs_step_up
from papaia_studio_core.qualification import Evidence, EvidenceSource, QualificationLevel

if TYPE_CHECKING:
    from papaia_studio_control_plane.services.trail_export import TrailExportStats

__all__ = [
    "ActorDep",
    "AppContext",
    "ContextDep",
    "NowDep",
    "SessionDep",
    "build_context",
    "internal_caller",
]

#: Principal cache rows are refreshed at most this often per subject.
_PRINCIPAL_REFRESH_SECONDS = 300


def _trail_export_stats() -> TrailExportStats:
    from papaia_studio_control_plane.services.trail_export import (  # noqa: PLC0415 - cycle
        TrailExportStats,
    )

    return TrailExportStats()


@dataclass
class AppContext:
    """Everything a request handler or job needs."""

    settings: Settings
    db: Database
    verifier: PrincipalVerifier
    trail: TrailService
    git: GitStore
    bundles: BundleStore
    signer: AttributeSigner
    data_sealer: Sealer
    clock: Callable[[], datetime] = field(default=utcnow)
    #: Lookups of people per caller (deputy picker, ADR-0060): 30 a minute.
    people_lookups: SlidingWindowLimiter = field(
        default_factory=lambda: SlidingWindowLimiter(limit=30, window=60.0)
    )
    #: Backlog and progress of the SIEM trail export (ADR-0068), for ``/metrics``.
    trail_export: TrailExportStats = field(default_factory=_trail_export_stats)
    #: Erasure journal and start check (sicherheit §4.9); ``None`` when not configured.
    erasure: ErasureState | None = None
    #: Group directory of the platform (``platform/groups.json``, spec S-13).
    groups: GroupDirectory = field(default_factory=lambda: GroupDirectory(None))


def build_context(settings: Settings, *, jwks: JwksProvider | None = None) -> AppContext:
    """Create the container from settings."""
    db = Database(settings)
    jwks = jwks or JwksProvider(settings)
    mapping_sealer = Sealer(settings.trail_mapping_key_bytes, settings.trail_mapping_key_id)
    journal = journal_from_settings(settings)
    return AppContext(
        settings=settings,
        db=db,
        verifier=PrincipalVerifier(settings, jwks),
        trail=TrailService(settings.trail_pseudonym_key_bytes, mapping_sealer),
        git=GitStore(settings.git_root),
        bundles=BundleStore(settings.bundle_root),
        signer=AttributeSigner(settings.attribute_signing_key_bytes),
        data_sealer=Sealer(settings.data_encryption_key_bytes, "data"),
        erasure=None if journal is None else ErasureState(journal),
        groups=GroupDirectory(settings.platform_groups_file),
    )


def get_context(request: Request) -> AppContext:
    """The container of the running app."""
    ctx: AppContext = request.app.state.ctx
    return ctx


ContextDep = Annotated[AppContext, Depends(get_context)]


async def get_session(ctx: ContextDep) -> AsyncIterator[AsyncSession]:
    """One transaction per request (commit on success, rollback on error).

    Trail events attached to a :class:`ProblemError` (``audit``) are written
    after the rollback in their own transaction; the rollback has released the
    per-tenant trail lock, so this cannot deadlock.
    """
    try:
        async with ctx.db.session() as session:
            yield session
    except ProblemError as exc:
        if exc.audit:
            async with ctx.db.session() as audit_session:
                for event in exc.audit:
                    await ctx.trail.append(audit_session, **event)
        raise


#: ``scope="function"`` commits when the endpoint returns, *before* the response
#: is sent, so a client never sees a success for a transaction that failed.
SessionDep = Annotated[AsyncSession, Depends(get_session, scope="function")]


def get_now(ctx: ContextDep) -> datetime:
    """Request time from the container clock (overridable in tests)."""
    return ctx.clock()


NowDep = Annotated[datetime, Depends(get_now)]


async def get_actor(request: Request, ctx: ContextDep, session: SessionDep, now: NowDep) -> Actor:
    """Verify the principal assertion and assemble the core principal.

    Qualification evidence comes from the signed attribute store; rows with an
    invalid signature are ignored (fail closed). Deactivated principals (SCIM
    leaver) are rejected even with a valid assertion, so an IdP that is slow
    to revoke sessions cannot keep a leaver acting.

    Calls of other modules (channels ``me`` and ``tasks``, or a builder call
    with ``ty_caller``) never write the principal record: the token another
    module exchanges for Studio's audience may carry fewer roles, groups or
    attributes than the console's sign-in, and must not overwrite what
    ``notify_role``, the deputy pickers and the
    access rules read. The deactivation check applies to them as well.
    """
    from papaia_studio_control_plane.services.qualifications import (  # noqa: PLC0415 - cycle
        load_valid_evidence,
    )

    claims = await ctx.verifier.verify(request.headers.get(PRINCIPAL_HEADER))
    enforce_channel(
        claims,
        request.method,
        request.scope.get("path", ""),
        now,
        ctx.settings,
        query=request.url.query,
    )
    from_console = claims.channel not in {"me", "tasks"} and claims.caller is None
    # A transaction of its own, finished before the request's begins: within the
    # request's, the row would stay locked until a slow request ends, and every other
    # request of the same page would wait for it and fail (first sign-in, new groups).
    async with ctx.db.session() as own:
        record = (
            await own.execute(
                select(PrincipalRecord).where(
                    PrincipalRecord.tenant_id == claims.tenant, PrincipalRecord.sub == claims.sub
                )
            )
        ).scalar_one_or_none()
        if record is not None and not record.active:
            raise ProblemError(403, "principal_deactivated", "This account is deactivated.")
        if from_console:
            await _record_principal(own, record, claims, now)
    evidence: tuple[Evidence, ...] = await load_valid_evidence(
        session, ctx.signer, claims.tenant, claims.sub
    )
    if not from_console and record is not None and not claim_evidence(claims):
        # The exchange of another module names no level: a reviewer would see no
        # review there. The level of the last console sign-in counts, as its groups do.
        evidence += recorded_evidence(record)
    return Actor(principal=ctx.groups.enrich(build_principal(claims, evidence)), claims=claims)


def recorded_evidence(record: PrincipalRecord) -> tuple[Evidence, ...]:
    """The level the identity provider named at the last console sign-in, if any."""
    if record.qualification is None or record.last_seen_at is None:
        return ()
    level = QualificationLevel(record.qualification)
    return (Evidence(level, EvidenceSource.IDP_CLAIM, record.last_seen_at),)


async def _record_principal(
    session: AsyncSession, record: PrincipalRecord | None, claims: PrincipalClaims, now: datetime
) -> None:
    """Create or refresh the principal record from the claims of a console-side sign-in."""
    level = max((int(e.level) for e in claim_evidence(claims)), default=None)
    if record is None:
        await session.execute(
            insert(PrincipalRecord)
            .values(
                tenant_id=claims.tenant,
                sub=claims.sub,
                person_id=claims.person_id,
                display_name=claims.display_name,
                department=claims.department,
                account_type=claims.account_type.value,
                groups=list(claims.groups),
                roles=list(claims.roles),
                qualification=level,
                active=True,
                last_seen_at=now,
            )
            .on_conflict_do_nothing(index_elements=["tenant_id", "sub"])
        )
    elif (
        record.last_seen_at is None
        or (now - record.last_seen_at).total_seconds() > _PRINCIPAL_REFRESH_SECONDS
        or sorted(record.groups) != sorted(claims.groups)
        or sorted(record.roles) != sorted(claims.roles)
        or (claims.department is not None and claims.department != record.department)
        or record.qualification != level
    ):
        await session.execute(
            update(PrincipalRecord)
            .where(PrincipalRecord.id == record.id)
            .values(
                person_id=claims.person_id or record.person_id,
                display_name=claims.display_name or record.display_name,
                department=claims.department or record.department,
                account_type=claims.account_type.value,
                groups=list(claims.groups),
                roles=list(claims.roles),
                qualification=level,
                last_seen_at=now,
            )
        )


_API_PREFIX = "/api/v1/"


def enforce_channel(  # noqa: PLR0913 - the parts of a request the table judges
    claims: PrincipalClaims,
    method: str,
    path: str,
    now: datetime,
    settings: Settings,
    *,
    query: str = "",
) -> None:
    """Second check of the gateway's channel and step-up rules (SR-06).

    The gateway refuses these requests already; checking them again from the
    signed assertion means a gateway route that mints assertions itself (the
    builder chat does) cannot reach more than its channel allows. The table is
    shared (:mod:`papaia_studio_core.channels`), so both checks cannot drift apart.
    """
    if not path.startswith(_API_PREFIX):
        return
    relative = path[len(_API_PREFIX) :]
    if not channel_allows(
        claims.channel, method, relative, caller=claims.caller
    ) or not caller_query_allowed(claims.channel, relative, query):
        raise ProblemError(403, "channel_forbidden", "This sign-in channel may not do this.")
    if claims.channel == "shell" and needs_step_up(method, relative):
        signed_in = claims.auth_time
        if signed_in is None or now.timestamp() - signed_in > settings.step_up_max_age:
            raise ProblemError(
                401, "step_up_required", "Please sign in again to confirm this action."
            )


ActorDep = Annotated[Actor, Depends(get_actor)]


def internal_caller(request: Request, ctx: ContextDep) -> None:
    """Dependency guarding ``/internal/v1``."""
    check_internal_caller(ctx.settings, request.headers, path=request.url.path)
