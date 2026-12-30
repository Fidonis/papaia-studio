"""Start check: do the configured keys fit what the database holds (ADR-0107)?

A wrong key does no visible harm at first: sealed values become unreadable one
by one, qualification evidence is ignored and new trail entries name people by
other pseudonyms. So the start is refused before anything is written with it.

The stored data is the reference, no fingerprint of a key: it also covers a key
that changed together with an update, when no fingerprint would exist yet. The
newest rows of each kind are tried and one that fits is enough, so a single
damaged row stops nobody. Without rows there is nothing to lose and nothing to
compare. The gateway's two keys are left out: with another session key people
sign in again, and a one-way pseudonym cannot be checked without the person.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from sqlalchemy import ColumnElement, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.crypto import DecryptionError
from papaia_studio_control_plane.governance_trail import MAPPING_PURPOSE
from papaia_studio_control_plane.models import (
    ProblemReport,
    QualificationEvidence,
    SubjectRequest,
    TrailActorMapping,
)
from papaia_studio_control_plane.services import qualifications, runner, subjects

__all__ = ["changed_keys", "refusal"]

#: Newest rows of each kind that are tried.
SAMPLE = 20


async def _newest(session: AsyncSession, model: Any, *where: ColumnElement[bool]) -> Sequence[Any]:
    known = await session.scalar(
        text("SELECT to_regclass(:name) IS NOT NULL"), {"name": model.__tablename__}
    )
    if not known:  # a database nobody has migrated yet
        return ()
    query = select(model).where(*where).order_by(model.created_at.desc(), model.id).limit(SAMPLE)
    return (await session.execute(query)).scalars().all()


def _none_fits(rows: Sequence[Any], fits: Callable[[Any], bool]) -> bool:
    return bool(rows) and not any(fits(row) for row in rows)


async def changed_keys(ctx: AppContext, session: AsyncSession) -> list[str]:
    """Settings (field names) whose key fits none of the newest rows made with it."""
    mapping = ctx.trail.mapping_sealer
    changed: list[str] = []

    def person(row: TrailActorMapping) -> str | None:
        try:
            return mapping.open(
                row.nonce, row.ciphertext, tenant=row.tenant_id, purpose=MAPPING_PURPOSE
            ).decode("utf-8")
        except DecryptionError:
            return None

    # Another key id is the documented way to begin anew: its rows start empty.
    rows = await _newest(session, TrailActorMapping, TrailActorMapping.key_id == mapping.key_id)
    readable = [(row, sub) for row in rows if (sub := person(row)) is not None]
    if rows and not readable:
        changed.append("trail_mapping_key")
    # Only a readable mapping tells whose pseudonym it is.
    if _none_fits(readable, lambda r: ctx.trail.pseudonym(r[0].tenant_id, r[1]) == r[0].pseudonym):
        changed.append("trail_pseudonym_key")

    evidence = await _newest(session, QualificationEvidence)
    if _none_fits(evidence, lambda r: ctx.signer.verify(qualifications.row_fields(r), r.signature)):
        changed.append("attribute_signing_key")

    def opens(sealed: tuple[str, bytes, bytes, str]) -> bool:
        tenant, nonce, ciphertext, purpose = sealed
        try:
            ctx.data_sealer.open(nonce, ciphertext, tenant=tenant, purpose=purpose)
        except (DecryptionError, ValueError):
            return False
        return True

    sealed = [
        (r.tenant_id, r.nonce, r.identifiers_ciphertext, subjects.PURPOSE)
        for r in await _newest(session, SubjectRequest)
    ] + [
        (r.tenant_id, r.nonce, r.message_ciphertext, runner.PURPOSE_PROBLEM)
        for r in await _newest(session, ProblemReport)
    ]
    if _none_fits(sealed, opens):
        changed.append("data_encryption_key")
    return changed


async def refusal(ctx: AppContext) -> str | None:
    """Why the start is refused, naming the variables and never a value; ``None`` when all fit."""
    async with ctx.db.session() as session:
        changed = await changed_keys(ctx, session)
    if not changed:
        return None
    names = ", ".join(f"PAPAIA_STUDIO_CP_{name.upper()}" for name in changed)
    short = ", ".join(f"PAPAIA_STUDIO_{name.upper()}" for name in changed)
    return (
        f"{names} is not the key the stored data was made with. Nothing was changed. "
        f"Put the previous key back (.env of Compose and of the papaia add-on: {short}); "
        "after a restore use the .env of the same installation. "
        "See docs/operations/backup-restore.md, 'When a key does not fit'."
    )
