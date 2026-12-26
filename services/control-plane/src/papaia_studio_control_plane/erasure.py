"""Studio's erasure journal, its replay after a restore and the start check.

sicherheit §4.9 (RE-06, RE-65; STU-37-A3, PLT-66): every deletion of an app or
of app data writes one line through the kit writer
(:class:`papaia_kit.erasure.ErasureJournal`) to
``<backup target>/erasure-journal/papaia-studio.jsonl`` before it commits, with a
local copy in the volume ``papaia-erasure`` that no backup holds. A line names
the object and ``subject_ref = HMAC-SHA256(erasure-hmac, sub)``, never content.
The database keeps the highest ``seq`` it applied (``erasure_applied``) in the
transaction of the deletion; the process raises the value it knows only after
that transaction committed.

Edge case, accepted: a line is written before its deletion commits. If that
deletion rolls back (the request failed and the person saw it fail), the line
stays. With concurrent deletions a later line may commit first and lift the
stored seq above it, so the failed line is not applied on this database; after
a restore of an older backup it is applied, which deletes what the person had
asked to delete. Both outcomes fail safe.

A restored database is older than the journal. Studio never replays on its
own: ``papaia-ctl restore`` and ``rollback`` run the module action
``erasure-replay`` (:func:`erasure_replay_command`) before any Studio service
starts, and the core start gate asks over ``POST /internal/lifecycle``
(:meth:`ErasureState.handle_lifecycle`). Until the database has caught up, the
start check (:class:`papaia_kit.erasure.StartGate`) keeps the control plane
from serving requests and from running jobs.

Object references (anything else is refused, on writing and on replaying):

======================================  =========  ===================================
``object_ref``                          ``kind``   applied again as
======================================  =========  ===================================
``app:<tenant>:<app uuid>``             ``erase``  every row of the app's store, then
                                                   the app with everything that hangs
                                                   on it in the control plane
``row:<tenant>:<app hex>:<table>:<id>`` ``erase``  the row of the app store (Art. 17)
``list:<tenant>:<table>:<uuid>``        ``erase``  the row of a list the platform keeps
                                                   for the person (:data:`OWN_LISTS`); for
                                                   :data:`APPROVER_NAMES` the name of the
                                                   person is replaced by the pseudonym
======================================  =========  ===================================
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sys
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

from papaia_kit.correlation import accept_correlation_id
from papaia_kit.erasure import (
    STATE_EPOCH_BEHIND_MESSAGE,
    ErasureJournal,
    ErasureKey,
    JournalEntry,
    JournalError,
    Kind,
    LifecycleHandler,
    LifecycleResponse,
    ReplayResult,
    ReplayTrigger,
    StartGate,
    StateEpochCheck,
    read_journal,
    replay,
)
from papaia_kit.erasure._audit import audit_submission, replay_detail
from papaia_kit.erasure._entry import format_at
from sqlalchemy import delete, event, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from papaia_studio_control_plane.errors import ProblemError
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import (
    App,
    ErasureApplied,
    FlowEnableRequest,
    FlowRunStart,
    PersonalApp,
    Preview,
    Release,
)
from papaia_studio_control_plane.settings import Settings

if TYPE_CHECKING:
    from papaia_studio_control_plane.context import AppContext

__all__ = [
    "APPROVER_NAMES",
    "AUDIT_LOGGER",
    "MODULE",
    "NO_TARGET",
    "OWN_LISTS",
    "STATE_EPOCH_BEHIND_MESSAGE",
    "ErasureState",
    "ForeignReferenceError",
    "Ref",
    "after_commit",
    "app_ref",
    "delete_list_rows",
    "erase_app_data",
    "erasure_replay_command",
    "journal_from_settings",
    "list_ref",
    "parse_ref",
    "read_applied_seq",
    "record",
    "row_ref",
]

MODULE = "papaia-studio"
#: The audit writer of the kit's ``papaia.audit/1`` submissions (``<source>/<component>``).
WRITER = "papaia-studio/control-plane"
#: Structured log of the ``papaia.audit/1`` submissions of the journal: one JSON
#: object per line, references and counts only.
AUDIT_LOGGER = "papaia_studio.audit"

#: Value of ``PAPAIA_ERASURE_TARGET`` with which the core says that no backup
#: target holds a journal (its profile ``lifecycle`` is off).
NO_TARGET = "none"
LocalCopy = Literal["complete", "behind", "missing"]

LOG = logging.getLogger("papaia_studio.erasure")
AUDIT_LOG = logging.getLogger(AUDIT_LOGGER)

_TENANT = r"[a-z0-9][a-z0-9-]{0,62}"
_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_APP = re.compile(rf"app:({_TENANT}):({_UUID})")
# Table names follow the manifest (lower case); row keys are the store's ``id``.
_TABLE = r"[a-z_][a-z0-9_]{0,62}"
_ROW_KEY = r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}"
_ROW = re.compile(rf"row:({_TENANT}):([0-9a-f]{{32}}):({_TABLE}):({_ROW_KEY})")

#: The lists the platform keeps for a person outside the app stores (ADR-0100): which
#: Flow processes they started and asked for, and their favourites and recent apps.
#: Closed: a line that names any other table is refused.
OWN_LISTS: Final[Mapping[str, type[FlowRunStart | FlowEnableRequest | PersonalApp]]] = {
    "flow_run_starts": FlowRunStart,
    "flow_enable_requests": FlowEnableRequest,
    "personal_apps": PersonalApp,
}
#: The person's name among those who may approve: in the approval rules, versions and
#: reviews (ADR-0109). Its "row" is the principal record; erasing replaces the name and
#: the account id by a pseudonym and deletes nothing.
APPROVER_NAMES: Final = "approver_names"
_LIST = re.compile(rf"list:({_TENANT}):({'|'.join((*OWN_LISTS, APPROVER_NAMES))}):({_UUID})")


class ForeignReferenceError(ValueError):
    """An object reference or kind that Studio does not write."""


@dataclass(frozen=True)
class Ref:
    """A parsed object reference of Studio.

    ``app_id`` is set for ``app`` and ``row``, ``table`` and ``key`` for ``row`` and ``list``.
    """

    what: Literal["app", "row", "list"]
    tenant: str
    app_id: uuid.UUID | None = None
    table: str | None = None
    key: str | None = None


def parse_ref(kind: Kind | str, object_ref: str) -> Ref:
    """The reference as Studio wrote it; refuses everything else."""
    if str(kind) != Kind.ERASE.value:
        raise ForeignReferenceError("Studio journals deletions as erase only")
    if match := _APP.fullmatch(object_ref):
        return Ref("app", match.group(1), uuid.UUID(match.group(2)))
    if match := _ROW.fullmatch(object_ref):
        return Ref(
            "row", match.group(1), uuid.UUID(hex=match.group(2)), match.group(3), match.group(4)
        )
    if match := _LIST.fullmatch(object_ref):
        return Ref("list", match.group(1), None, match.group(2), match.group(3))
    raise ForeignReferenceError("not an object reference of Studio")


def app_ref(tenant: str, app_id: uuid.UUID) -> str:
    ref = f"app:{tenant}:{uuid.UUID(str(app_id))}"
    parse_ref(Kind.ERASE, ref)
    return ref


def row_ref(tenant: str, app_id: uuid.UUID, table: str, key: str) -> str:
    ref = f"row:{tenant}:{uuid.UUID(str(app_id)).hex}:{table}:{key}"
    parse_ref(Kind.ERASE, ref)
    return ref


def list_ref(tenant: str, table: str, row_id: uuid.UUID) -> str:
    ref = f"list:{tenant}:{table}:{uuid.UUID(str(row_id))}"
    parse_ref(Kind.ERASE, ref)
    return ref


def journal_from_settings(settings: Settings) -> ErasureJournal | None:
    """The journal of the control plane; ``None`` without the journal settings."""
    if (
        settings.erasure_key_file is None
        or settings.erasure_target_dir is None
        or settings.erasure_local_dir is None
    ):
        return None
    return ErasureJournal(
        MODULE,
        key=ErasureKey.from_file(settings.erasure_key_file),
        target_dir=Path(settings.erasure_target_dir),
        local_dir=Path(settings.erasure_local_dir),
        audit=_audit,
        writer=WRITER,
        mirror_dir=settings.erasure_mirror_dir,
    )


# -- the applied seq ----------------------------------------------------------------------------


async def read_applied_seq(session: AsyncSession) -> int:
    seq = (
        await session.execute(select(ErasureApplied.seq).where(ErasureApplied.module == MODULE))
    ).scalar_one_or_none()
    return int(seq or 0)


async def _store_applied_seq(session: AsyncSession, seq: int, now: datetime) -> None:
    """The applied ``seq`` only rises (two deletions may commit in either order)."""
    statement = insert(ErasureApplied).values(module=MODULE, seq=seq, applied_at=now)
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[ErasureApplied.module],
            set_={
                "seq": text("greatest(erasure_applied.seq, excluded.seq)"),
                "applied_at": statement.excluded.applied_at,
            },
        )
    )


# -- writing ------------------------------------------------------------------------------------


def _audit(submission: Mapping[str, object]) -> None:
    AUDIT_LOG.info(json.dumps(submission, separators=(",", ":"), sort_keys=True))


async def record(
    ctx: AppContext, session: AsyncSession, object_ref: str, *, sub: str, reason: str
) -> int | None:
    """One journal line before the deletion commits; ``None`` without a journal.

    The line's ``seq`` becomes the applied seq in the caller's transaction. A
    journal whose local copy cannot be written refuses the line, and the
    caller must not delete: the request ends with 503 and nothing changes.
    """
    parse_ref(Kind.ERASE, object_ref)
    state = ctx.erasure
    if state is None:
        return None
    try:
        entry = await asyncio.to_thread(
            state.journal.record, Kind.ERASE, object_ref=object_ref, sub=sub, reason=reason
        )
    except JournalError:
        LOG.exception("erasure journal not writable; deletion refused")
        raise ProblemError(
            503,
            "erasure_journal_unavailable",
            "The deletion cannot be recorded right now; nothing was deleted. Try again later.",
        ) from None
    await _store_applied_seq(session, entry.seq, ctx.clock())
    seq = entry.seq
    # The process learns the seq only once the deletion is in the database: a
    # rollback (for example 503 store_access_missing) leaves it where it was.
    after_commit(session, lambda: state.raise_applied(seq))
    return seq


# -- after the commit ---------------------------------------------------------------------------

_AFTER_COMMIT = "papaia_studio.after_commit"


def after_commit(session: AsyncSession, action: Callable[[], None]) -> None:
    """Run ``action`` once the session's transaction has committed, never after a rollback.

    Used for what the database cannot roll back: the seq the process knows and
    files on the volumes. A failing action is logged; the commit stands.
    """
    sync = session.sync_session
    pending: list[Callable[[], None]] | None = sync.info.get(_AFTER_COMMIT)
    if pending is None:
        pending = []
        sync.info[_AFTER_COMMIT] = pending
        event.listen(sync, "after_commit", _run_pending)
        event.listen(sync, "after_rollback", _drop_pending)
    pending.append(action)


def _run_pending(sync: Session) -> None:
    pending: list[Callable[[], None]] = sync.info.get(_AFTER_COMMIT, [])
    actions = list(pending)
    pending.clear()
    for action in actions:
        try:
            action()
        except Exception:
            LOG.exception("action after the commit of a deletion failed")


def _drop_pending(sync: Session) -> None:
    sync.info.get(_AFTER_COMMIT, []).clear()


# -- deleting -----------------------------------------------------------------------------------


async def _store_tables(session: AsyncSession, schema: str) -> list[str]:
    """Tables of an app store, from the system catalog.

    The catalog is readable without privileges on the schema, so a missing
    grant surfaces as a refused delete (503) instead of an empty store.
    """
    rows = await session.execute(
        text(
            "SELECT c.relname FROM pg_catalog.pg_class c"
            " JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace"
            " WHERE n.nspname = :schema AND c.relkind IN ('r', 'p') ORDER BY c.relname"
        ),
        {"schema": schema},
    )
    return [str(name) for name in rows.scalars()]


async def _delete_store(session: AsyncSession, app_id: uuid.UUID) -> int:
    """Every row of every table of the app's store (the gateway owns the schema)."""
    from papaia_studio_control_plane.services.subjects import (  # noqa: PLC0415 - cycle
        delete_all_rows,
        store_schema_name,
    )

    schema = store_schema_name(app_id)
    deleted = 0
    for table in await _store_tables(session, schema):
        deleted += await delete_all_rows(session, schema, table)
    return deleted


async def _bundle_digests(
    session: AsyncSession,
    tenant: str,
    digests: set[str] | None = None,
    app_id: uuid.UUID | None = None,
) -> set[str]:
    """Bundle digests of releases and previews, of one app or among ``digests``."""
    found: set[str] = set()
    for model in (Release, Preview):
        query = select(model.digest).where(model.tenant_id == tenant)
        if app_id is not None:
            query = query.where(model.app_id == app_id)
        if digests is not None:
            query = query.where(model.digest.in_(sorted(digests)))
        found.update(str(d) for d in (await session.execute(query)).scalars())
    return found


async def erase_app_data(
    ctx: AppContext, session: AsyncSession, tenant: str, app_id: uuid.UUID
) -> tuple[int, int]:
    """Delete the app's store rows and the app; ``(rows, apps)`` deleted. Idempotent.

    Once the transaction commits, the app's version history (git volume) and
    every release or preview bundle no other app still uses (bundle volume;
    bundles are stored by content) are removed too, so no later backup holds
    them. A rollback keeps them. Files left behind by a crash between the
    commit and the removal stay until the line is applied again after a
    restore.
    """
    from papaia_studio_control_plane.services import provenance  # noqa: PLC0415 - cycle

    await provenance.keep_origins(ctx, session, tenant, app_id)
    digests = await _bundle_digests(session, tenant, app_id=app_id)
    rows = await _delete_store(session, app_id)
    result = await session.execute(delete(App).where(App.tenant_id == tenant, App.id == app_id))
    # The app's releases and previews went with it (ON DELETE CASCADE).
    doomed = digests - await _bundle_digests(session, tenant, digests=digests) if digests else set()
    after_commit(session, lambda: _remove_app_files(ctx, tenant, app_id, doomed))
    return rows, int(getattr(result, "rowcount", 0) or 0)


def _remove_app_files(ctx: AppContext, tenant: str, app_id: uuid.UUID, digests: set[str]) -> None:
    """The app's repository and its unshared bundles; logs ids and counts only."""
    removed = 0
    try:
        ctx.git.remove(tenant, str(app_id))
        for digest in sorted(digests):
            removed += int(ctx.bundles.remove(tenant, digest))
    except OSError:
        LOG.exception("files of erased app %s not removed", app_id)
        return
    LOG.info("files of erased app %s removed (%d bundles)", app_id, removed)


async def delete_list_rows(  # noqa: PLR0913 - what to delete, and up to when
    ctx: AppContext,
    session: AsyncSession,
    tenant: str,
    table: str,
    ids: Sequence[uuid.UUID],
    *,
    before: datetime | None = None,
) -> int:
    """Delete these rows of one of :data:`OWN_LISTS`; rows deleted. Idempotent.

    For :data:`APPROVER_NAMES` the names of these people are replaced; ``before``
    then spares what was written after the erasure that is applied again.
    """
    if table == APPROVER_NAMES:
        from papaia_studio_control_plane.services import approver_names  # noqa: PLC0415 - cycle

        return await approver_names.erase(ctx, session, tenant, ids, before=before)
    model = OWN_LISTS[table]
    result = await session.execute(
        delete(model).where(model.tenant_id == tenant, model.id.in_(ids))
    )
    return int(getattr(result, "rowcount", 0) or 0)


async def _apply(
    ctx: AppContext, session: AsyncSession, entry: JournalEntry
) -> tuple[str, int, int]:
    """Apply one line again; ``(tenant, rows, apps)``."""
    from papaia_studio_control_plane.services.subjects import (  # noqa: PLC0415 - cycle
        delete_rows,
        store_schema_name,
    )

    ref = parse_ref(entry.kind, entry.object_ref)
    if ref.what == "list":
        assert ref.table is not None and ref.key is not None  # noqa: S101 - set for lists
        rows = await delete_list_rows(ctx, session, ref.tenant, ref.table, [uuid.UUID(ref.key)])
        return ref.tenant, rows, 0
    assert ref.app_id is not None  # noqa: S101 - set for apps and rows
    if ref.what == "app":
        rows, apps = await erase_app_data(ctx, session, ref.tenant, ref.app_id)
        return ref.tenant, rows, apps
    assert ref.table is not None and ref.key is not None  # noqa: S101 - set for rows
    rows = await delete_rows(session, store_schema_name(ref.app_id), ref.table, [ref.key])
    return ref.tenant, rows, 0


@dataclass
class _Summary:
    """What a replay applied, per tenant, for the governance trail."""

    tenants: dict[str, dict[str, int]] = field(default_factory=dict)

    def add(self, tenant: str, rows: int, apps: int) -> None:
        counts = self.tenants.setdefault(tenant, {"entries": 0, "rows": 0, "apps": 0})
        counts["entries"] += 1
        counts["rows"] += rows
        counts["apps"] += apps


async def _apply_entry(ctx: AppContext, entry: JournalEntry, summary: _Summary) -> None:
    """One line in its own transaction, together with the applied seq."""
    async with ctx.db.session() as session:
        tenant, rows, apps = await _apply(ctx, session, entry)
        await _store_applied_seq(session, entry.seq, ctx.clock())
    summary.add(tenant, rows, apps)
    if ctx.erasure is not None:
        ctx.erasure.raise_applied(entry.seq)


async def _write_summary(ctx: AppContext, summary: _Summary) -> None:
    """Spur (STU-37-A3): "Löschungen nach Wiederherstellung erneut angewendet"."""
    for tenant, counts in sorted(summary.tenants.items()):
        async with ctx.db.session() as session:
            await ctx.trail.append(
                session,
                tenant=tenant,
                event_type=TrailEventType.DELETION_JOURNAL_REAPPLIED,
                actor_sub=None,
                now=ctx.clock(),
                data=dict(counts),
            )


def _bridge[T](loop: asyncio.AbstractEventLoop, make: Callable[[], Awaitable[T]]) -> T:
    """Run a coroutine of the event loop from a worker thread (the kit calls back synchronously)."""

    async def run() -> T:
        return await make()

    return asyncio.run_coroutine_threadsafe(run(), loop).result()


# -- the module action of the core --------------------------------------------------------------


def _local_copy(entries: Sequence[JournalEntry], applied: int) -> LocalCopy:
    """What the copy can vouch for: its last line is not older than the restored database."""
    if not entries:
        return "missing"
    return "complete" if max(entry.seq for entry in entries) >= applied else "behind"


async def erasure_replay_command(
    ctx: AppContext,
    *,
    trigger: str,
    correlation_id: str | None = None,
    target: str | None = None,
) -> int:
    """``papaia-studio-control-plane erasure-replay``: exit code for ``papaia-ctl restore``.

    0: every line after the applied seq is applied again (or none was due).
    1: the journal could not be read in full (target unreachable, damaged,
    gap) or a line could not be applied; nothing is half done per line, and
    the core keeps Studio down and runs the action again on the next start.
    2: wrong call (no journal configured, unknown trigger).

    ``target`` is ``PAPAIA_ERASURE_TARGET``. With :data:`NO_TARGET` the core
    has made sure that no target ever held a journal of Studio; the module's
    own copy is applied instead, and the ``erasure_replayed`` row on standard
    output says what that copy was worth (``detail.local_copy``): ``complete``,
    ``behind`` (it ends before the restored database) or ``missing``. All three
    end with 0; the core warns the operator about the last two. A copy that is
    damaged or cannot be read still ends with 1.
    """
    cid = accept_correlation_id(correlation_id)
    journal = ctx.erasure.journal if ctx.erasure is not None else None
    if journal is None:
        LOG.error("erasure-replay needs the erasure journal settings")
        return 2
    try:
        replay_trigger = ReplayTrigger(trigger)
    except ValueError:
        LOG.error("erasure-replay: unknown trigger")
        return 2
    summary = _Summary()
    count: int | None = None
    copy: LocalCopy | None = None
    try:
        entries: Sequence[JournalEntry]
        if target == NO_TARGET:
            local_dir = ctx.settings.erasure_local_dir
            assert local_dir is not None  # noqa: S101 - set with the journal
            entries = await asyncio.to_thread(read_journal, MODULE, [local_dir])
        else:
            read = await asyncio.to_thread(journal.entries)
            if read.provisional:
                LOG.error(
                    "erasure-replay: the backup target is not reachable (%s)", read.unavailable
                )
                raise JournalError("target unavailable")
            entries = read.entries
        async with ctx.db.session() as session:
            applied = await read_applied_seq(session)
        if target == NO_TARGET:
            copy = _local_copy(entries, applied)
        loop = asyncio.get_running_loop()
        result = await asyncio.to_thread(
            replay,
            entries,
            applied_seq=applied,
            handler=lambda entry: _bridge(loop, lambda: _apply_entry(ctx, entry, summary)),
            trigger=replay_trigger,
        )
        count = result.applied
        if copy is None:  # the mark speaks of the target, which nobody read here
            await asyncio.to_thread(journal.acknowledge_renumbering)
        await _write_summary(ctx, summary)
    except Exception:
        LOG.exception("erasure-replay failed; Studio stays down")
        _audit(_replay_submission(ctx, cid, "error", count, "PK-CONFLICT-001"))
        return 1
    if copy is None:
        _audit(_replay_submission(ctx, cid, "allowed", count, None))
    else:
        row = _local_copy_submission(ctx, cid, result, copy)
        _audit(row)
        # The core reads the row as one JSON line; the log wraps it in a record.
        sys.stdout.write(json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n")
        sys.stdout.flush()
        if copy != "complete":
            LOG.warning("erasure-replay: the local copy of the journal is %s", copy)
    LOG.info("erasure-replay (%s): %s lines applied again", replay_trigger.value, count)
    return 0


def _local_copy_submission(
    ctx: AppContext, cid: str, result: ReplayResult, copy: LocalCopy
) -> dict[str, object]:
    return audit_submission(
        event="erasure_replayed",
        result="allowed",
        writer=WRITER,
        correlation_id=cid,
        module=MODULE,
        time=format_at(ctx.clock()),
        detail={**replay_detail(result), "source": "local_copy", "local_copy": copy},
    )


def _replay_submission(
    ctx: AppContext,
    cid: str,
    result: Literal["allowed", "error"],
    count: int | None,
    error_code: str | None,
) -> dict[str, object]:
    return audit_submission(
        event="erasure_replayed",
        result=result,
        writer=WRITER,
        correlation_id=cid,
        module=MODULE,
        time=format_at(ctx.clock()),
        error_code=error_code,
        count=count,
    )


# -- start check and the core start gate --------------------------------------------------------


class ErasureState:
    """The journal, the applied seq the process knows and the kit's start check.

    The kit calls the applied seq synchronously; the process keeps the value
    it last read from the database (:meth:`check` reads it again) and raises
    it with every line it writes or applies. An unreadable database leaves it
    unknown, which is never ready.
    """

    def __init__(self, journal: ErasureJournal) -> None:
        self.journal = journal
        self._applied: int | None = None
        self.gate = StartGate(journal, self._applied_seq, audit=_audit, writer=WRITER)

    def _applied_seq(self) -> int:
        if self._applied is None:
            raise LookupError("applied seq not read yet")
        return self._applied

    def raise_applied(self, seq: int) -> None:
        self._applied = max(seq, self._applied or 0)

    @property
    def ready(self) -> bool:
        return self.gate.ready

    async def _load(self, ctx: AppContext) -> None:
        try:
            async with ctx.db.session() as session:
                self._applied = await read_applied_seq(session)
        except Exception:
            LOG.exception("applied seq of the erasure journal not readable")
            self._applied = None

    async def check(self, ctx: AppContext) -> StateEpochCheck:
        """Compare database and journal (start, and again when the kit asks)."""
        await self._load(ctx)
        result = await asyncio.to_thread(self.gate.check)
        if result.message:
            LOG.error("%s (module %s, state %s)", result.message, MODULE, result.state.value)
        return result

    async def check_if_due(self, ctx: AppContext) -> None:
        last = self.gate.last
        if last is None or last.recheck_after is not None:
            await self._load(ctx)
            result = await asyncio.to_thread(self.gate.check_if_due)
            if result is not None and result.message:
                LOG.error("%s (module %s)", result.message, MODULE)

    async def handle_lifecycle(
        self, ctx: AppContext, body: bytes, *, caller: str | None, correlation_id: str | None
    ) -> LifecycleResponse:
        """``POST /internal/lifecycle``: ``erasure-replay`` or ``post-restore`` for the core."""
        loop = asyncio.get_running_loop()
        summary = _Summary()
        await self._load(ctx)
        handler = LifecycleHandler(
            journal=self.journal,
            gate=self.gate,
            applied_seq=self._applied_seq,
            apply_entry=lambda entry: _bridge(loop, lambda: _apply_entry(ctx, entry, summary)),
            audit=_audit,
            writer=WRITER,
            # Studio holds no delegations and no other state a restore must reset.
            post_restore=None,
            allowed_callers=ctx.settings.lifecycle_callers,
        )
        response = await asyncio.to_thread(
            handler.handle, body, caller=caller, correlation_id=correlation_id
        )
        if summary.tenants:
            await _write_summary(ctx, summary)
        return response
