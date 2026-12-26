"""``GET /api/v1/me/tasks`` and ``/summary``: the caller's own tasks as ``papaia.task-item/1``.

Studio is a task source of the list "Meine Aufgaben" like Data and Flow
(ADR-0066, ADR-0077). The two routes answer the console's session and, through
the gateway's channel ``tasks``, the personal area and the workflow module,
which merge the sources with the contract package's collector. Both answer
exactly the shared format: unknown fields are never added, texts are one line
of at most 200 characters, timestamps carry an offset.

One list of everything that waits for the caller's decision. While the
platform four-eyes setting is on, the caller's own submissions are left out
(someone else decides them); while it is off, they are listed too, because
she may decide them herself (Fidonis/papaia#808):

* reviews they may decide now (same eligibility as claim and approve) or
  have claimed;
* reviews of a person they stand in for that are overdue (deputy, S2);
* kill switches that wait for confirmation;
* policy, configuration, branding and catalog proposals;
* approval rules and open reviews nobody can decide any more (the group is
  gone, the person left), for administrators;
* tool changes waiting for a data owner;
* data-subject requests waiting for a privacy coordinator, and
  corrections waiting for one, due one calendar month after they came in;
* "App ansehen" for 14 days after a share newly opened an app to the caller,
  until they open it (S-14 no. 6): computed from the shares and the session,
  so a group of any size needs no member list.
* entries of apps assigned to the caller that they have not confirmed yet
  (ADR-0104): the item names the app and nothing of the entry.
* build requests of people without build right, for administrators (RE-77):
  roles are assigned in the Manager, so the item names it in ``open_in``
  (the console reads the Manager's role page from ``/build-requests/manager``).
* requests to enable a connection for apps ("Freischaltung anfragen",
  STU-31-A8), for platform and connector administrators, until a connection
  becomes active after the request.
* requests to enable a workflow for apps, for platform administrators: only they
  may propose and approve the target that answers one.

Every item follows the suite format ``papaia.task-item/1`` (the same shape
the workflow module answers), so other modules can list Studio's items and the
console can list theirs. An item names the work, links to where it is decided
and carries ids only: no content of the change, no person data beyond an app
or entry name, and no action that decides (``decide.one_click`` is false).
What the list contains follows from the caller's rights; the endpoint needs no
role of its own. A review someone else has claimed is that person's task and
leaves everybody else's list (an overdue one reaches the deputy).

The summary counts the same items: ``open``, ``overdue`` (due before now) and
``revision``, a digest over the person and the list that changes whenever the
list changes, so a counter polls the summary and fetches the list only then.
Neither route takes a query parameter: who is asking comes from the signed
principal assertion alone, never from the request.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Request
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy import ColumnElement, func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.answer_by import answer_by
from papaia_studio_control_plane.api import catalog as catalog_api
from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import ActorDep, AppContext, ContextDep, SessionDep
from papaia_studio_control_plane.errors import unprocessable
from papaia_studio_control_plane.models import (
    App,
    ConfigChange,
    Connector,
    ConnectorTool,
    KillSwitch,
    PolicyVersion,
    Release,
    Review,
    ReviewerDeputy,
    SubjectRequest,
)
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import (
    approval_rules,
    assigned_entries,
    build_rights,
    flow_requests,
    four_eyes,
    integration_requests,
    studio_notices,
    subjects,
)
from papaia_studio_control_plane.services import reviews as review_service
from papaia_studio_control_plane.services.policies import active_preset
from papaia_studio_control_plane.services.qualifications import status_for
from papaia_studio_core.approvals import alternatives_of
from papaia_studio_core.qualification import QualificationLevel

router = APIRouter(tags=["tasks"])

TASK_FORMAT: Literal["papaia.task-item/1"] = "papaia.task-item/1"
#: Longest list of the shared format (``#/$defs/list``, ``maxItems``).
MAX_TASKS = 2000
#: Longest text of an item (``Line`` and ``Label`` of the shared format).
_MAX_TEXT = 200
#: Longest id in ``ref`` (``RefValue``).
_MAX_REF = 128
#: Hours within which a kill switch has to be confirmed (spec 7).
_KILL_CONFIRM_HOURS = 48

TaskKind = Literal[
    "review",
    "deputy_review",
    "kill_confirmation",
    "policy_change",
    "config_change",
    "branding_change",
    "catalog_change",
    "tool_change",
    "privacy_request",
    "app_view",
    "assigned_entry",
    "build_request",
    "integration_request",
    "approval_unreachable",
]


def _printable(value: str) -> str:
    """``value`` with every control character (C0, DEL, C1) as a space."""
    return "".join(" " if ord(ch) < 0x20 or 0x7F <= ord(ch) < 0xA0 else ch for ch in value)  # noqa: PLR2004


def one_line(value: str) -> str:
    """A title line of the shared format: no control character, 1 to 200 characters."""
    line = " ".join(_printable(value).split())[:_MAX_TEXT].rstrip()
    return line or "-"


def label(value: str | None) -> str | None:
    """A name (``subject``, ``folder``): one line of at most 200 characters, or ``None``."""
    if value is None:
        return None
    return " ".join(_printable(value).split())[:_MAX_TEXT].rstrip()


def ref_value(value: str) -> str:
    """An id of ``ref``: ``A-Z a-z 0-9 . _ : -``, 1 to 128 characters."""
    cleaned = "".join(
        ch if ch.isascii() and (ch.isalnum() or ch in "._:-") else "_" for ch in value
    )
    return cleaned[:_MAX_REF] or "-"


def instant(value: datetime | None) -> datetime | None:
    """A timestamp with an offset; a value without a zone is UTC (how the store keeps it)."""
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


Line = Annotated[str, AfterValidator(one_line)]
Label = Annotated[str | None, AfterValidator(label)]
Instant = Annotated[datetime | None, AfterValidator(instant)]


def _refs(value: dict[str, str]) -> dict[str, str]:
    return {key: ref_value(item) for key, item in value.items()}


class TaskTitleOut(BaseModel):
    """The item's title in both console languages, from fixed sentences."""

    de: Line
    en: Line


class TaskDecideOut(BaseModel):
    """Where and how the item is decided: never in the list itself."""

    where: Literal["studio"] = "studio"
    max_age_s: int = 300
    one_click: Literal[False] = False


class TaskOpenInOut(BaseModel):
    """User interface of another module that opens the item (``open_in``): ids only, no URL."""

    module: Literal["manager"]
    target: Literal["roles"]
    id: Literal["studio"]


class TaskItemOut(BaseModel):
    """One ``papaia.task-item/1`` item."""

    format: Literal["papaia.task-item/1"] = TASK_FORMAT
    id: str
    source: Literal["studio"] = "studio"
    kind: TaskKind
    title: TaskTitleOut
    subject: Label
    folder: Label
    #: Path in the Studio console, relative to its base URL.
    href: str
    created_at: Instant
    due_at: Instant
    risk_level: Literal["G", "T", "H", "K"] | None = None
    #: Ids the console needs to open the item; never content.
    ref: Annotated[dict[str, str], AfterValidator(_refs)] = Field(default_factory=dict)
    decide: TaskDecideOut = Field(default_factory=TaskDecideOut)
    #: Another module where the item is acted on (build request: the Manager's roles).
    #: The shared format has no ``null`` here, so the field is left out when unset.
    open_in: TaskOpenInOut | None = Field(default=None, exclude_if=lambda value: value is None)


class TaskListOut(BaseModel):
    """The caller's open items, due ones first, then the newest (``#/$defs/list``)."""

    format: Literal["papaia.task-item/1"] = TASK_FORMAT
    tasks: list[TaskItemOut]


class TaskSummaryOut(BaseModel):
    """The caller's counts (``#/$defs/summary``); ``open`` may exceed the list's length."""

    open: int = Field(ge=0)
    overdue: int = Field(ge=0)
    #: Changes whenever the caller's list changes.
    revision: str


def _title(de: str, en: str) -> TaskTitleOut:
    return TaskTitleOut(de=de, en=en)


def _tier(value: str | None) -> Literal["G", "T", "H", "K"] | None:
    return value if value in {"G", "T", "H", "K"} else None  # type: ignore[return-value]


async def _review_items(ctx: AppContext, session: AsyncSession, actor: Actor) -> list[TaskItemOut]:
    preset = await active_preset(ctx, session, actor.tenant)
    level = status_for(actor, preset, ctx.clock()).level
    query = review_service.queue_query(
        actor, "open", q4=level >= QualificationLevel.Q4, q2=level >= QualificationLevel.Q2
    )
    reviews = (
        (await session.execute(query.order_by(Review.due_at).limit(MAX_TASKS))).scalars().all()
    )
    if not reviews:
        return []
    apps = {
        a.id: a
        for a in (await session.execute(select(App).where(App.id.in_({r.app_id for r in reviews}))))
        .scalars()
        .all()
    }
    releases = {
        r.id: r
        for r in (
            await session.execute(
                select(Release).where(Release.id.in_({r.release_id for r in reviews}))
            )
        )
        .scalars()
        .all()
    }
    items: list[TaskItemOut] = []
    for review in reviews:
        app, release = apps.get(review.app_id), releases.get(review.release_id)
        if app is None or release is None:  # pragma: no cover - foreign keys
            continue
        if review.claimed_by not in {None, actor.sub}:
            # Someone else is working on it: their task, not the caller's.
            continue
        roles = await review_service.actionable_roles(ctx, session, actor, review, app, release)
        if not roles and review.claimed_by != actor.sub:
            continue
        items.append(
            TaskItemOut(
                id=f"studio:review:{review.id}",
                kind="review",
                title=_title(f"Prüfung: {app.name}", f"Review: {app.name}"),
                subject=app.name,
                folder=review_service.release_team(release, app),
                href=f"/reviews/{review.id}",
                created_at=review.created_at,
                due_at=review.due_at,
                risk_level=_tier(review.tier),
                ref={"review_id": str(review.id), "release_id": str(release.id)},
            )
        )
    return items


async def _deputy_items(ctx: AppContext, session: AsyncSession, actor: Actor) -> list[TaskItemOut]:
    """Overdue reviews claimed by someone the caller stands in for (S2)."""
    now = ctx.clock()
    stands_for = (
        (
            await session.execute(
                select(ReviewerDeputy.principal_sub).where(
                    ReviewerDeputy.tenant_id == actor.tenant,
                    ReviewerDeputy.deputy_sub == actor.sub,
                    ReviewerDeputy.valid_from <= now,
                    ReviewerDeputy.valid_until > now,
                )
            )
        )
        .scalars()
        .all()
    )
    if not stands_for:
        return []
    rows = (
        await session.execute(
            select(Review, App.name)
            .join(App, App.id == Review.app_id)
            .where(
                Review.tenant_id == actor.tenant,
                Review.status == "open",
                Review.due_at < now,
                Review.claimed_by.in_(set(stands_for)),
            )
            .limit(MAX_TASKS)
        )
    ).all()
    return [
        TaskItemOut(
            id=f"studio:deputy:{review.id}",
            kind="deputy_review",
            title=_title(
                f"Vertretung: Prüfung von {name} ist überfällig",
                f"Deputy: review of {name} is overdue",
            ),
            subject=name,
            folder=None,
            href=f"/reviews/{review.id}",
            created_at=review.created_at,
            due_at=review.due_at,
            risk_level=_tier(review.tier),
            ref={"review_id": str(review.id)},
        )
        for review, name in rows
    ]


def _not_by(column: Any, actor: Actor, *, others_only: bool) -> ColumnElement[bool]:
    """``column != caller`` while four eyes are on, else no restriction."""
    return column != actor.sub if others_only else true()


async def _kill_items(
    session: AsyncSession, actor: Actor, *, others_only: bool
) -> list[TaskItemOut]:
    if not actor.has_role(Role.KILLSWITCH):
        return []
    rows = (
        (
            await session.execute(
                select(KillSwitch)
                .where(
                    KillSwitch.tenant_id == actor.tenant,
                    KillSwitch.active.is_(True),
                    KillSwitch.confirmed_at.is_(None),
                    _not_by(KillSwitch.created_by, actor, others_only=others_only),
                )
                .limit(MAX_TASKS)
            )
        )
        .scalars()
        .all()
    )
    names: dict[str, str] = {}
    ids = {r.target for r in rows if r.level == "app"}
    if ids:
        parsed = {uuid.UUID(i) for i in ids if _is_uuid(i)}
        if parsed:
            names = {
                str(app_id): name
                for app_id, name in (
                    await session.execute(
                        select(App.id, App.name).where(
                            App.tenant_id == actor.tenant, App.id.in_(parsed)
                        )
                    )
                ).all()
            }
    items: list[TaskItemOut] = []
    for row in rows:
        name = names.get(row.target)
        items.append(
            TaskItemOut(
                id=f"studio:kill:{row.id}",
                kind="kill_confirmation",
                title=_title(
                    f"Notabschaltung bestätigen: {name}" if name else "Notabschaltung bestätigen",
                    f"Confirm kill switch: {name}" if name else "Confirm kill switch",
                ),
                subject=name,
                folder=None,
                href="/admin/emergency-stop",
                created_at=row.created_at,
                due_at=row.created_at + timedelta(hours=_KILL_CONFIRM_HOURS),
                ref={"kill_switch_id": str(row.id)},
            )
        )
    return items


async def _unreachable_items(
    ctx: AppContext, session: AsyncSession, actor: Actor
) -> list[TaskItemOut]:
    """Administrators: approval rules and open reviews that nobody can decide (ADR-0109)."""
    if not actor.has_role(Role.PLATFORM_ADMIN):
        return []
    items: list[TaskItemOut] = []
    rules = await approval_rules.load(session, actor.tenant)
    if rules.spec is not None and await approval_rules.dead_entries(
        ctx, session, actor.tenant, rules.spec
    ):
        items.append(
            TaskItemOut(
                id=f"studio:approval-rules:{rules.version}",
                kind="approval_unreachable",
                title=_title(
                    "Freigaberegeln: Für einen Eintrag kann niemand mehr entscheiden",
                    "Approval rules: nobody can decide one of the entries",
                ),
                subject=None,
                folder=None,
                href="/admin/approvals",
                created_at=rules.updated_at,
                due_at=None,
                ref={"approval_rules": str(rules.version)},
            )
        )
    rows = await session.execute(
        select(Review, App.name, Release.requested_by)
        .join(App, App.id == Review.app_id)
        .join(Release, Release.id == Review.release_id)
        .where(
            Review.tenant_id == actor.tenant,
            Review.status == "open",
            # Reviews of earlier releases name roles only, as before.
            func.jsonb_array_length(Review.entries) > 0,
        )
        .order_by(Review.due_at)
        .limit(MAX_TASKS)
    )
    four = four_eyes.current(ctx.settings).required
    known: dict[str, bool] = {}
    for review, name, author in rows.all():
        without = {author} if four else set()
        stuck = False
        for entry in approval_rules.entries_of(review):
            cache = f"{entry['key']}\x00{author if four else ''}"
            if cache not in known:
                known[cache] = await approval_rules.reachable(
                    ctx, session, actor.tenant, alternatives_of(entry), without=without
                )
            stuck = stuck or not known[cache]
        if stuck:
            items.append(
                TaskItemOut(
                    id=f"studio:unreachable:{review.id}",
                    kind="approval_unreachable",
                    title=_title(
                        f"Prüfung neu zuordnen: Für {name} kann niemand entscheiden",
                        f"Reassign the review: nobody can decide on {name}",
                    ),
                    subject=name,
                    folder=None,
                    href=f"/reviews/{review.id}",
                    created_at=review.created_at,
                    due_at=review.due_at,
                    risk_level=_tier(review.tier),
                    ref={"review_id": str(review.id)},
                )
            )
    return items


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


async def _proposal_items(
    session: AsyncSession, actor: Actor, *, others_only: bool
) -> list[TaskItemOut]:
    items: list[TaskItemOut] = []
    if actor.has_role(Role.PLATFORM_ADMIN):
        policies = (
            (
                await session.execute(
                    select(PolicyVersion)
                    .where(
                        PolicyVersion.tenant_id == actor.tenant,
                        PolicyVersion.status == "proposed",
                        _not_by(PolicyVersion.proposed_by, actor, others_only=others_only),
                    )
                    .limit(MAX_TASKS)
                )
            )
            .scalars()
            .all()
        )
        items += [
            TaskItemOut(
                id=f"studio:policy:{p.id}",
                kind="policy_change",
                title=_title(
                    f"Regelwerk bestätigen: {p.name} (Version {p.version})",
                    f"Confirm rule set: {p.name} (version {p.version})",
                ),
                subject=p.name,
                folder=None,
                href="/admin/policies",
                created_at=p.created_at,
                due_at=None,
                ref={"policy_id": str(p.id)},
            )
            for p in policies
        ]
    catalog = list(catalog_api.APPLIERS)
    if actor.has_role(Role.PLATFORM_ADMIN):
        collections = None
    elif actor.has_role(*catalog_api.CATALOG_APPROVERS):
        collections = catalog
    else:
        return items
    query = select(ConfigChange).where(
        ConfigChange.tenant_id == actor.tenant,
        ConfigChange.status == "pending",
        _not_by(ConfigChange.proposed_by, actor, others_only=others_only),
    )
    if collections is not None:
        query = query.where(ConfigChange.collection.in_(collections))
    for change in (await session.execute(query.limit(MAX_TASKS))).scalars().all():
        if change.collection == "branding":
            kind: TaskKind = "branding_change"
            title = _title("Erscheinungsbild bestätigen", "Confirm branding change")
            href = "/admin/settings?tab=branding"
        elif change.collection in catalog:
            kind = "catalog_change"
            title = _title(
                f"Katalogeintrag bestätigen: {change.name}",
                f"Confirm catalog entry: {change.name}",
            )
            # Data owners find the entry on the catalog page (ADR-0066).
            href = (
                "/admin/policies?tab=changes"
                if actor.has_role(Role.PLATFORM_ADMIN)
                else "/admin/integrations/catalog"
            )
        elif change.collection == approval_rules.COLLECTION:
            kind = "config_change"
            title = _title("Freigaberegeln bestätigen", "Confirm the approval rules")
            href = "/admin/approvals"
        else:
            kind = "config_change"
            title = _title(
                f"Konfiguration bestätigen: {change.name}",
                f"Confirm configuration: {change.name}",
            )
            href = "/admin/policies?tab=changes"
        items.append(
            TaskItemOut(
                id=f"studio:config:{change.id}",
                kind=kind,
                title=title,
                subject=change.name,
                folder=change.collection,
                href=href,
                created_at=change.created_at,
                due_at=None,
                ref={"change_id": str(change.id)},
            )
        )
    return items


async def _tool_items(
    session: AsyncSession, actor: Actor, *, others_only: bool
) -> list[TaskItemOut]:
    if not actor.has_role(Role.DATA_OWNER):
        return []
    rows = (
        await session.execute(
            select(ConnectorTool, Connector.name)
            .join(Connector, Connector.id == ConnectorTool.connector_id)
            .where(
                ConnectorTool.tenant_id == actor.tenant,
                # Set together with the change; a cleared JSON column holds JSON null.
                ConnectorTool.pending_by.is_not(None),
                _not_by(ConnectorTool.pending_by, actor, others_only=others_only),
            )
            .limit(MAX_TASKS)
        )
    ).all()
    return [
        TaskItemOut(
            id=f"studio:tool:{tool.id}",
            kind="tool_change",
            title=_title(
                f"Werkzeugänderung prüfen: {connector}/{tool.name}",
                f"Check tool change: {connector}/{tool.name}",
            ),
            subject=f"{connector}/{tool.name}",
            folder=connector,
            href="/admin/tool-changes",
            created_at=tool.pending_at,
            due_at=None,
            ref={"connector": connector, "tool": tool.name},
        )
        for tool, connector in rows
    ]


#: Title of a subject request by what it waits for.
_PRIVACY_TITLES = {
    "searched": ("Auskunft freigeben (Datenschutzanfrage)", "Approve export (subject request)"),
    "erasure_pending": (
        "Löschung freigeben (Datenschutzanfrage)",
        "Approve erasure (subject request)",
    ),
    subjects.RECTIFICATION_OPEN: (
        "Berichtigung bearbeiten (Datenschutzanfrage)",
        "Handle correction (subject request)",
    ),
}


async def _privacy_items(
    session: AsyncSession, actor: Actor, *, others_only: bool
) -> list[TaskItemOut]:
    if not actor.has_role(Role.PRIVACY_COORDINATOR):
        return []
    rows = (
        (
            await session.execute(
                select(SubjectRequest)
                .where(
                    SubjectRequest.tenant_id == actor.tenant,
                    (
                        (SubjectRequest.status == "searched")
                        & _not_by(SubjectRequest.created_by, actor, others_only=others_only)
                    )
                    | (
                        (SubjectRequest.status == "erasure_pending")
                        & _not_by(
                            SubjectRequest.erasure_requested_by, actor, others_only=others_only
                        )
                    )
                    | (
                        (SubjectRequest.status == subjects.RECTIFICATION_OPEN)
                        & _not_by(SubjectRequest.created_by, actor, others_only=others_only)
                    ),
                )
                # The oldest is due first and must never fall behind the cap.
                .order_by(SubjectRequest.created_at, SubjectRequest.id)
                .limit(MAX_TASKS)
            )
        )
        .scalars()
        .all()
    )
    return [
        TaskItemOut(
            id=f"studio:privacy:{row.id}",
            kind="privacy_request",
            title=_title(*_PRIVACY_TITLES[row.status]),
            # The reference may name the person concerned: it stays on the privacy page.
            subject=None,
            folder=None,
            href="/compliance/privacy",
            created_at=row.created_at,
            due_at=answer_by(row.created_at),
            ref={"request_id": str(row.id)},
        )
        for row in rows
    ]


async def _shared_app_items(
    ctx: AppContext, session: AsyncSession, actor: Actor
) -> list[TaskItemOut]:
    shared = await studio_notices.shared_apps_for(session, actor, ctx.clock())
    return [
        TaskItemOut(
            id=f"studio:app_view:{item.app.id}",
            kind="app_view",
            title=_title(f"App ansehen: {item.app.name}", f"View app: {item.app.name}"),
            subject=item.app.name,
            folder=None,
            href=f"/a/{item.app.slug}",
            created_at=item.activated_at,
            due_at=None,
            ref={"app_id": str(item.app.id)},
        )
        for item in shared[:MAX_TASKS]
    ]


async def _assigned_items(session: AsyncSession, actor: Actor) -> list[TaskItemOut]:
    """Entries somebody gave to the caller; never what the entry says."""
    return [
        TaskItemOut(
            id=f"studio:assigned_entry:{item.row_id}",
            kind="assigned_entry",
            title=_title(
                f"Ihnen zugewiesen: Eintrag in {item.app.name}",
                f"Assigned to you: entry in {item.app.name}",
            ),
            subject=item.app.name,
            folder=None,
            href=f"/a/{item.app.slug}" + (f"/{item.screen}" if item.screen else ""),
            created_at=item.assigned_at,
            due_at=None,
            ref={"app_id": str(item.app.id), "entry_id": item.row_id},
        )
        for item in (await assigned_entries.unconfirmed(session, actor))[:MAX_TASKS]
    ]


async def _build_request_items(
    session: AsyncSession, actor: Actor, *, others_only: bool
) -> list[TaskItemOut]:
    if not actor.has_role(Role.PLATFORM_ADMIN):
        return []
    items: list[TaskItemOut] = []
    for row, name in await build_rights.open_requests(session, actor, others_only=others_only):
        de, en = (
            (f"Baurecht für {name}", f"Build right for {name}")
            if name
            else ("Baurecht für eine Person", "Build right for a person")
        )
        items.append(
            TaskItemOut(
                id=f"studio:build-request:{row.id}",
                kind="build_request",
                title=_title(de, en),
                subject=name,
                folder=None,
                href="/tasks",
                created_at=row.created_at,
                due_at=None,
                ref={"build_request_id": str(row.id)},
                open_in=TaskOpenInOut(module="manager", target="roles", id="studio"),
            )
        )
    return items


async def _integration_request_items(
    session: AsyncSession, actor: Actor, *, others_only: bool
) -> list[TaskItemOut]:
    if not any(actor.has_role(role) for role in integration_requests.DECIDERS):
        return []
    items: list[TaskItemOut] = []
    for row, name in await integration_requests.open_requests(
        session, actor, others_only=others_only
    ):
        de, en = (
            (
                f"Anbindung für Apps freischalten: Anfrage von {name}",
                f"Enable an integration for apps: request from {name}",
            )
            if name
            else (
                "Anbindung für Apps freischalten: Anfrage einer Person",
                "Enable an integration for apps: request from a person",
            )
        )
        items.append(
            TaskItemOut(
                id=f"studio:integration-request:{row.id}",
                kind="integration_request",
                title=_title(de, en),
                subject=name,
                folder=None,
                href="/admin/integrations",
                created_at=row.created_at,
                due_at=None,
                ref={"integration_request_id": str(row.id)},
            )
        )
    return items


async def _flow_enable_items(session: AsyncSession, actor: Actor) -> list[TaskItemOut]:
    """Workflows people want to start from apps (empty for people who do not decide)."""
    if not actor.has_role(*flow_requests.DECIDERS):
        return []
    return [
        TaskItemOut(
            id=f"studio:flow_enable:{item.id}",
            kind="integration_request",
            title=_title(
                f"Ablauf für Apps freischalten: {item.title}",
                f"Enable workflow for apps: {item.title}",
            ),
            subject=item.requested_by,
            folder=None,
            href=f"/admin/integrations/catalog?tab=targets&request={item.id}",
            created_at=item.created_at,
            due_at=None,
            ref={"flow_enable_request_id": str(item.id)},
        )
        for item in await flow_requests.open_enable_requests(session, actor)
    ]


def _order_key(item: TaskItemOut) -> tuple[int, float, float]:
    due = item.due_at.timestamp() if item.due_at else 0.0
    created = item.created_at.timestamp() if item.created_at else 0.0
    return (0 if item.due_at else 1, due, -created)


async def _all_items(ctx: AppContext, session: AsyncSession, actor: Actor) -> list[TaskItemOut]:
    """Every open item of the caller, sorted, before the list's cap."""
    items: list[TaskItemOut] = []
    items += await _review_items(ctx, session, actor)
    seen = {i.ref.get("review_id") for i in items}
    items += [i for i in await _deputy_items(ctx, session, actor) if i.ref["review_id"] not in seen]
    others_only = four_eyes.current(ctx.settings).required
    items += await _kill_items(session, actor, others_only=others_only)
    items += await _proposal_items(session, actor, others_only=others_only)
    items += await _unreachable_items(ctx, session, actor)
    items += await _tool_items(session, actor, others_only=others_only)
    items += await _privacy_items(session, actor, others_only=others_only)
    items += await _shared_app_items(ctx, session, actor)
    items += await _assigned_items(session, actor)
    items += await _build_request_items(session, actor, others_only=others_only)
    items += await _integration_request_items(session, actor, others_only=others_only)
    items += await _flow_enable_items(session, actor)
    items.sort(key=_order_key)
    return items


async def task_items(ctx: AppContext, session: AsyncSession, actor: Actor) -> TaskListOut:
    """Everything that waits for the caller's decision, due ones first."""
    return TaskListOut(tasks=(await _all_items(ctx, session, actor))[:MAX_TASKS])


def _revision(actor: Actor, items: list[TaskItemOut]) -> str:
    """Digest over the person and every item as listed; equal lists give equal revisions."""
    digest = hashlib.sha256()
    digest.update(f"{actor.tenant}\x00{actor.sub}".encode())
    for item in items:
        digest.update(b"\x1e")
        digest.update(item.model_dump_json().encode())
    return digest.hexdigest()[:64]


async def task_summary(ctx: AppContext, session: AsyncSession, actor: Actor) -> TaskSummaryOut:
    """The caller's counts: open items, those due before now, and the list's revision."""
    items = await _all_items(ctx, session, actor)
    now = instant(ctx.clock())
    overdue = sum(1 for i in items if i.due_at is not None and now is not None and i.due_at < now)
    return TaskSummaryOut(open=len(items), overdue=overdue, revision=_revision(actor, items))


def _no_query(request: Request) -> None:
    if request.query_params:
        # The person is the signed principal, never a parameter (``?sub=``).
        raise unprocessable("query_not_allowed", "This route takes no query parameters.")


@router.get("/me/tasks", response_model=TaskListOut, summary="My open tasks")
async def my_tasks(
    request: Request, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> TaskListOut:
    """The caller's open items in the suite format ``papaia.task-item/1``."""
    _no_query(request)
    return await task_items(ctx, session, actor)


@router.get("/me/tasks/summary", response_model=TaskSummaryOut, summary="Counts of my open tasks")
async def my_task_summary(
    request: Request, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> TaskSummaryOut:
    """``open``, ``overdue`` and ``revision`` of the caller's list (``papaia.task-item/1``)."""
    _no_query(request)
    return await task_summary(ctx, session, actor)


__all__ = [
    "TASK_FORMAT",
    "TaskItemOut",
    "TaskOpenInOut",
    "TaskListOut",
    "TaskSummaryOut",
    "instant",
    "label",
    "one_line",
    "ref_value",
    "router",
    "task_items",
    "task_summary",
]
