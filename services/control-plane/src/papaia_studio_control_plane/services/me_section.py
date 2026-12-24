"""Studio's settings, data and deletions for the personal area (S-23, contract version 2).

Rules of the contract this module keeps (D-08, kit ``contract/me-contract.md``):

* **ETag per group.** ``apps`` counts every change (``"apps-<n>"``); the works
  council group is a digest of its values, because the console changes them
  too. A write needs ``If-Match`` with the current ETag (``428``/``412``).
  The comparison and the write run under one lock per person and group, and
  the ``apps`` update only applies to the version the ETag named, so two
  writes against the same ETag never both succeed (one answers ``412``).
* **Idempotency.** Every write carries ``Idempotency-Key`` (a UUID). The first
  successful answer is kept per person and key (``idempotency_records``, key
  prefix ``me:``, kept as long as the platform keeps keys, at least 24 hours);
  a repeat with the same request answers it again and changes nothing, the
  same key with another request answers ``409 conflict``.
* **Fresh sign-in.** The export and every deletion the person makes need a
  sign-in at most :data:`FRESH_MAX_AGE` seconds old (``403 step_up_required``).
* **Audit.** Every write appends one trail event with the group and the
  changed keys or the category and the number deleted, the operation id and
  the correlation id; never a value.
* **Journal.** A deletion is recorded with its receipt and the list entries
  it removed (``me_erasures``), so it is applied again after a restore. For
  started processes it names none: the time of the deletion says which are gone.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final, Literal

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.db import advisory_xact_lock
from papaia_studio_control_plane.errors import ProblemError
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import (
    IdempotencyRecord,
    MeErasure,
    MePreference,
    PersonalApp,
)
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import flow_requests, personal_apps
from papaia_studio_control_plane.services import works_council_digest as digest
from papaia_studio_control_plane.services.me_declaration import DECLARATION
from papaia_studio_control_plane.services.subjects import ME_ERASURE_KINDS

__all__ = [
    "FRESH_MAX_AGE",
    "GroupState",
    "MeError",
    "Stored",
    "checked_key",
    "erase_list",
    "erase_started_processes",
    "group_spec",
    "new_operation_id",
    "read_groups",
    "recall",
    "remember",
    "stored_digest_choice",
    "request_digest",
    "require_fresh_sign_in",
    "validate_settings",
    "write_group",
]

#: Longest age of the sign-in for the export and for deletions (contract, seconds).
FRESH_MAX_AGE: Final = 300
_KEY_PREFIX: Final = "me:"
_IDEMPOTENCY_KEY: Final = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_DIGEST_GROUP: Final = "works_council_digest"
_DIGEST_READERS: Final = (Role.WORKS_COUNCIL, Role.WORKS_COUNCIL_READER)


class MeError(Exception):
    """A contract error: ``status``, ``code`` and the members the contract allows."""

    def __init__(self, status: int, code: str, **extra: Any) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.extra = extra

    def body(self) -> dict[str, Any]:
        """The ``application/problem+json`` body (kit schema ``$defs/error``)."""
        return {"status": self.status, "code": self.code, **self.extra}


@dataclass(frozen=True, slots=True)
class GroupState:
    """What the person sees of one settings group."""

    etag: str
    values: dict[str, Any]


@dataclass(frozen=True, slots=True)
class Stored:
    """The first answer to a write, replayed for a repeat with the same key."""

    status: int
    body: dict[str, Any] = field(default_factory=dict)


def group_spec(group_id: str) -> Mapping[str, Any] | None:
    """The declared group ``group_id`` or ``None``."""
    for group in DECLARATION["groups"]:
        if group["id"] == group_id:
            return dict(group)
    return None


def new_operation_id() -> str:
    """Reference of one write, shown to the person and kept in the trail."""
    return f"op-{uuid.uuid4().hex}"


def require_fresh_sign_in(actor: Actor, now: datetime) -> None:
    """Refuse unless the person signed in at most :data:`FRESH_MAX_AGE` seconds ago."""
    signed_in = actor.claims.auth_time
    if signed_in is None or now.timestamp() - signed_in > FRESH_MAX_AGE:
        raise MeError(403, "step_up_required", max_age=FRESH_MAX_AGE)


# ----------------------------------------------------------------- settings


def _may_use(ctx: AppContext, actor: Actor, group_id: str) -> bool:
    """Whether the person gets the group; the digest also needs the operator's switch.

    A switch for mails nobody sends would promise something the platform does
    not do, so the group is left out while the digest is off.
    """
    if group_id != _DIGEST_GROUP:
        return True
    return ctx.settings.wc_digest_enabled and actor.has_role(*_DIGEST_READERS)


def _digest_etag(values: Mapping[str, Any]) -> str:
    canonical = json.dumps(values, sort_keys=True, separators=(",", ":"))
    return f'"wcd-{hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]}"'


async def _preference(session: AsyncSession, actor: Actor) -> MePreference | None:
    return (
        await session.execute(
            select(MePreference).where(
                MePreference.tenant_id == actor.tenant, MePreference.sub == actor.sub
            )
        )
    ).scalar_one_or_none()


async def _apps_state(session: AsyncSession, actor: Actor) -> GroupState:
    row = await _preference(session, actor)
    version = row.version if row is not None else 0
    remember = row.remember_recent if row is not None else True
    return GroupState(f'"apps-{version}"', {"remember_recent": remember})


async def _digest_state(ctx: AppContext, session: AsyncSession, actor: Actor) -> GroupState:
    current = await digest.load_settings(ctx, session, actor)
    values = {
        "enabled": current.enabled,
        "cadence": current.cadence,
        "immediate": current.immediate,
        "language": current.locale or "auto",
    }
    return GroupState(_digest_etag(values), values)


async def read_groups(
    ctx: AppContext, session: AsyncSession, actor: Actor
) -> dict[str, GroupState]:
    """Every group the person may use, with values and ETag (others are left out)."""
    groups = {"apps": await _apps_state(session, actor)}
    if _may_use(ctx, actor, _DIGEST_GROUP):
        groups[_DIGEST_GROUP] = await _digest_state(ctx, session, actor)
    return groups


async def stored_digest_choice(
    ctx: AppContext, session: AsyncSession, actor: Actor
) -> dict[str, Any] | None:
    """The stored digest choice for the export, also while the digest is off."""
    if await digest.my_data_record(ctx, session, actor) is None:
        return None
    return (await _digest_state(ctx, session, actor)).values


def _field_error(  # noqa: PLR0911 - one answer per rule of the field type
    spec: Mapping[str, Any], value: Any
) -> str | None:
    kind = spec["type"]
    if kind == "boolean":
        return None if isinstance(value, bool) else "wrong_type"
    if kind == "choice":
        options = [o["value"] for o in spec["options"]]
        if not isinstance(value, str):
            return "wrong_type"
        return None if value in options else "not_an_option"
    return "wrong_type"


def validate_settings(
    spec: Mapping[str, Any], body: Mapping[str, Any]
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Values of a replace request, or the field errors with their JSON Pointer."""
    fields = {f["key"]: f for f in spec["settings"]}
    errors: list[dict[str, str]] = []
    values: dict[str, Any] = {}
    for key in body:
        if key not in fields:
            errors.append({"pointer": f"/{_pointer(key)}", "code": "unknown_key"})
        elif fields[key].get("editable", True) is False:
            errors.append({"pointer": f"/{key}", "code": "read_only"})
    for key, field_spec in fields.items():
        if field_spec.get("editable", True) is False:
            continue
        if key not in body:
            errors.append({"pointer": f"/{key}", "code": "required"})
            continue
        problem = _field_error(field_spec, body[key])
        if problem is not None:
            errors.append({"pointer": f"/{key}", "code": problem})
        else:
            values[key] = body[key]
    return values, errors[:64]


def _pointer(key: str) -> str:
    """One JSON Pointer token (RFC 6901), cut to stay within the contract's 200 characters."""
    return key[:120].replace("~", "~0").replace("/", "~1")


async def write_group(  # noqa: PLR0913 - one write with its references
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    group_id: str,
    values: Mapping[str, Any],
    *,
    expected_etag: str,
    operation_id: str,
    correlation_id: str | None,
) -> GroupState:
    """Replace a settings group if its ETag is still ``expected_etag`` (else ``412 stale``).

    One trail event with the changed keys, never values.
    """
    await advisory_xact_lock(session, "me-section", f"{actor.tenant}:{actor.sub}:{group_id}")
    current = (await read_groups(ctx, session, actor))[group_id]
    if expected_etag.strip() != current.etag:
        raise MeError(412, "stale", etag=current.etag)
    before = current.values
    now = ctx.clock()
    if group_id == _DIGEST_GROUP:
        language = values["language"]
        await digest.update_settings(
            ctx,
            session,
            actor,
            enabled=bool(values["enabled"]),
            cadence="daily" if values["cadence"] == "daily" else "weekly",
            immediate=bool(values["immediate"]),
            locale=None if language == "auto" else ("de" if language == "de" else "en"),
        )
    else:
        await _write_apps(
            session, actor, remember=bool(values["remember_recent"]), expected=current, now=now
        )
    changed = sorted(k for k in values if before.get(k) != values[k])
    data: dict[str, Any] = {"group": group_id, "keys": changed, "operation_id": operation_id}
    if correlation_id is not None:
        data["correlation_id"] = correlation_id
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.ME_SETTINGS_CHANGED,
        actor_sub=actor.sub,
        now=now,
        data=data,
    )
    return (await read_groups(ctx, session, actor))[group_id]


async def _write_apps(
    session: AsyncSession,
    actor: Actor,
    *,
    remember: bool,
    expected: GroupState,
    now: datetime,
) -> None:
    await session.execute(
        insert(MePreference)
        .values(tenant_id=actor.tenant, sub=actor.sub, remember_recent=True, version=0)
        .on_conflict_do_nothing(index_elements=["tenant_id", "sub"])
    )
    version = int(expected.etag.strip('"').removeprefix("apps-"))
    changed = (
        await session.execute(
            update(MePreference)
            .where(
                MePreference.tenant_id == actor.tenant,
                MePreference.sub == actor.sub,
                MePreference.version == version,
            )
            .values(remember_recent=remember, version=MePreference.version + 1, updated_at=now)
            .returning(MePreference.version)
        )
    ).first()
    if changed is None:
        # Another write moved the version since the ETag was read.
        latest = await _apps_state(session, actor)
        raise MeError(412, "stale", etag=latest.etag)
    if not remember:
        # Switched off: the list is emptied now, and no launch is recorded any more.
        await personal_apps.clear_recent(session, actor)


# -------------------------------------------------------------- idempotency


def checked_key(value: str | None) -> str:
    """The ``Idempotency-Key`` of a write (a UUID), else ``400 malformed_request``."""
    key = (value or "").strip().strip('"')
    if not _IDEMPOTENCY_KEY.fullmatch(key):
        raise MeError(400, "malformed_request", detail="Idempotency-Key must be a UUID.")
    return key.lower()


def request_digest(method: str, path: str, body: bytes) -> str:
    """SHA-256 over method, path and body: what makes two requests "the same"."""
    hasher = hashlib.sha256()
    for part in (method.encode("ascii"), path.encode("utf-8")):
        hasher.update(part)
        hasher.update(b"\x00")
    hasher.update(body)
    return hasher.hexdigest()


async def recall(session: AsyncSession, actor: Actor, key: str, digest_: str) -> Stored | None:
    """The first answer for ``key``, or ``None``; another request with the key is a conflict."""
    record = (
        await session.execute(
            select(IdempotencyRecord).where(
                IdempotencyRecord.tenant_id == actor.tenant,
                IdempotencyRecord.principal_sub == actor.sub,
                IdempotencyRecord.key == _KEY_PREFIX + key,
            )
        )
    ).scalar_one_or_none()
    if record is None:
        return None
    if record.request_hash != digest_ or record.status_code is None:
        raise MeError(409, "conflict")
    try:
        body = json.loads(record.response_body or b"{}")
    except ValueError:
        raise MeError(409, "conflict") from None
    return Stored(record.status_code, body if isinstance(body, dict) else {})


async def remember(
    session: AsyncSession, actor: Actor, key: str, digest_: str, answer: Stored
) -> None:
    """Keep the first answer; a concurrent request with the same key loses with ``409``."""
    inserted = (
        await session.execute(
            insert(IdempotencyRecord)
            .values(
                tenant_id=actor.tenant,
                principal_sub=actor.sub,
                key=_KEY_PREFIX + key,
                request_hash=digest_,
                state="done",
                status_code=answer.status,
                response_body=json.dumps(answer.body).encode("utf-8"),
                response_content_type="application/json",
            )
            .on_conflict_do_nothing(index_elements=["tenant_id", "principal_sub", "key"])
            .returning(IdempotencyRecord.id)
        )
    ).first()
    if inserted is None:
        # Raised as a problem so the request transaction (and the write) rolls back.
        raise ProblemError(409, "conflict", "This Idempotency-Key is in use by another request.")


# ----------------------------------------------------------------- deletion


async def erase_list(  # noqa: PLR0913 - one deletion with its references
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    category: Literal["favourites", "recent_apps"],
    *,
    operation_id: str,
    correlation_id: str | None,
) -> dict[str, Any]:
    """Delete one of the person's lists; journal it and answer the receipt."""
    kind = ME_ERASURE_KINDS[category]
    removed: Sequence[Any] = (
        (
            await session.execute(
                delete(PersonalApp)
                .where(
                    PersonalApp.tenant_id == actor.tenant,
                    PersonalApp.sub == actor.sub,
                    PersonalApp.kind == kind,
                )
                .returning(PersonalApp.app_id)
            )
        )
        .scalars()
        .all()
    )
    return await _erased(
        ctx,
        session,
        actor,
        category,
        len(removed),
        app_ids=sorted(str(a) for a in removed),
        operation_id=operation_id,
        correlation_id=correlation_id,
    )


async def erase_started_processes(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    *,
    operation_id: str,
    correlation_id: str | None,
) -> dict[str, Any]:
    """Forget which Flow processes the person started from apps; answer the receipt.

    The processes themselves belong to Flow and go on there.
    """
    deleted = await flow_requests.erase_runs(session, actor.tenant, actor.sub)
    return await _erased(
        ctx,
        session,
        actor,
        "started_processes",
        deleted,
        app_ids=[],
        operation_id=operation_id,
        correlation_id=correlation_id,
    )


async def _erased(  # noqa: PLR0913 - one deletion with its references
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    category: str,
    deleted: int,
    *,
    app_ids: list[str],
    operation_id: str,
    correlation_id: str | None,
) -> dict[str, Any]:
    """Journal a deletion, write its trail event and answer the receipt."""
    now = ctx.clock()
    receipt_id = f"rcpt-{uuid.uuid4().hex}"
    session.add(
        MeErasure(
            tenant_id=actor.tenant,
            sub=actor.sub,
            category=category,
            receipt_id=receipt_id,
            operation_id=operation_id,
            deleted=deleted,
            app_ids=app_ids,
            executed_at=now,
        )
    )
    data: dict[str, Any] = {
        "category": category,
        "deleted": deleted,
        "receipt_id": receipt_id,
        "operation_id": operation_id,
    }
    if correlation_id is not None:
        data["correlation_id"] = correlation_id
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.ME_DATA_ERASED,
        actor_sub=actor.sub,
        now=now,
        data=data,
    )
    return {
        "receipt_id": receipt_id,
        "operation_id": operation_id,
        "mode": "self",
        "state": "done",
        "deleted": deleted,
    }
