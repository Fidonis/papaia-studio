"""Data subject requests: search, export, erasure and correction (GDPR Art. 15 to 17).

Workflow (docs/compliance/gdpr.md):

1. A ``privacy_coordinator`` opens a request with an external reference and
   identifiers; searches without a reference are impossible.
2. The search runs over app store columns flagged ``personal: true`` and
   columns of type ``principal`` of *every* release of every app (archived
   apps and columns dropped from later manifests included, because store
   migrations are forward-only).
3. Exporting the rows needs an approval.
4. Erasure is requested by one and executed on approval.
   Whether the person who opened the request (export) or asked for erasure
   may approve or reject it herself follows the platform four-eyes setting
   (Fidonis/papaia#808): on, a second person must; off, she may, flagged
   ``selbstfreigabe: true``.
   The deletion journal records request, app, table and row keys - never
   the deleted content - and can be re-applied after a backup restore.

The gateway stores with each row who created it (:data:`OWNER_COLUMN`). Rows the
person created without being named in them are a result of their own
(``written``): "My data" counts them, the coordinators see them and a copy
holds them. An erasure leaves them in place and both sides are told so: they are
the app's records, such as an order or a report, and one approval for a whole
table must not destroy them.

The same holds for a row that was assigned to the person or that they confirmed
(:data:`ASSIGNEE_COLUMN`, :data:`TRAIL_COLUMN`, ADR-0104): it is found as
``written``, also after somebody else got it. The copy says what the person did
and when, and names nobody else.

Beside the app stores a search covers the lists the platform itself keeps for
a person (:data:`~papaia_studio_control_plane.erasure.OWN_LISTS`, ADR-0100):
which Flow processes they started and asked for, their favourites and recent
apps. Being named among those who may approve is such a list too
(:mod:`~papaia_studio_control_plane.services.approver_names`): an erasure
replaces the name by the pseudonym of the trail. These lists hold subjects
only, so the identifiers are resolved to subjects by exact match on what the
sign-in and the directory name (subject,
person id, user name, external id). A display name resolves to nobody: two
people may share it. User name and external id are known only where a
directory sends them (SCIM); a sign-in alone gives subject and person id. The
request therefore says how many accounts were recognised: with none, the lists
are not covered, and the coordinators read that before they decide. The search
records the row ids; copy and erasure cover exactly those rows. The Flow
processes themselves stay in Flow.

The reason a coordinator gives with a decision is stored in ``answer`` for the
person and shown to nobody else; the trail records only that there is one.

A correction (Art. 16, kind ``rectification``) takes none of these steps. The
person describes what is wrong, a coordinator has it corrected in the app and
closes the request as done or rejects it with a reason. It holds no
identifiers and no matches, and every function that exports, erases or
journals refuses it.

Identifiers are stored encrypted with the data key; results contain only
app ids, table names, row keys and the data class (label) of the matches.

Information-flow labels (ADR-0023): the gateway stores each app-store row
with the label it was written under, in the system columns
:data:`LABEL_CLASS_COLUMN` (data class) and :data:`LABEL_READERS_COLUMN`
(reader clauses). A search records, per table, the highest label among the
matched rows (falling back to the class the catalog assigns to the table for
rows written before labels existed), so the coordinators see how sensitive
the found data is before they approve an export. Exports strip the system
columns from the rows and report the label separately: label metadata is
platform data, not data about the subject.

App store layout (shared with the gateway, see ``/internal/v1`` store
schema): one PostgreSQL schema per app named ``app_<app id hex>``, one table
per manifest table, and the row key column ``id``. Identifiers are matched
by exact text equality, mail addresses without regard to case; tables that do
not exist yet are skipped. The gateway
owns the schemas and grants the control plane's database role ``USAGE`` and
``SELECT, DELETE`` on them (``PAPAIA_STUDIO_STORE_ERASURE_ROLE``).
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import (
    ColumnElement,
    Text,
    and_,
    any_,
    bindparam,
    cast,
    delete,
    false,
    func,
    literal,
    literal_column,
    not_,
    null,
    or_,
    quoted_name,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import TableClause, column
from sqlalchemy.sql import table as table_clause

from papaia_studio_control_plane import erasure
from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.crypto import DecryptionError
from papaia_studio_control_plane.errors import (
    ProblemError,
    conflict,
    not_found,
    unprocessable,
)
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import (
    App,
    AppOwner,
    DeletionJournalEntry,
    FlowRunStart,
    MeErasure,
    PersonalApp,
    PrincipalRecord,
    QualificationEvidence,
    Release,
    SubjectRequest,
)
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import approver_names, flow_requests, four_eyes
from papaia_studio_control_plane.services.catalog import load_catalog
from papaia_studio_control_plane.services.notifications import notify_role
from papaia_studio_control_plane.services.principals import identity_links
from papaia_studio_core.classes import DataClass, parse_data_class
from papaia_studio_core.manifest import manifest_from_mapping
from papaia_studio_core.scopes import Scope

__all__ = [
    "ASSIGNEE_COLUMN",
    "LABEL_CLASS_COLUMN",
    "LABEL_READERS_COLUMN",
    "ME_ERASURE_KINDS",
    "OWNER_COLUMN",
    "PLATFORM_APP",
    "RECTIFICATION",
    "ROW_KEY_COLUMN",
    "TRAIL_COLUMN",
    "approve",
    "approve_erasure",
    "approve_export",
    "close_rectification",
    "delete_all_rows",
    "delete_rows",
    "erasable",
    "existing_columns",
    "export_rows",
    "list_requests",
    "reapply_journal",
    "reject",
    "request_erasure",
    "resolve_subjects",
    "scan_lists",
    "search",
    "store_schema_name",
    "store_table",
]

_LOG = logging.getLogger(__name__)

#: Primary key of every app-store table, as created by the gateway's store
#: (``papaia_studio_gateway.store``: ``id uuid PRIMARY KEY``).
ROW_KEY_COLUMN = "id"
#: System columns of the information-flow labels, exactly as the gateway's
#: store writes them (ADR-0020: ``_label``, ``_readers``).
LABEL_CLASS_COLUMN = "_label"
LABEL_READERS_COLUMN = "_readers"
#: System column with the subject of the person who created the row (spec S-10).
OWNER_COLUMN = "_owner_sub"
#: System column with the state of the row's hand-over to papaia Flow (ADR-0104).
FLOW_COLUMN = "_flow"
#: System columns with the person a row is assigned to and with who assigned,
#: changed and confirmed it (ADR-0104).
ASSIGNEE_COLUMN = "_assignee_sub"
TRAIL_COLUMN = "_trail"
#: Platform columns removed from an Art. 15 copy: the labels, the tenant, the
#: writer's pseudonym (which may be another person's) and the hand-over state,
#: which repeats values of the row; the started runs have a section of their own.
_SYSTEM_COLUMNS = frozenset(
    {
        LABEL_CLASS_COLUMN,
        LABEL_READERS_COLUMN,
        "_tenant",
        "_created_by",
        OWNER_COLUMN,
        FLOW_COLUMN,
        ASSIGNEE_COLUMN,
        TRAIL_COLUMN,
    }
)
_IDENT = re.compile(r"[a-z_][a-z0-9_]{0,62}")
_PURPOSE = "subject-identifiers"
#: Sealing purpose of subject identifiers (shared with the self-service route).
PURPOSE = _PURPOSE
#: Category of the personal-area deletion that removes a person's started Flow runs.
STARTED_PROCESSES = "started_processes"
#: Category of a personal-area deletion (``MeErasure.category``) -> list kind it removes.
ME_ERASURE_KINDS = {"favourites": "favourite", "recent_apps": "recent"}
#: Kind of a correction request (Art. 16): closed by hand, never searched or erased.
RECTIFICATION = "rectification"
#: Its status while it waits, then after :func:`close_rectification`.
RECTIFICATION_OPEN = "rectification_open"
_RECTIFICATION_CLOSED = {"done": "rectified", "rejected": "rectification_rejected"}
MAX_ROWS_PER_TABLE = 10_000
#: What the copy names as the app of the platform's own lists. No app can be called
#: so: a slug holds no space and no capital letter.
PLATFORM_APP = "papaia Studio"


def store_schema_name(app_id: uuid.UUID) -> str:
    """PostgreSQL schema of an app store: same rule as the gateway's store.

    ``app_`` plus the canonical UUID with ``-`` written as ``_``; the gateway
    creates the schema, the control plane only searches and erases in it.
    """
    return "app_" + str(app_id).replace("-", "_")


def _name(identifier: str) -> quoted_name:
    """A validated identifier that is always quoted, as the gateway's store creates it."""
    if not _IDENT.fullmatch(identifier):
        raise ValueError("invalid identifier")
    return quoted_name(identifier, quote=True)


def store_table(schema: str, name: str, columns: Sequence[str]) -> TableClause:
    """``schema.name`` with the given columns, built as SQL constructs, never as text.

    App stores are defined by app manifests, so schema, table and column
    names are data: they are validated, quoted by the dialect and never
    spliced into query text.
    """
    return table_clause(
        _name(name),
        *(column(_name(c)) for c in dict.fromkeys([ROW_KEY_COLUMN, *columns])),
        schema=_name(schema),
    )


def _as_text(value: ColumnElement[Any]) -> ColumnElement[str]:
    return cast(value, Text)


def _text_in(value: ColumnElement[Any], name: str) -> ColumnElement[bool]:
    """``value::text = ANY(:name)`` with a bound text array."""
    return _as_text(value) == any_(bindparam(name, type_=ARRAY(Text)))


async def _searchable_tables(
    session: AsyncSession, tenant: str
) -> list[tuple[App, str, str, list[str], DataClass]]:
    """Every app table with its personal and principal columns, over *every* release.

    A table without such a column is listed too: its rows can still be the person's own.

    Store migrations are forward-only: a column dropped from a later manifest
    still exists and still holds data, and archived apps or apps whose current
    release was rolled back keep their tables. Searching only the current
    manifest would silently miss such data (Art. 15/17), so the union of all
    releases of all apps of the tenant is searched.
    """
    rows = (
        await session.execute(
            select(App, Release)
            .join(Release, Release.app_id == App.id)
            .where(App.tenant_id == tenant, Release.tenant_id == tenant)
            .order_by(App.id, Release.number)
        )
    ).all()
    columns: dict[tuple[uuid.UUID, str], set[str]] = {}
    classes: dict[tuple[uuid.UUID, str], DataClass] = {}
    apps: dict[uuid.UUID, App] = {}
    catalog = await load_catalog(session, tenant)
    for app, release in rows:
        apps[app.id] = app
        manifest = manifest_from_mapping(release.manifest)
        for table in manifest.spec.store.tables:
            found = {c.name for c in table.columns if c.personal or c.type.value == "principal"}
            key = (app.id, table.name)
            columns.setdefault(key, set()).update(found)
            cls = catalog.class_of(Scope.store(table.name), manifest)
            classes[key] = max(classes.get(key, DataClass.PUBLIC), cls)
    return [
        (apps[app_id], store_schema_name(app_id), table, sorted(names), classes[(app_id, table)])
        for (app_id, table), names in columns.items()
    ]


async def existing_columns(session: AsyncSession, schema: str, table: str) -> set[str] | None:
    """Columns of ``schema.table`` or ``None`` when the table does not exist.

    Uses the system catalog (readable without schema privileges) instead of
    ``to_regclass``, which raises ``permission denied`` for a schema the role
    may not use; a missing grant then surfaces as a clear 503 below.
    """
    found = await session.execute(
        text(
            "SELECT a.attname FROM pg_catalog.pg_attribute a "
            "JOIN pg_catalog.pg_class c ON c.oid = a.attrelid "
            "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = :schema AND c.relname = :table "
            "AND c.relkind IN ('r', 'p') AND a.attnum > 0 AND NOT a.attisdropped"
        ),
        {"schema": schema, "table": table},
    )
    names = {str(v) for v in found.scalars()}
    return names or None


async def _table_exists(session: AsyncSession, schema: str, table: str) -> bool:
    return await existing_columns(session, schema, table) is not None


def _store_access_missing() -> ProblemError:
    return ProblemError(
        503,
        "store_access_not_granted",
        "The control plane may not read the app stores. The gateway grants access to its "
        "database role on start-up (PAPAIA_STUDIO_STORE_ERASURE_ROLE); check that setting.",
    )


async def _find(  # noqa: PLR0913 - one parameter per query fact
    session: AsyncSession,
    schema: str,
    table: str,
    columns: list[str],
    identifiers: list[str],
    written_by: Sequence[str],
    *,
    labelled: bool,
    assignable: bool = False,
) -> tuple[list[tuple[str, str | None]], list[tuple[str, str | None]]]:
    """Rows that name an identifier, and rows one of ``written_by`` only worked on.

    With ``assignable`` the second kind covers rows assigned to the person now
    or before, and rows they assigned, changed or confirmed.

    Each row is its key and the stored label class when the table has one.
    """
    extra = [*([LABEL_CLASS_COLUMN] if labelled else []), *([OWNER_COLUMN] if written_by else [])]
    if assignable:
        extra += [ASSIGNEE_COLUMN, TRAIL_COLUMN]
    store = store_table(schema, table, [*columns, *extra])
    label = _as_text(store.c[LABEL_CLASS_COLUMN]) if labelled else null()
    # A mail address is the same in capitals; any other identifier is compared as it stands.
    mails = [i.lower() for i in identifiers if "@" in i]
    params: dict[str, Any] = {}
    named: ColumnElement[bool] = false()
    if columns:
        named = or_(*(func.coalesce(_text_in(store.c[c], "ids"), false()) for c in columns))
        params["ids"] = identifiers
        if mails:
            named = or_(
                named,
                *(
                    func.coalesce(
                        func.lower(_as_text(store.c[c]))
                        == any_(bindparam("mails", type_=ARRAY(Text))),
                        false(),
                    )
                    for c in columns
                ),
            )
            params["mails"] = mails

    async def rows(condition: ColumnElement[bool]) -> list[tuple[str, str | None]]:
        query = select(_as_text(store.c[ROW_KEY_COLUMN]), label).where(condition)
        found = await session.execute(query.limit(MAX_ROWS_PER_TABLE), params)
        return [(str(key), None if cls is None else str(cls)) for key, cls in found.all()]

    naming = await rows(named) if columns else []
    if not written_by:
        return naming, []
    params["writers"] = list(written_by)
    worked_on: ColumnElement[bool] = func.coalesce(
        _text_in(store.c[OWNER_COLUMN], "writers"), false()
    )
    if assignable:
        step = func.jsonb_array_elements(
            func.coalesce(cast(store.c[TRAIL_COLUMN], JSONB), cast(literal_column("'[]'"), JSONB)),
            type_=JSONB,
        ).column_valued("step")
        worked_on = or_(
            worked_on,
            func.coalesce(_text_in(store.c[ASSIGNEE_COLUMN], "writers"), false()),
            select(literal(1))
            .where(
                or_(
                    *(
                        step[key].astext == any_(bindparam("writers", type_=ARRAY(Text)))
                        for key in ("by", "to")
                    )
                )
            )
            .correlate(store)
            .exists(),
        )
    return naming, await rows(and_(worked_on, not_(named)))


def _max_label(stored: list[str | None], table_class: DataClass) -> DataClass:
    """Highest label among matched rows; unlabelled rows count with the table's class."""
    result = DataClass.PUBLIC
    for value in stored:
        try:
            cls = parse_data_class(value) if value else table_class
        except ValueError:
            # An unknown label must never lower the sensitivity shown.
            cls = DataClass.highest()
        result = max(result, cls)
    return result


async def scan_stores(
    session: AsyncSession, tenant: str, identifiers: list[str], subs: Sequence[str] = ()
) -> list[dict[str, Any]]:
    """Rows in all app stores that name one of ``identifiers`` (keys and classes only).

    Rows that a person of ``subs`` created or worked on and that name nobody searched for
    follow as entries of their own with ``written: True``.
    """
    results: list[dict[str, Any]] = []
    for app, schema, table, wanted, table_class in await _searchable_tables(session, tenant):
        existing = await existing_columns(session, schema, table)
        columns = [c for c in wanted if existing is not None and c in existing]
        writers = subs if existing is not None and OWNER_COLUMN in existing else ()
        if existing is None or not (columns or writers):
            continue
        try:
            naming, written = await _find(
                session,
                schema,
                table,
                columns,
                identifiers,
                writers,
                labelled=LABEL_CLASS_COLUMN in existing,
                assignable=bool(writers) and {ASSIGNEE_COLUMN, TRAIL_COLUMN} <= existing,
            )
        except DBAPIError as exc:
            if _is_permission_error(exc):
                raise _store_access_missing() from None
            raise
        for found, by_person in ((naming, False), (written, True)):
            if found:
                results.append(
                    {
                        "app_id": str(app.id),
                        "app": app.slug,
                        "table": table,
                        "row_keys": [key for key, _ in found],
                        "data_class": _max_label([cls for _, cls in found], table_class).value,
                        **({"written": True} if by_person else {}),
                    }
                )
    return results


def erasable(results: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The results an erasure deletes: not the rows the person only created."""
    return [result for result in results if not result.get("written")]


async def resolve_subjects(
    session: AsyncSession, tenant: str, identifiers: Sequence[str]
) -> list[str]:
    """Subjects one of ``identifiers`` names exactly; never by display name.

    An unknown identifier names nobody, which is no error: it may still occur
    in an app store.
    """
    known = (
        PrincipalRecord.sub,
        PrincipalRecord.person_id,
        PrincipalRecord.user_name,
        PrincipalRecord.external_id,
    )
    rows = await session.execute(
        select(PrincipalRecord.sub)
        .where(
            PrincipalRecord.tenant_id == tenant,
            or_(*(attribute.in_(identifiers) for attribute in known)),
        )
        .order_by(PrincipalRecord.sub)
    )
    return [str(sub) for sub in rows.scalars()]


async def scan_lists(
    session: AsyncSession, tenant: str, subs: Sequence[str]
) -> list[dict[str, Any]]:
    """Rows of the platform's own lists of these subjects: ``[{"table", "ids"}]``."""
    if not subs:
        return []
    found: list[dict[str, Any]] = []
    for table, model in erasure.OWN_LISTS.items():
        rows = await session.execute(
            select(model.id)
            .where(model.tenant_id == tenant, model.sub.in_(subs))
            .order_by(model.id)
            .limit(MAX_ROWS_PER_TABLE)
        )
        ids = [str(row_id) for row_id in rows.scalars()]
        if ids:
            found.append({"table": table, "ids": ids})
    named = await approver_names.find(session, tenant, subs)
    if named:
        found.append({"table": erasure.APPROVER_NAMES, "ids": named})
    return found


def _list_ids(entry: dict[str, Any]) -> list[uuid.UUID]:
    return [uuid.UUID(str(row_id)) for row_id in entry["ids"]]


def _list_count(row: SubjectRequest) -> int:
    return sum(len(entry["ids"]) for entry in row.own_lists)


async def search(  # noqa: PLR0913 - request facts
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    reference: str,
    identifiers: list[str],
    kind: str = "access",
) -> SubjectRequest:
    """Open a request and search all app stores and the person's lists on the platform.

    ``kind`` ``erasure`` opens an Art. 17 request: the search result is
    immediately the erasure request of the coordinator who opened it, so a
    second coordinator approves exactly what was found.
    """
    actor.require_role(Role.PRIVACY_COORDINATOR)
    if kind not in {"access", "erasure"}:
        raise ValueError("only access and erasure requests are searched")
    clean = sorted({i.strip() for i in identifiers if i.strip()})
    if not clean:
        raise unprocessable("identifiers_required", "Give at least one identifier.")
    exists = (
        await session.execute(
            select(SubjectRequest.id).where(
                SubjectRequest.tenant_id == actor.tenant, SubjectRequest.reference == reference
            )
        )
    ).first()
    if exists is not None:
        raise conflict("reference_exists", "A request with this reference already exists.")
    accounts = await resolve_subjects(session, actor.tenant, clean)
    # Lists and rows hold subjects themselves: one the platform no longer has an account for counts.
    subs = sorted({*accounts, *clean})
    results = await scan_stores(session, actor.tenant, clean, subs)
    own_lists = await scan_lists(session, actor.tenant, subs)
    nonce, ciphertext = ctx.data_sealer.seal(
        json.dumps(clean).encode("utf-8"), tenant=actor.tenant, purpose=_PURPOSE
    )
    now = ctx.clock()
    erasure = kind == "erasure"
    request = SubjectRequest(
        tenant_id=actor.tenant,
        reference=reference,
        kind=kind,
        status="erasure_pending" if erasure else "searched",
        erasure_requested_by=actor.sub if erasure else None,
        erasure_requested_at=now if erasure else None,
        nonce=nonce,
        identifiers_ciphertext=ciphertext,
        results=results,
        own_lists=own_lists,
        matched_accounts=len(accounts) or int(bool(own_lists)),
        created_by=actor.sub,
    )
    session.add(request)
    await session.flush()
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.SUBJECT_SEARCHED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject={"request_id": str(request.id)},
        data={
            "reference": reference,
            "kind": kind,
            "matches": sum(len(r["row_keys"]) for r in results),
            "list_entries": _list_count(request),
            "accounts": request.matched_accounts,
        },
    )
    await notify_role(
        session,
        actor.tenant,
        Role.DPO_READER,
        "subject.request",
        data={"request_id": str(request.id)},
    )
    return request


async def get_request(session: AsyncSession, actor: Actor, request_id: uuid.UUID) -> SubjectRequest:
    """Request of the tenant (coordinators only) or 404."""
    actor.require_role(Role.PRIVACY_COORDINATOR)
    row = (
        await session.execute(
            select(SubjectRequest)
            .where(SubjectRequest.tenant_id == actor.tenant, SubjectRequest.id == request_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("subject request")
    return row


async def _searched_request(
    session: AsyncSession, actor: Actor, request_id: uuid.UUID
) -> SubjectRequest:
    """A request that may be exported or erased; a correction never is (409)."""
    row = await get_request(session, actor, request_id)
    if row.kind == RECTIFICATION:
        raise conflict("invalid_state", "A correction request is closed, not exported or erased.")
    return row


async def _require_other_person(
    ctx: AppContext, session: AsyncSession, actor: Actor, other_sub: str | None
) -> Mapping[str, bool]:
    """Trail detail of the decision; ``other_sub`` herself only while four eyes are off."""
    own = False
    if other_sub is not None:
        links = await identity_links(session, actor.tenant, [other_sub])
        other = links.get(other_sub)
        other_key = f"person:{other}" if other else f"sub:{other_sub}"
        own = other_sub == actor.sub or other_key == actor.principal.identity_key
    return four_eyes.decide_own(
        ctx.settings, own=own, detail="A second person must approve this step."
    )


async def approve_export(
    ctx: AppContext, session: AsyncSession, actor: Actor, request_id: uuid.UUID
) -> SubjectRequest:
    """Approve the export (second person, or the requester while four eyes are off)."""
    row = await _searched_request(session, actor, request_id)
    if row.status != "searched":
        raise conflict("invalid_state", "The export cannot be approved in this state.")
    flag = await _require_other_person(ctx, session, actor, row.created_by)
    row.status = "export_approved"
    row.export_approved_by = actor.sub
    row.export_approved_at = ctx.clock()
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.SUBJECT_EXPORT_APPROVED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject={"request_id": str(row.id)},
        data=dict(flag),
    )
    return row


async def export_rows(
    ctx: AppContext, session: AsyncSession, actor: Actor, request_id: uuid.UUID
) -> list[dict[str, Any]]:
    """Rows of an approved request, per app and table, and the person's lists (Art. 15 copy)."""
    row = await _searched_request(session, actor, request_id)
    if row.status != "export_approved":
        raise conflict("export_not_approved", "The export needs an approval first.")
    output: list[dict[str, Any]] = []
    people = set(await _people_of(ctx, session, row))
    for result in row.results:
        schema = store_schema_name(uuid.UUID(result["app_id"]))
        table = str(result["table"])
        if not await _table_exists(session, schema, table):
            continue
        store = store_table(schema, table, []).alias("t")
        query = (
            select(_as_text(func.row_to_json(literal_column("t"))))
            .select_from(store)
            .where(_text_in(store.c[ROW_KEY_COLUMN], "keys"))
        )
        try:
            rows = (await session.execute(query, {"keys": list(result["row_keys"])})).scalars()
        except DBAPIError as exc:
            if _is_permission_error(exc):
                raise _store_access_missing() from None
            raise
        # A row that names the person is theirs to read whoever has it; one they only
        # worked on is not theirs any more once somebody else has got it.
        named = not result.get("written")
        clean_rows = [_row_copy(json.loads(r), people, named=named) for r in rows]
        output.append(
            {
                "app": result["app"],
                "table": table,
                "data_class": result.get("data_class"),
                "rows": clean_rows,
            }
        )
    output += [await _list_copy(session, actor.tenant, entry) for entry in row.own_lists]
    output += await _account_copy(session, actor.tenant, sorted(people))
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.SUBJECT_EXPORTED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject={"request_id": str(row.id)},
    )
    return output


def _row_copy(row: dict[str, Any], people: set[str], *, named: bool) -> dict[str, Any]:
    """A row for the copy: its columns, and what the person themselves had to do with it.

    Its present content only for whoever is named in it, created it or has it
    assigned now. Someone who had it earlier gets their own steps: what others
    entered since is not about them (Art. 15 (4) GDPR).
    """
    content = named or bool({row.get(OWNER_COLUMN), row.get(ASSIGNEE_COLUMN)} & people)
    copy = {
        k: v
        for k, v in row.items()
        if k not in _SYSTEM_COLUMNS and (content or k == ROW_KEY_COLUMN)
    }
    steps = [
        {
            "step": step.get("kind"),
            "at": step.get("at"),
            "by_you": step.get("by") in people,
            "to_you": step.get("to") in people,
        }
        for step in row.get(TRAIL_COLUMN) or []
        if step.get("by") in people or step.get("to") in people
    ]
    assigned = row.get(ASSIGNEE_COLUMN) in people
    if assigned or steps:
        copy["assignment"] = {"assigned_to_you": assigned, "steps": steps}
    return copy


async def _people_of(ctx: AppContext, session: AsyncSession, row: SubjectRequest) -> list[str]:
    """The accounts a request is about: the person who asked, else those the identifiers name."""
    if row.subject_sub is not None:
        return [row.subject_sub]
    try:
        sealed = ctx.data_sealer.open(
            row.nonce, row.identifiers_ciphertext, tenant=row.tenant_id, purpose=_PURPOSE
        )
    except (DecryptionError, ValueError):
        # Sealed with a key this installation no longer has: the found rows are still handed out.
        _LOG.warning("identifiers of subject request %s cannot be read", row.id)
        return []
    identifiers = [str(i) for i in json.loads(sealed)]
    if not identifiers:
        return []
    # Rows keep the subject of an account that is gone; the search looks for it as well.
    accounts = await resolve_subjects(session, row.tenant_id, identifiers)
    return sorted({*accounts, *identifiers})


async def _account_copy(
    session: AsyncSession, tenant: str, subs: Sequence[str]
) -> list[dict[str, Any]]:
    """What the platform keeps about the accounts themselves: profile, training, apps."""
    if not subs:
        return []
    people = await session.execute(
        select(PrincipalRecord)
        .where(PrincipalRecord.tenant_id == tenant, PrincipalRecord.sub.in_(subs))
        .order_by(PrincipalRecord.sub)
    )
    evidence = await session.execute(
        select(QualificationEvidence)
        .where(QualificationEvidence.tenant_id == tenant, QualificationEvidence.sub.in_(subs))
        .order_by(QualificationEvidence.achieved_at)
    )
    owned = await session.execute(
        select(App.name, AppOwner.role)
        .join(AppOwner, AppOwner.app_id == App.id)
        .where(AppOwner.tenant_id == tenant, AppOwner.sub.in_(subs))
        .order_by(App.name)
    )

    def moment(value: datetime | None) -> str | None:
        return value.isoformat() if value is not None else None

    tables: dict[str, list[dict[str, Any]]] = {
        "profile": [
            {
                "display_name": p.display_name,
                "user_name": p.user_name,
                "department": p.department,
                "groups": list(p.groups),
                "roles": list(p.roles),
                "qualification_at_sign_in": p.qualification,
                "last_seen_at": moment(p.last_seen_at),
            }
            for p in people.scalars()
        ],
        "qualifications": [
            {
                "level": e.level,
                "source": e.source,
                "achieved_at": moment(e.achieved_at),
                "valid_until": moment(e.valid_until),
            }
            for e in evidence.scalars()
        ],
        "apps_responsible_for": [{"app": name, "role": role} for name, role in owned.all()],
    }
    return [
        {
            "app": PLATFORM_APP,
            "table": table,
            "data_class": DataClass.PERSONAL.value,
            "rows": rows,
        }
        for table, rows in tables.items()
        if rows
    ]


async def _list_copy(session: AsyncSession, tenant: str, entry: dict[str, Any]) -> dict[str, Any]:
    """One list of the person as the copy shows it: what they did, without a subject."""
    table, ids = str(entry["table"]), _list_ids(entry)
    rows: list[dict[str, Any]]
    if table == "flow_run_starts":
        rows = await flow_requests.runs_by_id(session, tenant, ids)
    elif table == "flow_enable_requests":
        rows = await flow_requests.enable_requests_by_id(session, tenant, ids)
    elif table == erasure.APPROVER_NAMES:
        rows = await approver_names.copy_rows(session, tenant, ids)
    else:
        apps = await session.execute(
            select(PersonalApp.kind, App.name)
            .join(App, App.id == PersonalApp.app_id)
            .where(PersonalApp.tenant_id == tenant, PersonalApp.id.in_(ids))
            .order_by(PersonalApp.kind, App.name)
        )
        rows = [{"kind": kind, "app": name} for kind, name in apps.all()]
    return {
        "app": PLATFORM_APP,
        "table": table,
        "data_class": DataClass.PERSONAL.value,
        "rows": rows,
    }


async def request_erasure(
    ctx: AppContext, session: AsyncSession, actor: Actor, request_id: uuid.UUID
) -> SubjectRequest:
    """First person requests erasure of the found rows."""
    row = await _searched_request(session, actor, request_id)
    if row.status not in {"searched", "export_approved"}:
        raise conflict("invalid_state", "Erasure cannot be requested in this state.")
    row.status = "erasure_pending"
    row.erasure_requested_by = actor.sub
    row.erasure_requested_at = ctx.clock()
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.SUBJECT_ERASURE_REQUESTED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject={"request_id": str(row.id)},
    )
    return row


async def delete_rows(session: AsyncSession, schema: str, table: str, keys: Sequence[str]) -> int:
    """Delete the rows with these keys from an app-store table; rows deleted."""
    if not await _table_exists(session, schema, table):
        return 0
    store = store_table(schema, table, [])
    query = delete(store).where(_text_in(store.c[ROW_KEY_COLUMN], "keys"))
    return await _execute_delete(session, query, {"keys": list(keys)})


async def delete_all_rows(session: AsyncSession, schema: str, table: str) -> int:
    """Delete every row of an app-store table (the app is erased); rows deleted."""
    if not await _table_exists(session, schema, table):
        return 0
    return await _execute_delete(session, delete(store_table(schema, table, [])), {})


async def _execute_delete(session: AsyncSession, query: Any, params: dict[str, Any]) -> int:
    try:
        result = await session.execute(query, params)
    except DBAPIError as exc:
        if _is_permission_error(exc):
            raise _store_access_missing() from None
        raise
    return int(getattr(result, "rowcount", 0) or 0)


def _is_permission_error(exc: DBAPIError) -> bool:
    """SQLSTATE 42501 (insufficient_privilege) from the driver or its cause."""
    for candidate in (exc.orig, getattr(exc.orig, "__cause__", None)):
        code = getattr(candidate, "sqlstate", None) or getattr(candidate, "pgcode", None)
        if code == "42501":
            return True
    return False


async def approve_erasure(
    ctx: AppContext, session: AsyncSession, actor: Actor, request_id: uuid.UUID
) -> SubjectRequest:
    """Approve the erasure; rows are deleted and journaled (see :func:`approve_export`)."""
    row = await _searched_request(session, actor, request_id)
    if row.status != "erasure_pending":
        raise conflict("invalid_state", "No erasure is pending for this request.")
    flag = await _require_other_person(ctx, session, actor, row.erasure_requested_by)
    now = ctx.clock()
    executed_by = await ctx.trail.pseudonymize(session, actor.tenant, actor.sub)
    # Journal first (sicherheit §4.9): the lines survive a restore of this
    # database, so the rows stay deleted. A key that cannot be named in a
    # line refuses the whole erasure before anything is deleted.
    try:
        refs = [
            erasure.row_ref(actor.tenant, uuid.UUID(result["app_id"]), str(result["table"]), str(k))
            for result in erasable(row.results)
            for k in result["row_keys"]
        ]
        refs += [
            erasure.list_ref(actor.tenant, str(entry["table"]), row_id)
            for entry in row.own_lists
            for row_id in _list_ids(entry)
        ]
    except ValueError:
        raise conflict(
            "erasure_not_journalable", "A found row cannot be recorded in the erasure journal."
        ) from None
    # subject_ref is HMAC(erasure-hmac, sub) in every module, so the lines of
    # one person correlate across modules. A self-service request knows the
    # person's sub; a coordinator's request names the person only by sealed
    # identifiers (mail addresses, names), which are not a sub and must not be
    # guessed into one, so its lines are tied to the request instead.
    journal_sub = row.subject_sub or f"subject-request:{row.id}"
    for ref in refs:
        await erasure.record(ctx, session, ref, sub=journal_sub, reason="art17")
    deleted = 0
    covered = erasable(row.results)
    for result in covered:
        app_id = uuid.UUID(result["app_id"])
        schema = store_schema_name(app_id)
        keys = [str(k) for k in result["row_keys"]]
        deleted += await delete_rows(session, schema, str(result["table"]), keys)
        session.add(
            DeletionJournalEntry(
                tenant_id=actor.tenant,
                request_id=row.id,
                app_id=app_id,
                schema_name=schema,
                table_name=str(result["table"]),
                row_keys=keys,
                executed_by=executed_by,
                executed_at=now,
            )
        )
    # Their ids stay on the request, which is what ``reapply_journal`` reads.
    listed = await _erase_lists(ctx, session, row)
    row.status = "erased"
    row.erasure_approved_by = actor.sub
    row.completed_at = now
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.SUBJECT_ERASED,
        actor_sub=actor.sub,
        now=now,
        subject={"request_id": str(row.id)},
        data={"rows": deleted, "tables": len(covered), "list_entries": listed, **flag},
    )
    await notify_role(
        session, actor.tenant, Role.DPO_READER, "subject.erased", data={"request_id": str(row.id)}
    )
    return row


async def _erase_lists(
    ctx: AppContext, session: AsyncSession, row: SubjectRequest, *, before: datetime | None = None
) -> int:
    """Delete the list rows the search of ``row`` found, no others; rows deleted."""
    deleted = 0
    for entry in row.own_lists:
        deleted += await erasure.delete_list_rows(
            ctx,
            session,
            row.tenant_id,
            str(entry["table"]),
            _list_ids(entry),
            before=before,
        )
    return deleted


async def list_requests(session: AsyncSession, actor: Actor) -> list[SubjectRequest]:
    """Requests of the tenant, newest first (coordinators and DPO readers).

    The list holds references, states and match counts, never identifiers.
    """
    actor.require_role(Role.PRIVACY_COORDINATOR, Role.DPO_READER)
    return list(
        (
            await session.execute(
                select(SubjectRequest)
                .where(SubjectRequest.tenant_id == actor.tenant)
                .order_by(SubjectRequest.created_at.desc(), SubjectRequest.id)
                .limit(500)
            )
        ).scalars()
    )


async def approve(
    ctx: AppContext, session: AsyncSession, actor: Actor, request_id: uuid.UUID
) -> SubjectRequest:
    """Approval of whatever the request waits for (export or erasure)."""
    row = await _searched_request(session, actor, request_id)
    if row.status == "searched":
        return await approve_export(ctx, session, actor, request_id)
    if row.status == "erasure_pending":
        return await approve_erasure(ctx, session, actor, request_id)
    raise conflict("invalid_state", "Nothing is waiting for approval on this request.")


async def reject(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    request_id: uuid.UUID,
    reason: str | None,
) -> SubjectRequest:
    """Reject a pending export or erasure; nothing is read or deleted.

    Same person rule as the approval (platform four-eyes setting).
    ``reason`` is the answer to the person who asked. It stays out of the trail,
    which cannot be erased and which others read.
    """
    row = await _searched_request(session, actor, request_id)
    if row.status not in {"searched", "erasure_pending"}:
        raise conflict("invalid_state", "Nothing is waiting for a decision on this request.")
    pending_by = row.erasure_requested_by if row.status == "erasure_pending" else row.created_by
    flag = await _require_other_person(ctx, session, actor, pending_by)
    now = ctx.clock()
    row.status = "rejected"
    row.answer = _answer(reason)
    row.rejected_by = actor.sub
    row.rejected_at = now
    row.completed_at = now
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.SUBJECT_REQUEST_REJECTED,
        actor_sub=actor.sub,
        now=now,
        subject={"request_id": str(row.id)},
        data={"reason_given": row.answer is not None, **flag},
    )
    return row


def _answer(reason: str | None) -> str | None:
    return (reason or "").strip() or None


async def close_rectification(  # noqa: PLR0913 - one decision with its facts
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    request_id: uuid.UUID,
    *,
    outcome: Literal["done", "rejected"],
    reason: str | None,
) -> SubjectRequest:
    """A coordinator closes a correction; nothing is read, exported or deleted.

    The person who asked closes their own request only while the platform
    four-eyes setting is off. The correction itself is made in the app by
    whoever may change the entry. ``reason`` is the answer to the person, as in :func:`reject`.
    """
    row = await get_request(session, actor, request_id)
    if row.kind != RECTIFICATION or row.status != RECTIFICATION_OPEN:
        raise conflict("invalid_state", "No correction is waiting on this request.")
    flag = await _require_other_person(ctx, session, actor, row.created_by)
    if outcome == "rejected" and not (reason or "").strip():
        raise unprocessable("reason_required", "Give the reason for the rejection.")
    now = ctx.clock()
    row.status = _RECTIFICATION_CLOSED[outcome]
    row.answer = _answer(reason)
    row.completed_at = now
    if outcome == "rejected":
        row.rejected_by = actor.sub
        row.rejected_at = now
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=(
            TrailEventType.SUBJECT_REQUEST_REJECTED
            if outcome == "rejected"
            else TrailEventType.SUBJECT_RECTIFIED
        ),
        actor_sub=actor.sub,
        now=now,
        subject={"request_id": str(row.id)},
        data={
            "kind": RECTIFICATION,
            "outcome": outcome,
            "reason_given": row.answer is not None,
            **flag,
        },
    )
    return row


async def reapply_journal(ctx: AppContext, session: AsyncSession, actor: Actor) -> int:
    """Re-apply every journal entry of the tenant (after a backup restore).

    Personal-area erasures (``me_erasures``) name only the list entries the
    erasure removed and the person has not added again since: starring or
    opening an app again takes it out of the entry
    (:mod:`~papaia_studio_control_plane.services.personal_apps`), so a backup
    taken after that keeps the new entry through a reapply. Reapplying twice
    deletes nothing more; ``reapplied_at`` records the last run. The lists an
    approved erasure covered are named by row id on the request itself; an entry
    the person made since has another id and stays.
    """
    actor.require_role(Role.PLATFORM_ADMIN, Role.PRIVACY_COORDINATOR)
    entries = (
        (
            await session.execute(
                select(DeletionJournalEntry).where(DeletionJournalEntry.tenant_id == actor.tenant)
            )
        )
        .scalars()
        .all()
    )
    now = ctx.clock()
    deleted = 0
    for entry in entries:
        deleted += await delete_rows(
            session, entry.schema_name, entry.table_name, [str(k) for k in entry.row_keys]
        )
        entry.reapplied_at = now
    # The person's lists on the platform that an approved erasure covered (ADR-0100).
    erased = (
        await session.execute(
            select(SubjectRequest).where(
                SubjectRequest.tenant_id == actor.tenant, SubjectRequest.status == "erased"
            )
        )
    ).scalars()
    with_lists = [request for request in erased if request.own_lists]
    for request in with_lists:
        deleted += await _erase_lists(ctx, session, request, before=request.completed_at)
    # Deletions people made in the personal area (S-23): their list entries.
    personal = (
        (await session.execute(select(MeErasure).where(MeErasure.tenant_id == actor.tenant)))
        .scalars()
        .all()
    )
    for me_erasure in personal:
        if me_erasure.category == STARTED_PROCESSES:
            # What the person started since the deletion stays.
            forgotten = await session.execute(
                delete(FlowRunStart).where(
                    FlowRunStart.tenant_id == me_erasure.tenant_id,
                    FlowRunStart.sub == me_erasure.sub,
                    FlowRunStart.started_at <= me_erasure.executed_at,
                )
            )
            deleted += int(getattr(forgotten, "rowcount", 0) or 0)
            me_erasure.reapplied_at = now
            continue
        removed = await session.execute(
            delete(PersonalApp).where(
                PersonalApp.tenant_id == me_erasure.tenant_id,
                PersonalApp.sub == me_erasure.sub,
                PersonalApp.kind == ME_ERASURE_KINDS[me_erasure.category],
                PersonalApp.app_id.in_([uuid.UUID(str(a)) for a in me_erasure.app_ids]),
            )
        )
        deleted += int(getattr(removed, "rowcount", 0) or 0)
        me_erasure.reapplied_at = now
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.DELETION_JOURNAL_REAPPLIED,
        actor_sub=actor.sub,
        now=now,
        data={"entries": len(entries) + len(with_lists) + len(personal), "rows": deleted},
    )
    return deleted
