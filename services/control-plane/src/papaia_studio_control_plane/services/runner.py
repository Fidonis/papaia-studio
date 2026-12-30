"""Runner support: launch descriptors, problem reports, catalog facets and duplicate hints.

Launch descriptor (ADR-0023)
----------------------------

``GET /api/v1/apps/{slug}/launch`` tells the shell which release to frame,
where its bundle lives on the app-host and what the app may do *for this
user*. It is computed with the same policy evaluation as the gateway
(:mod:`papaia_studio_control_plane.services.access`), so the frame bar's data
summary matches what calls will actually return. The descriptor never grants
anything by itself: the gateway re-evaluates every call. It is signed (HMAC
with the attribute signing key, domain-separated by ``purpose``) so that the
gateway or a support tool can tell an altered descriptor from a genuine one,
and it expires after ``launch_ttl_seconds``.

Resource names in the summary are shown only for scopes the user is granted;
denied resources appear without a label (spec 5.3: a denial must not reveal
names the user cannot see).

Problem reports
---------------

Reports carry a category, a free-text message (encrypted at rest with the
data key, because users may paste personal data into it), the inner path of
the app and a support code. The reporter is stored as the trail pseudonym:
owners see *that* someone reported, not who; the helpdesk re-identifies only
through the break-glass procedure. A report in category ``suspicious`` also
raises a security event.
"""

from __future__ import annotations

import base64
import json
import re
import secrets
import uuid
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import ProblemError, not_found
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import (
    App,
    AppOwner,
    Connector,
    DataSource,
    DataView,
    KillSwitch,
    LegacyTool,
    PrincipalRecord,
    ProblemReport,
    Release,
)
from papaia_studio_control_plane.services import search
from papaia_studio_control_plane.services.access import (
    CurrentFacts,
    CurrentRelease,
    Feature,
    ReleaseFacts,
    ScopeVerdict,
    decide_scopes,
    load_current_facts,
    load_release_facts,
    principal_sees,
    release_features,
    session_label_ceiling,
)
from papaia_studio_control_plane.services.approval_debt import status_facts
from papaia_studio_control_plane.services.catalog import load_catalog
from papaia_studio_control_plane.services.killswitches import active_set
from papaia_studio_control_plane.services.notifications import notify
from papaia_studio_control_plane.services.policies import active_preset
from papaia_studio_control_plane.services.principals import teams_of
from papaia_studio_control_plane.services.reporting import display_names
from papaia_studio_control_plane.services.security_events import EventIn, record_events
from papaia_studio_control_plane.services.shares import in_force_shares
from papaia_studio_core.manifest import (
    HOME_SCREEN_COLORS,
    HomeScreenColor,
    HomeScreenSpec,
    Manifest,
    MediaCapture,
    MediaPermission,
    TableOperation,
    table_access,
)
from papaia_studio_core.principal import Principal
from papaia_studio_core.scopes import ScopeKind, format_scope, scopes_from_manifest

__all__ = [
    "FRAME_SANDBOX",
    "CatalogEntry",
    "CatalogFilter",
    "Identities",
    "LaunchFacts",
    "ReleaseStatusName",
    "build_launch",
    "catalog",
    "facets",
    "identities",
    "release_status",
    "launch_signature",
    "report_problem",
    "similar_apps",
    "visible_apps",
]

#: Sandbox of the app frame (spec section 3, ADR-0003, ADR-0010): scripts and
#: forms, never same-origin, popups, top navigation or downloads.
FRAME_SANDBOX = "allow-scripts allow-forms allow-modals"
_SUPPORT_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
PURPOSE_PROBLEM = "problem-report"
_WORD = re.compile(r"[a-z0-9äöüß]{3,}")
_STOP = frozenset(
    {
        "und",
        "der",
        "die",
        "das",
        "für",
        "mit",
        "von",
        "the",
        "and",
        "for",
        "with",
        "app",
        "tool",
        "eine",
        "einer",
    }
)
_RESOLVABLE = frozenset({"released", "in_review", "frozen", "killed"})

#: What the frame bar and the catalog card say about a release (B-BADGE).
ReleaseStatusName = Literal[
    "private",
    "testgroup",
    "post_review_pending",
    "reviewed",
    "self_approved",
    "no_approval_needed",
    "rejected",
    "preview",
]


def release_status(
    release: Release | CurrentRelease,
    reach: str,
    *,
    post_review_open: bool,
    rejected: bool = False,
) -> ReleaseStatusName:
    """Status label of a *live* release.

    Release 0.1 answered ``draft`` for every unreviewed private or test-group
    release although it was live, which made people think their app was not
    published (B-BADGE). A live release is never a draft:

    * ``post_review_pending`` while a retrospective review of this release is open;
    * ``rejected`` when a retrospective review refused it (the app is frozen);
    * ``private`` / ``testgroup`` for unreviewed releases with that reach (no
      review is needed for them);
    * ``self_approved`` when the author approved it herself (four eyes are off);
    * ``reviewed`` when another person approved this version, or the version it
      changes nothing against;
    * ``no_approval_needed`` for every other shared version: nobody had to
      approve it, and nobody did. It is never called reviewed.

    ``preview`` is reserved for draft previews and never returned here.
    """
    if post_review_open:
        return "post_review_pending"
    if rejected:
        return "rejected"
    if release.reviewed:
        return "self_approved" if release.self_approved else "reviewed"
    if reach == "private":
        return "private"
    if reach == "testgroup":
        return "testgroup"
    return "no_approval_needed"


@dataclass(frozen=True, slots=True)
class Identities:
    """Which identity reaches each source (S5): ``person`` or ``platform``.

    A view whose data source runs with the platform's own database login, and
    a connector registered as ``service_view``, act with the platform's
    rights; the person is limited only by groups, parameters and ``k_min``.
    The frame bar marks them so nobody mistakes them for the person's rights.
    """

    views: dict[str, str]
    connectors: dict[str, str]
    #: What the person may do in each own table of the app (its grants).
    store: dict[str, Literal["read", "write"] | None] = field(default_factory=dict)

    def of(self, kind: str, resource: str) -> Literal["person", "platform"] | None:
        """Identity for a scope kind and resource; ``None`` where no source is reached."""
        if kind == "view":
            return "platform" if self.views.get(resource, "service") == "service" else "person"
        if kind == "tool":
            return "platform" if self.connectors.get(resource) == "service_view" else "person"
        return None


async def identities(session: AsyncSession, tenant: str) -> Identities:
    """Identity modes of every view (its source's ``identity``) and connector."""
    view_rows = await session.execute(
        select(DataView.name, DataSource.identity)
        .join(
            DataSource,
            (DataSource.tenant_id == DataView.tenant_id)
            & (DataSource.name == DataView.definition["source"].astext),
            isouter=True,
        )
        .where(DataView.tenant_id == tenant)
    )
    connector_rows = await session.execute(
        select(Connector.name, Connector.auth_mode).where(Connector.tenant_id == tenant)
    )
    return Identities(
        views={name: identity or "service" for name, identity in view_rows.all()},
        connectors={name: mode for name, mode in connector_rows.all()},
    )


def store_rights(
    manifest: Manifest, principal: Principal, *, is_owner: bool
) -> dict[str, Literal["read", "write"] | None]:
    """What the person may do in each own table; ``None`` where they have no right.

    The gateway decides on every call; this only keeps the frame bar from
    promising more. Service accounts are not part of an app's audience
    (ADR-0093); a shared device is known only to the gateway.
    """
    rights: dict[str, Literal["read", "write"] | None] = {}
    for table in manifest.spec.store.tables:
        allowed = table_access(
            table,
            is_owner=is_owner,
            groups=principal.groups,
            audience=principal.is_personal_account,
        )
        if set(allowed) - {TableOperation.READ}:
            rights[table.name] = "write"
        else:
            rights[table.name] = "read" if allowed else None
    return rights


@dataclass(frozen=True, slots=True)
class LaunchFacts:
    """Everything the launch route needs to render :class:`LaunchOut`."""

    facts: ReleaseFacts
    verdicts: list[ScopeVerdict]
    status: ReleaseStatusName
    identities: Identities
    owner_name: str | None
    kill: KillSwitch | None
    issued_at: datetime
    expires_at: datetime
    bundle_path: str | None
    bundle_url: str | None
    signature: str


def launch_signature(ctx: AppContext, fields: dict[str, Any]) -> str:
    """HMAC over the descriptor fields, domain-separated from evidence signatures."""
    return ctx.signer.sign({"purpose": "launch-descriptor", **fields})


async def _app_by_ref(session: AsyncSession, tenant: str, ref: str) -> App:
    query = select(App).where(App.tenant_id == tenant)
    try:
        query = query.where(App.id == uuid.UUID(ref))
    except ValueError:
        query = query.where(App.slug == ref)
    app = (await session.execute(query)).scalar_one_or_none()
    if app is None:
        raise not_found("app")
    return app


def _kill_for(rows: Sequence[KillSwitch], app: App, facts: ReleaseFacts) -> KillSwitch | None:
    """The switch that stops this app or release for everyone (owner/scope switches excluded)."""
    targets = {
        "tenant": app.tenant_id,
        "app": str(app.id),
        "release": str(facts.release.id),
    }
    for row in rows:
        if targets.get(row.level) == row.target:
            return row
    return None


async def visible_app(session: AsyncSession, actor: Actor, ref: str) -> tuple[App, ReleaseFacts]:
    """The app ``ref`` (slug or id) and its current release, or 404 without the right to open it."""
    app = await _app_by_ref(session, actor.tenant, ref)
    if app.state not in _RESOLVABLE:
        raise not_found("app")
    facts = await load_release_facts(session, app)
    if facts is None:
        raise not_found("app")
    visible, _ = await principal_sees(session, actor.principal, app, facts.manifest, facts.owners)
    if not visible:
        raise not_found("app")
    return app, facts


async def build_launch(
    ctx: AppContext, session: AsyncSession, actor: Actor, ref: str
) -> LaunchFacts:
    """Launch facts for the current release of ``ref`` (slug or id) or 404."""
    app, facts = await visible_app(session, actor, ref)
    now = ctx.clock()
    preset = await active_preset(ctx, session, actor.tenant)
    catalog = await load_catalog(session, actor.tenant)
    kills = await active_set(session, actor.tenant)
    verdicts = decide_scopes(actor.principal, facts, catalog, preset, kills, now)
    rows = (
        (
            await session.execute(
                select(KillSwitch)
                .where(KillSwitch.tenant_id == actor.tenant, KillSwitch.active.is_(True))
                .order_by(KillSwitch.created_at)
            )
        )
        .scalars()
        .all()
    )
    kill = _kill_for(rows, app, facts)
    owners = (
        await session.execute(
            select(AppOwner.sub, AppOwner.role).where(
                AppOwner.tenant_id == actor.tenant, AppOwner.app_id == app.id
            )
        )
    ).all()
    accountable = next((sub for sub, role in owners if role == "accountable"), None)
    owner_name = None
    if accountable is not None:
        owner_name = (await display_names(session, actor.tenant, [accountable])).get(accountable)
    entry = facts.manifest.spec.entry
    bundle_path = None if kill is not None else f"/a/{actor.tenant}/{facts.release.digest}/{entry}"
    base = ctx.settings.app_host_url
    bundle_url = f"{base}{bundle_path}" if base and bundle_path else None
    expires = now + timedelta(seconds=ctx.settings.launch_ttl_seconds)
    granted = sorted(format_scope(v.scope) for v in verdicts if v.granted)
    signature = launch_signature(
        ctx,
        {
            "tenant": actor.tenant,
            "sub": actor.sub,
            "app_id": str(app.id),
            "release_id": str(facts.release.id),
            "digest": facts.release.digest,
            "granted_scopes": granted,
            "expires_at": expires.isoformat(),
        },
    )
    pending, refused = await status_facts(session, actor.tenant, [facts.release.id])
    return LaunchFacts(
        facts=facts,
        verdicts=verdicts,
        status=release_status(
            facts.release,
            facts.manifest.spec.visibility.reach.value,
            post_review_open=facts.release.id in pending,
            rejected=facts.release.id in refused,
        ),
        identities=replace(
            await identities(session, actor.tenant),
            store=store_rights(facts.manifest, actor.principal, is_owner=actor.sub in facts.owners),
        ),
        owner_name=owner_name,
        kill=kill,
        issued_at=now,
        expires_at=expires,
        bundle_path=bundle_path,
        bundle_url=bundle_url,
        signature=signature,
    )


def data_access_items(
    verdicts: Iterable[ScopeVerdict], ids: Identities | None = None
) -> list[dict[str, Any]]:
    """Frame-bar summary lines (labels only for granted resources)."""
    items: list[dict[str, Any]] = []
    for v in verdicts:
        scope = v.scope
        if scope.kind is ScopeKind.ASSISTANT:
            # What assistants may ask is not data the app reads in the browser;
            # the view or table behind the query has its own line (ADR-0072).
            continue
        kind = scope.kind.value
        access = None
        if scope.kind is ScopeKind.TOOL and scope.access is not None:
            access = scope.access.value
        elif scope.kind is ScopeKind.STORE:
            access = ids.store.get(scope.resource, "write") if ids is not None else "write"
        elif scope.kind is ScopeKind.VIEW:
            access = "read"
        reason = v.decision.reason_code
        items.append(
            {
                "kind": kind,
                "scope": format_scope(scope) if v.granted else None,
                "access": access,
                "label": scope.resource if v.granted else None,
                "data_class": v.data_class.value,
                "with_data": scope.with_data,
                "granted": v.granted,
                "outcome": v.outcome,
                "reason_code": reason.value,
                "message_key": (
                    f"access.{kind}.granted" if v.granted else f"reason.{reason.value}"
                ),
                "identity": _identity_of(ids, kind, scope.resource),
            }
        )
    return items


def _identity_of(ids: Identities | None, kind: str, resource: str) -> str | None:
    if ids is None:
        return None
    if kind == "tool":
        resource = resource.split("/", 1)[0]
    return ids.of(kind, resource)


def ceiling(verdicts: Sequence[ScopeVerdict]) -> str:
    """Session label ceiling as a wire value."""
    return session_label_ceiling(verdicts).value


def media_class(manifest: Manifest) -> str | None:
    """Class of the app's ``media`` permission for photos and speech (S6), as a wire value."""
    for permission in manifest.permissions_of(MediaPermission):
        if permission.class_ is not None and set(permission.capture) != {MediaCapture.FILE}:
            return permission.class_.value
    return None


def file_class(manifest: Manifest) -> str | None:
    """Highest class of the ``media`` entries that take files (ADR-0117), as a wire value."""
    classes = [
        p.class_
        for p in manifest.permissions_of(MediaPermission)
        if p.class_ is not None and MediaCapture.FILE in p.capture
    ]
    return max(classes).value if classes else None


def offline_tables(manifest: Manifest) -> list[str]:
    """Tables the shell may queue offline inserts for (C2)."""
    offline = manifest.spec.offline
    return [] if offline is None else list(offline.tables)


def home_screen(app_name: str, manifest: Manifest) -> dict[str, str]:
    """Name, symbol and colour of the app on a home screen (ADR-0105)."""
    spec = manifest.spec.home_screen or HomeScreenSpec()
    return {"name": spec.name or app_name, "icon": spec.icon.value, "color": spec.color.value}


#: Sides of the symbol's pictures: 192 and 512 are what browsers ask for.
HOME_SCREEN_ICON_SIZES = (192, 512)
#: Route of the gateway that draws the symbols; they name no app.
HOME_SCREEN_ICON_PATH = "/gw/v1/home-screen-icons"


def web_app_manifest(app: App, manifest: Manifest) -> dict[str, Any]:
    """The web app manifest of one app (W3C Web Application Manifest, ADR-0105).

    Every app has an ``id`` of its own, and one that survives a new slug; the
    scope ends with a slash, so ``/a/orders/`` never covers ``/a/orders-old``.
    """
    look = home_screen(app.name, manifest)
    color = HOME_SCREEN_COLORS[HomeScreenColor(look["color"])]
    own = f"/a/{app.slug}/"
    return {
        "id": f"/run/{app.id}",
        "name": look["name"],
        "short_name": look["name"],
        "start_url": own,
        "scope": own,
        "display": "standalone",
        "background_color": color,
        "theme_color": color,
        "prefer_related_applications": False,
        "icons": [
            {
                "src": f"{HOME_SCREEN_ICON_PATH}/{look['icon']}-{look['color']}-{size}.png",
                "sizes": f"{size}x{size}",
                "type": "image/png",
                "purpose": purpose,
            }
            for purpose in ("any", "maskable")
            for size in HOME_SCREEN_ICON_SIZES
        ],
    }


def llm_notice(manifest: Manifest) -> bool:
    """True when the app uses an LLM (the frame bar shows a notice)."""
    return any(s.kind is ScopeKind.LLM for s in scopes_from_manifest(manifest))


# -- problem reports -------------------------------------------------------------------------


def _support_code() -> str:
    return "TY-" + "".join(secrets.choice(_SUPPORT_ALPHABET) for _ in range(8))


async def report_problem(  # noqa: PLR0913 - report facts
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    app_id: uuid.UUID,
    category: str,
    message: str,
    inner_path: str | None,
) -> ProblemReport:
    """Store a report from a user who can see the app; notify the owners."""
    app = (
        await session.execute(select(App).where(App.tenant_id == actor.tenant, App.id == app_id))
    ).scalar_one_or_none()
    if app is None:
        raise not_found("app")
    facts = await load_release_facts(session, app)
    if facts is None:
        raise not_found("app")
    visible, _ = await principal_sees(session, actor.principal, app, facts.manifest, facts.owners)
    if not visible:
        raise not_found("app")
    nonce, ciphertext = ctx.data_sealer.seal(
        message.encode("utf-8"), tenant=actor.tenant, purpose=PURPOSE_PROBLEM
    )
    now = ctx.clock()
    pseudonym = await ctx.trail.pseudonymize(session, actor.tenant, actor.sub)
    row = ProblemReport(
        tenant_id=actor.tenant,
        app_id=app.id,
        release_id=facts.release.id,
        category=category,
        nonce=nonce,
        message_ciphertext=ciphertext,
        inner_path=inner_path,
        support_code=_support_code(),
        reporter_pseudonym=pseudonym,
        status="open",
    )
    session.add(row)
    await session.flush()
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.PROBLEM_REPORTED,
        actor_sub=actor.sub,
        now=now,
        subject={"app_id": str(app.id), "problem_report_id": str(row.id)},
        data={"category": category, "support_code": row.support_code},
    )
    for sub in sorted(facts.owners):
        await notify(
            session,
            actor.tenant,
            sub,
            "app.problem_reported",
            app_id=app.id,
            data={"support_code": row.support_code, "category": category},
        )
    if category == "suspicious":
        await record_events(
            ctx,
            session,
            actor.tenant,
            [
                EventIn(
                    occurred_at=now,
                    kind="problem_report.suspicious",
                    severity="warn",
                    source="control_plane",
                    app_id=app.id,
                    release_id=str(facts.release.id),
                    actor_pseudonym=pseudonym,
                    details={"support_code": row.support_code},
                )
            ],
        )
    return row


#: Reports a reporter sees in "My reports" (newest first).
MY_REPORTS_LIMIT = 50


async def my_problem_reports(
    ctx: AppContext, session: AsyncSession, actor: Actor
) -> list[tuple[ProblemReport, str | None]]:
    """The caller's own problem reports with the app name, newest first (ADR-0063).

    Reports carry only the reporter's trail pseudonym; the caller's own
    pseudonym finds them without storing their subject anywhere new. The app
    name is given only while the caller can still open the app, so the list
    never names an app the caller lost access to. The message stays sealed:
    the list says what happened to a report, not what it said.
    """
    pseudonym = await ctx.trail.pseudonymize(session, actor.tenant, actor.sub)
    rows = list(
        (
            await session.execute(
                select(ProblemReport)
                .where(
                    ProblemReport.tenant_id == actor.tenant,
                    ProblemReport.reporter_pseudonym == pseudonym,
                )
                .order_by(ProblemReport.created_at.desc(), ProblemReport.id)
                .limit(MY_REPORTS_LIMIT)
            )
        ).scalars()
    )
    names = {item.app.id: item.app.name for item in await visible_apps(session, actor)}
    return [(row, names.get(row.app_id)) for row in rows]


def problem_message(ctx: AppContext, row: ProblemReport) -> str:
    """Decrypted message of a report."""
    return ctx.data_sealer.open(
        row.nonce, row.message_ciphertext, tenant=row.tenant_id, purpose=PURPOSE_PROBLEM
    ).decode("utf-8")


# -- catalog --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class VisibleApp:
    """An app the caller can open, with its current release facts."""

    app: App
    facts: CurrentFacts


async def visible_apps(session: AsyncSession, actor: Actor) -> list[VisibleApp]:
    """Every app whose current release the caller may open (owners included)."""
    rows = (
        (
            await session.execute(
                select(App)
                .where(
                    App.tenant_id == actor.tenant,
                    App.current_release_id.is_not(None),
                    App.state.in_(sorted(_RESOLVABLE - {"killed"})),
                )
                .order_by(App.name, App.id)
            )
        )
        .scalars()
        .all()
    )
    # One query each for shares, releases, owners and teams instead of some per app.
    shares = await in_force_shares(session, actor.tenant, [app.id for app in rows])
    current = await load_current_facts(session, actor.tenant, rows)
    teams = await teams_of(session, actor.tenant, actor.sub)
    result: list[VisibleApp] = []
    for app in rows:
        facts = current.get(app.id)
        if facts is None:
            continue
        visible, _ = await principal_sees(
            session, actor.principal, app, facts.manifest, facts.owners, shares[app.id], teams
        )
        if visible:
            result.append(VisibleApp(app, facts))
    return result


def _sources(manifest: Manifest) -> list[str]:
    names: set[str] = set()
    for scope in scopes_from_manifest(manifest):
        if scope.kind is ScopeKind.TOOL and scope.connector:
            names.add(scope.connector)
        elif scope.kind is ScopeKind.VIEW:
            names.add(scope.resource)
    return sorted(names)


async def facets(session: AsyncSession, actor: Actor) -> dict[str, list[str]]:
    """Filter values over the visible apps."""
    apps = await visible_apps(session, actor)
    owner_subs = {sub for item in apps for sub in item.facts.owners}
    departments: set[str] = set()
    if owner_subs:
        departments = {
            str(d)
            for d in (
                await session.execute(
                    select(PrincipalRecord.department).where(
                        PrincipalRecord.tenant_id == actor.tenant,
                        PrincipalRecord.sub.in_(sorted(owner_subs)),
                        PrincipalRecord.department.is_not(None),
                    )
                )
            ).scalars()
        }
    return {
        "departments": sorted(departments),
        "teams": sorted({item.app.team for item in apps}),
        "data_sources": sorted({s for item in apps for s in _sources(item.facts.manifest)}),
        "purposes": sorted(
            {
                str(item.facts.manifest.metadata.purpose)
                for item in apps
                if item.facts.manifest.metadata.purpose
            }
        ),
        "data_classes": sorted(
            {item.facts.release.data_class for item in apps},
            key=lambda v: _CLASS_ORDER.get(v, 99),
        ),
        "tiers": sorted({item.facts.release.tier for item in apps}, key="GTHK".index),
    }


@dataclass(frozen=True, slots=True)
class CatalogFilter:
    """Catalog filters; all optional and ANDed. Values come from :func:`facets`."""

    q: str | None = None
    department: str | None = None
    team: str | None = None
    data_source: str | None = None
    purpose: str | None = None
    data_class: str | None = None
    tier: str | None = None


@dataclass(frozen=True, slots=True)
class CatalogEntry:
    """One catalog card: a visible app with its current release facts."""

    item: VisibleApp
    owner_name: str | None
    department: str | None
    status: ReleaseStatusName


def _catalog_token(rank: int, name: str, app_id: uuid.UUID) -> str:
    raw = json.dumps([rank, name, str(app_id)], separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _catalog_position(token: str) -> tuple[int, str, str]:
    """Position (rank, name, id) of the last card of the previous page.

    Tokens issued before ranked search hold only (name, id); they read as rank 0.
    """
    try:
        padded = token + "=" * (-len(token) % 4)
        decoded = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        if not isinstance(decoded, list) or len(decoded) not in {2, 3}:
            raise TypeError("unexpected page token shape")
        rank = int(decoded[0]) if len(decoded) == 3 else 0  # noqa: PLR2004
        name, app_id = decoded[-2:]
        return rank, str(name), str(uuid.UUID(str(app_id)))
    except (ValueError, TypeError) as exc:
        raise ProblemError(400, "invalid_page_token", "The page token is not valid.") from exc


def _matches(item: VisibleApp, flt: CatalogFilter, department: str | None) -> int | None:
    """Search rank of ``item`` (:func:`search.rank`), or ``None`` when a filter excludes it."""
    manifest = item.facts.manifest
    purpose = str(manifest.metadata.purpose or "")
    checks = (
        flt.department is None or department == flt.department,
        flt.team is None or item.app.team == flt.team,
        flt.data_source is None or flt.data_source in _sources(manifest),
        flt.purpose is None or purpose == flt.purpose,
        flt.data_class is None or item.facts.release.data_class == flt.data_class,
        flt.tier is None or item.facts.release.tier == flt.tier,
    )
    if not all(checks):
        return None
    wanted = search.query_words(flt.q or "")
    return search.rank(wanted, item.app.name, item.app.description, purpose)


def features(release: Release) -> list[Feature]:
    """What sets the release apart for its users: it only shows data, or it listens."""
    return release_features(release.check_report.get("shows_only"), release.approved_scopes)


async def catalog(
    session: AsyncSession,
    actor: Actor,
    flt: CatalogFilter,
    *,
    limit: int,
    page_token: str | None,
) -> tuple[list[CatalogEntry], str | None]:
    """One page of the catalog: apps the caller may open, filtered and ordered.

    Without a search the order is by name; with one, by search rank first
    (:mod:`~papaia_studio_control_plane.services.search`: name hits, other
    exact hits, tolerant hits), then by name.

    Visibility is the gateway's rule (:func:`visible_apps`), so the catalog
    never lists an app the caller could not start. Filtering happens after
    the visibility check, so a filter value can never reveal a hidden app.
    The page token is the position (name, id) of the last card.
    """
    apps = await visible_apps(session, actor)
    app_ids = [item.app.id for item in apps]
    accountable: dict[uuid.UUID, str] = {}
    if app_ids:
        owner_rows = await session.execute(
            select(AppOwner.app_id, AppOwner.sub).where(
                AppOwner.tenant_id == actor.tenant,
                AppOwner.app_id.in_(app_ids),
                AppOwner.role == "accountable",
            )
        )
        accountable = {app_id: sub for app_id, sub in owner_rows.all()}
    people: dict[str, tuple[str | None, str | None]] = {}
    if accountable:
        person_rows = await session.execute(
            select(
                PrincipalRecord.sub, PrincipalRecord.display_name, PrincipalRecord.department
            ).where(
                PrincipalRecord.tenant_id == actor.tenant,
                PrincipalRecord.sub.in_(sorted(set(accountable.values()))),
            )
        )
        people = {sub: (name, dept) for sub, name, dept in person_rows.all()}
    pending, refused = await status_facts(
        session, actor.tenant, {item.facts.release.id for item in apps}
    )
    entries: list[tuple[int, CatalogEntry]] = []
    for item in apps:
        owner = accountable.get(item.app.id)
        name, department = people.get(owner, (None, None)) if owner else (None, None)
        rank = _matches(item, flt, department)
        if rank is not None:
            status = release_status(
                item.facts.release,
                item.facts.manifest.spec.visibility.reach.value,
                post_review_open=item.facts.release.id in pending,
                rejected=item.facts.release.id in refused,
            )
            entries.append(
                (
                    rank,
                    CatalogEntry(item=item, owner_name=name, department=department, status=status),
                )
            )

    def position(ranked: tuple[int, CatalogEntry]) -> tuple[int, str, str]:
        rank, entry = ranked
        return rank, entry.item.app.name.lower(), str(entry.item.app.id)

    entries.sort(key=position)
    if page_token:
        after = _catalog_position(page_token)
        entries = [e for e in entries if position(e) > after]
    page, rest = entries[:limit], entries[limit:]
    token = None
    if rest and page:
        last_rank, last = page[-1]
        token = _catalog_token(last_rank, last.item.app.name.lower(), last.item.app.id)
    return [entry for _, entry in page], token


async def catalog_suggestion(session: AsyncSession, actor: Actor, query: str) -> str | None:
    """A corrected search for "did you mean …", from the apps the caller may open."""
    texts: list[str] = []
    for item in await visible_apps(session, actor):
        texts.extend((item.app.name, item.app.description))
    return search.suggestion(query, texts)


_CLASS_ORDER = {
    name: i
    for i, name in enumerate(
        (
            "public",
            "internal",
            "partner_contact",
            "personal",
            "employee",
            "confidential",
            "special",
            "professional_secret",
        )
    )
}


def _terms(text: str) -> Counter[str]:
    return Counter(w for w in _WORD.findall(text.lower()) if w not in _STOP)


async def similar_apps(
    session: AsyncSession, actor: Actor, purpose: str, *, limit: int = 5
) -> tuple[list[tuple[VisibleApp, float, list[str]]], int]:
    """Visible apps with a similar purpose, plus the number of matching legacy tools.

    Duplicate detection (spec section 8): before building, authors see apps
    that already do something similar. Scoring is a plain term overlap
    (Dice coefficient over name, description and purpose), which is
    explainable ("matched: invoice, approval") and needs no index; only apps
    the caller may open are compared, so the hint never reveals hidden apps.
    """
    wanted = _terms(purpose)
    if not wanted:
        return [], 0
    scored: list[tuple[VisibleApp, float, list[str]]] = []
    for item in await visible_apps(session, actor):
        meta = item.facts.manifest.metadata
        terms = _terms(" ".join([meta.name, meta.description, str(meta.purpose or "")]))
        common = sorted(set(wanted) & set(terms))
        if not common:
            continue
        score = 2 * len(common) / (len(set(wanted)) + len(set(terms)))
        scored.append((item, round(score, 3), common))
    scored.sort(key=lambda t: (-t[1], t[0].app.name))
    legacy = (
        await session.execute(select(LegacyTool.name).where(LegacyTool.tenant_id == actor.tenant))
    ).scalars()
    legacy_hits = sum(1 for name in legacy if set(_terms(str(name))) & set(wanted))
    return scored[:limit], legacy_hits
