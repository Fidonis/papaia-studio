"""Data subject requests: search, export and erasure (GDPR Art. 15/17).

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
by exact text equality; tables that do not exist yet are skipped. The gateway
owns the schemas and grants the control plane's database role ``USAGE`` and
``SELECT, DELETE`` on them (``PAPAIA_STUDIO_STORE_ERASURE_ROLE``).
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import (
    ColumnElement,
    Text,
    any_,
    bindparam,
    cast,
    delete,
    func,
    literal_column,
    null,
    or_,
    quoted_name,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import TableClause, column
from sqlalchemy.sql import table as table_clause

from papaia_studio_control_plane import erasure
from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import (
    ProblemError,
    conflict,
    not_found,
    unprocessable,
)
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import (
    App,
    DeletionJournalEntry,
    MeErasure,
    PersonalApp,
    Release,
    SubjectRequest,
)
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import four_eyes
from papaia_studio_control_plane.services.catalog import load_catalog
from papaia_studio_control_plane.services.notifications import notify_role
from papaia_studio_control_plane.services.principals import identity_links
from papaia_studio_core.classes import DataClass, parse_data_class
from papaia_studio_core.manifest import manifest_from_mapping
from papaia_studio_core.scopes import Scope

__all__ = [
    "LABEL_CLASS_COLUMN",
    "LABEL_READERS_COLUMN",
    "ME_ERASURE_KINDS",
    "ROW_KEY_COLUMN",
    "approve",
    "approve_erasure",
    "approve_export",
    "delete_all_rows",
    "delete_rows",
    "export_rows",
    "list_requests",
    "reapply_journal",
    "reject",
    "request_erasure",
    "search",
    "store_schema_name",
]

#: Primary key of every app-store table, as created by the gateway's store
#: (``papaia_studio_gateway.store``: ``id uuid PRIMARY KEY``).
ROW_KEY_COLUMN = "id"
#: System columns of the information-flow labels, exactly as the gateway's
#: store writes them (ADR-0020: ``_label``, ``_readers``).
LABEL_CLASS_COLUMN = "_label"
LABEL_READERS_COLUMN = "_readers"
#: Platform columns removed from an Art. 15 copy: the labels, the tenant and
#: the writer's pseudonym (which may be another person's).
_SYSTEM_COLUMNS = frozenset(
    {LABEL_CLASS_COLUMN, LABEL_READERS_COLUMN, "_tenant", "_created_by", "_owner_sub"}
)
_IDENT = re.compile(r"[a-z_][a-z0-9_]{0,62}")
_PURPOSE = "subject-identifiers"
#: Sealing purpose of subject identifiers (shared with the self-service route).
PURPOSE = _PURPOSE
#: Category of a personal-area deletion (``MeErasure.category``) -> list kind it removes.
ME_ERASURE_KINDS = {"favourites": "favourite", "recent_apps": "recent"}
MAX_ROWS_PER_TABLE = 10_000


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


def _store_table(schema: str, name: str, columns: Sequence[str]) -> TableClause:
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
    """Personal and principal columns per app table, over *every* release.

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
            if found:
                key = (app.id, table.name)
                columns.setdefault(key, set()).update(found)
                cls = catalog.class_of(Scope.store(table.name), manifest)
                classes[key] = max(classes.get(key, DataClass.PUBLIC), cls)
    return [
        (apps[app_id], store_schema_name(app_id), table, sorted(names), classes[(app_id, table)])
        for (app_id, table), names in columns.items()
    ]


async def _existing_columns(session: AsyncSession, schema: str, table: str) -> set[str] | None:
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
    return await _existing_columns(session, schema, table) is not None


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
    *,
    labelled: bool,
) -> list[tuple[str, str | None]]:
    """Row keys of matching rows, with the stored label class when the table has one."""
    store = _store_table(schema, table, [*columns, *([LABEL_CLASS_COLUMN] if labelled else [])])
    label = _as_text(store.c[LABEL_CLASS_COLUMN]) if labelled else null()
    query = (
        select(_as_text(store.c[ROW_KEY_COLUMN]), label)
        .where(or_(*(_text_in(store.c[c], "ids") for c in columns)))
        .limit(MAX_ROWS_PER_TABLE)
    )
    return [
        (str(key), None if cls is None else str(cls))
        for key, cls in (await session.execute(query, {"ids": identifiers})).all()
    ]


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
    session: AsyncSession, tenant: str, identifiers: list[str]
) -> list[dict[str, Any]]:
    """Rows in all app stores that mention one of ``identifiers`` (keys and classes only)."""
    results: list[dict[str, Any]] = []
    for app, schema, table, wanted, table_class in await _searchable_tables(session, tenant):
        existing = await _existing_columns(session, schema, table)
        columns = [c for c in wanted if existing is not None and c in existing]
        if not columns or existing is None:
            continue
        try:
            found = await _find(
                session,
                schema,
                table,
                columns,
                identifiers,
                labelled=LABEL_CLASS_COLUMN in existing,
            )
        except DBAPIError as exc:
            if _is_permission_error(exc):
                raise _store_access_missing() from None
            raise
        if found:
            results.append(
                {
                    "app_id": str(app.id),
                    "app": app.slug,
                    "table": table,
                    "row_keys": [key for key, _ in found],
                    "data_class": _max_label([cls for _, cls in found], table_class).value,
                }
            )
    return results


async def search(  # noqa: PLR0913 - request facts
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    reference: str,
    identifiers: list[str],
    kind: str = "access",
) -> SubjectRequest:
    """Open a request and search all app stores.

    ``kind`` ``erasure`` opens an Art. 17 request: the search result is
    immediately the erasure request of the coordinator who opened it, so a
    second coordinator approves exactly what was found.
    """
    actor.require_role(Role.PRIVACY_COORDINATOR)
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
    results = await scan_stores(session, actor.tenant, clean)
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
    row = await get_request(session, actor, request_id)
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
    """Rows of an approved request, per app and table (Art. 15 copy)."""
    row = await get_request(session, actor, request_id)
    if row.status != "export_approved":
        raise conflict("export_not_approved", "The export needs an approval first.")
    output: list[dict[str, Any]] = []
    for result in row.results:
        schema = store_schema_name(uuid.UUID(result["app_id"]))
        table = str(result["table"])
        if not await _table_exists(session, schema, table):
            continue
        store = _store_table(schema, table, []).alias("t")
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
        clean_rows = [
            {k: v for k, v in json.loads(r).items() if k not in _SYSTEM_COLUMNS} for r in rows
        ]
        output.append(
            {
                "app": result["app"],
                "table": table,
                "data_class": result.get("data_class"),
                "rows": clean_rows,
            }
        )
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.SUBJECT_EXPORTED,
        actor_sub=actor.sub,
        now=ctx.clock(),
        subject={"request_id": str(row.id)},
    )
    return output


async def request_erasure(
    ctx: AppContext, session: AsyncSession, actor: Actor, request_id: uuid.UUID
) -> SubjectRequest:
    """First person requests erasure of the found rows."""
    row = await get_request(session, actor, request_id)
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
    store = _store_table(schema, table, [])
    query = delete(store).where(_text_in(store.c[ROW_KEY_COLUMN], "keys"))
    return await _execute_delete(session, query, {"keys": list(keys)})


async def delete_all_rows(session: AsyncSession, schema: str, table: str) -> int:
    """Delete every row of an app-store table (the app is erased); rows deleted."""
    if not await _table_exists(session, schema, table):
        return 0
    return await _execute_delete(session, delete(_store_table(schema, table, [])), {})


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
    row = await get_request(session, actor, request_id)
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
            for result in row.results
            for k in result["row_keys"]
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
    for result in row.results:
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
        data={"rows": deleted, "tables": len(row.results), **flag},
    )
    await notify_role(
        session, actor.tenant, Role.DPO_READER, "subject.erased", data={"request_id": str(row.id)}
    )
    return row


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
    row = await get_request(session, actor, request_id)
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
    """
    row = await get_request(session, actor, request_id)
    if row.status not in {"searched", "erasure_pending"}:
        raise conflict("invalid_state", "Nothing is waiting for a decision on this request.")
    pending_by = row.erasure_requested_by if row.status == "erasure_pending" else row.created_by
    flag = await _require_other_person(ctx, session, actor, pending_by)
    now = ctx.clock()
    row.status = "rejected"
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
        data={"reason": reason, **flag},
    )
    return row


async def reapply_journal(ctx: AppContext, session: AsyncSession, actor: Actor) -> int:
    """Re-apply every journal entry of the tenant (after a backup restore).

    Personal-area erasures (``me_erasures``) name only the list entries the
    erasure removed and the person has not added again since: starring or
    opening an app again takes it out of the entry
    (:mod:`~papaia_studio_control_plane.services.personal_apps`), so a backup
    taken after that keeps the new entry through a reapply. Reapplying twice
    deletes nothing more; ``reapplied_at`` records the last run.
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
    # Deletions people made in the personal area (S-23): their list entries.
    personal = (
        (await session.execute(select(MeErasure).where(MeErasure.tenant_id == actor.tenant)))
        .scalars()
        .all()
    )
    for me_erasure in personal:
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
        data={"entries": len(entries) + len(personal), "rows": deleted},
    )
    return deleted
