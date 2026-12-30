"""Configuration as code: generic documents, diffs and the four-eyes queue (ADR-0023).

``papaia-studio admin apply`` sends one document per call to
``PUT /api/v1/config/{collection}/{name}``. Collections backed by their own
tables (connectors, data sources, views, LLM backends, presets) are adapted in
:mod:`papaia_studio_control_plane.api.config`; collections without a table of
their own (role mappings, builder clients, qualification courses, tenant
settings) are stored here as validated JSON documents.

Every apply is:

* **idempotent**: the canonical form of the document is compared with the
  canonical export of what is in force; equal means ``unchanged`` and
  nothing is written, not even a trail event;
* **explained**: the answer carries a unified diff of the canonical YAML;
* **trailed**: each effective change appends ``config.applied`` (or
  ``config.proposed`` for four-eyes collections) to the governance trail,
  which also bumps the tenant's policy version so gateways refetch;
* **four-eyes where it grants power**: role mappings, and builder clients
  when a change lets one do more (:func:`widens_builder_client`), wait in
  ``config_changes`` until they are approved. Whether the proposer may decide
  herself follows the platform four-eyes setting (Fidonis/papaia#808): on,
  another person (compared by identity key) must; off, she may, flagged
  ``selbstfreigabe: true``.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import uuid
from collections.abc import Awaitable, Callable, Mapping
from types import MappingProxyType
from typing import Any

import yaml
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import conflict, not_found
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import ConfigChange, ConfigDocument
from papaia_studio_control_plane.services import four_eyes
from papaia_studio_control_plane.services.principals import identity_links
from papaia_studio_core.channels import BUILTIN_BUILDER_CLIENT

__all__ = [
    "REMOVABLE",
    "REMOVAL",
    "canonical_hash",
    "decide_change",
    "get_document",
    "identity_key",
    "is_removal",
    "is_same_person",
    "list_documents",
    "propose_change",
    "propose_removal",
    "store_document",
    "supersede_pending",
    "unified_diff",
    "widens_builder_client",
]


#: The spec of a change that removes its document. No collection schema accepts the key
#: (every spec model forbids unknown fields), so a stored document is never mistaken for it.
REMOVAL: Mapping[str, Any] = MappingProxyType({"$remove": True})
#: Document collections whose documents a removal may delete.
REMOVABLE: frozenset[str] = frozenset({"clearances", "app-catalogs"})


def is_removal(spec: Mapping[str, Any]) -> bool:
    """Whether a change's spec removes its document instead of replacing it."""
    return dict(spec) == dict(REMOVAL)


def canonical(spec: Mapping[str, Any]) -> str:
    """Canonical JSON of a spec (sorted keys, no whitespace)."""
    return json.dumps(spec, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def canonical_hash(spec: Mapping[str, Any]) -> str:
    """SHA-256 of the canonical JSON."""
    return hashlib.sha256(canonical(spec).encode("utf-8")).hexdigest()


def _yaml(spec: Mapping[str, Any] | None) -> list[str]:
    if spec is None:
        return []
    text = yaml.safe_dump(
        json.loads(canonical(spec)), sort_keys=True, allow_unicode=True, default_flow_style=False
    )
    return text.splitlines(keepends=True)


def unified_diff(
    collection: str, name: str, current: Mapping[str, Any] | None, new: Mapping[str, Any] | None
) -> str:
    """Unified diff of the canonical YAML (empty when equal); ``new`` ``None`` removes it."""
    return "".join(
        difflib.unified_diff(
            _yaml(current),
            _yaml(new),
            fromfile=f"{collection}/{name} (in force)",
            tofile=f"{collection}/{name} ({'document' if new is not None else 'removed'})",
        )
    )


async def get_document(
    session: AsyncSession, tenant: str, collection: str, name: str
) -> ConfigDocument | None:
    """Stored document or ``None``."""
    return (
        await session.execute(
            select(ConfigDocument).where(
                ConfigDocument.tenant_id == tenant,
                ConfigDocument.collection == collection,
                ConfigDocument.name == name,
            )
        )
    ).scalar_one_or_none()


async def list_documents(
    session: AsyncSession, tenant: str, collection: str
) -> list[ConfigDocument]:
    """Documents of one collection, by name."""
    return list(
        (
            await session.execute(
                select(ConfigDocument)
                .where(ConfigDocument.tenant_id == tenant, ConfigDocument.collection == collection)
                .order_by(ConfigDocument.name)
            )
        ).scalars()
    )


async def store_document(  # noqa: PLR0913 - document facts
    ctx: AppContext,
    session: AsyncSession,
    tenant: str,
    collection: str,
    name: str,
    spec: Mapping[str, Any],
    actor_sub: str,
    *,
    event: TrailEventType = TrailEventType.CONFIG_APPLIED,
    change_id: uuid.UUID | None = None,
    detail: Mapping[str, Any] | None = None,
) -> ConfigDocument:
    """Insert or replace a document and trail it (``detail`` joins the event data)."""
    now = ctx.clock()
    digest = canonical_hash(spec)
    row = await get_document(session, tenant, collection, name)
    if row is None:
        row = ConfigDocument(
            tenant_id=tenant,
            collection=collection,
            name=name,
            spec=dict(spec),
            content_hash=digest,
            version=1,
            updated_by=actor_sub,
            updated_at=now,
        )
        session.add(row)
    else:
        row.spec = dict(spec)
        row.content_hash = digest
        row.version += 1
        row.updated_by = actor_sub
        row.updated_at = now
    await session.flush()
    await ctx.trail.append(
        session,
        tenant=tenant,
        event_type=event,
        actor_sub=actor_sub,
        now=now,
        subject={"collection": collection, "name": name},
        data={
            "content_hash": digest,
            "version": row.version,
            **({"change_id": str(change_id)} if change_id else {}),
            **(detail or {}),
        },
    )
    return row


def widens_builder_client(
    name: str, stored: Mapping[str, Any] | None, new: Mapping[str, Any]
) -> bool:
    """Whether ``new`` lets the chat client do more than what is in force (ADR-0099).

    More is: working at all where it did not, and ``internal`` instead of
    ``public``. The built-in client works without a registration, with
    ``internal``; any other name without one does not work.
    """
    if stored is not None:
        was_on, was = bool(stored.get("enabled", True)), stored.get("class_ceiling", "internal")
    else:
        was_on, was = name == BUILTIN_BUILDER_CLIENT, "internal"
    raised = was == "public" and new["class_ceiling"] != "public"
    return (bool(new["enabled"]) and not was_on) or raised


async def supersede_pending(
    ctx: AppContext, session: AsyncSession, tenant: str, collection: str, name: str
) -> None:
    """Withdraw waiting changes of one document: a newer decision takes their place."""
    await session.execute(
        update(ConfigChange)
        .where(
            ConfigChange.tenant_id == tenant,
            ConfigChange.collection == collection,
            ConfigChange.name == name,
            ConfigChange.status == "pending",
        )
        .values(status="superseded", decided_at=ctx.clock())
    )


async def propose_change(  # noqa: PLR0913 - change facts
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    collection: str,
    name: str,
    spec: Mapping[str, Any],
    diff: str,
) -> ConfigChange:
    """Queue a change for approval; an older pending change is superseded."""
    now = ctx.clock()
    await supersede_pending(ctx, session, actor.tenant, collection, name)
    row = ConfigChange(
        tenant_id=actor.tenant,
        collection=collection,
        name=name,
        spec=dict(spec),
        diff=diff,
        content_hash=canonical_hash(spec),
        status="pending",
        proposed_by=actor.sub,
    )
    session.add(row)
    await session.flush()
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.CONFIG_PROPOSED,
        actor_sub=actor.sub,
        now=now,
        subject={"collection": collection, "name": name, "change_id": str(row.id)},
        data={"content_hash": row.content_hash},
    )
    return row


async def propose_removal(
    ctx: AppContext, session: AsyncSession, actor: Actor, document: ConfigDocument
) -> ConfigChange:
    """Queue the removal of a stored document for approval; it stays in force until then."""
    diff = unified_diff(document.collection, document.name, document.spec, None)
    return await propose_change(
        ctx, session, actor, document.collection, document.name, REMOVAL, diff
    )


async def _remove_document(  # noqa: PLR0913 - document facts
    ctx: AppContext,
    session: AsyncSession,
    tenant: str,
    row: ConfigChange,
    actor_sub: str,
    detail: Mapping[str, Any],
) -> None:
    """Delete an approved removal's document and trail it (the event makes gateways refetch)."""
    document = await get_document(session, tenant, row.collection, row.name)
    if document is not None:
        await session.delete(document)
        await session.flush()
    await ctx.trail.append(
        session,
        tenant=tenant,
        event_type=TrailEventType.CONFIG_APPROVED,
        actor_sub=actor_sub,
        now=ctx.clock(),
        subject={"collection": row.collection, "name": row.name},
        data={"removed": True, "change_id": str(row.id), **detail},
    )


async def identity_key(session: AsyncSession, tenant: str, sub: str) -> str:
    """Person key of ``sub`` (``person:<id>`` when linked, else ``sub:<sub>``) for four eyes."""
    person = (await identity_links(session, tenant, [sub])).get(sub)
    return f"person:{person}" if person else f"sub:{sub}"


_identity_key = identity_key


async def is_same_person(session: AsyncSession, actor: Actor, sub: str) -> bool:
    """Whether ``sub`` is the caller, under this or another of her accounts."""
    if sub == actor.sub:
        return True
    return await identity_key(session, actor.tenant, sub) == actor.principal.identity_key


async def decide_change(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    change_id: uuid.UUID,
    *,
    approve: bool,
    reason: str | None = None,
    apply: Callable[[ConfigChange], Awaitable[None]] | None = None,
) -> ConfigChange:
    """Approve (apply) or reject a pending change.

    ``apply`` writes changes of table-backed collections (connectors, views,
    ...) through their typed route; document collections are stored here.
    The proposer may decide only while the platform four-eyes setting is off
    (Fidonis/papaia#808); her decision is then flagged ``selbstfreigabe:
    true`` in the trail.
    """
    row = (
        await session.execute(
            select(ConfigChange)
            .where(ConfigChange.tenant_id == actor.tenant, ConfigChange.id == change_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("configuration change")
    if row.status != "pending":
        raise conflict("not_pending", "The change is no longer pending.")
    proposer = await _identity_key(session, actor.tenant, row.proposed_by)
    flag = four_eyes.decide_own(
        ctx.settings,
        own=row.proposed_by == actor.sub or proposer == actor.principal.identity_key,
        detail="A second person must decide this change.",
    )
    now = ctx.clock()
    row.decided_by = actor.sub
    row.decided_at = now
    row.decision_reason = reason
    # The reason of an approval belongs in the trail as much as that of a rejection.
    detail: dict[str, Any] = {**flag, **({"reason": reason} if reason else {})}
    if approve and apply is not None:
        row.status = "approved"
        await apply(row)
        await ctx.trail.append(
            session,
            tenant=actor.tenant,
            event_type=TrailEventType.CONFIG_APPROVED,
            actor_sub=actor.sub,
            now=now,
            subject={"collection": row.collection, "name": row.name, "change_id": str(row.id)},
            data={"content_hash": row.content_hash, **detail},
        )
    elif approve and is_removal(row.spec) and row.collection in REMOVABLE:
        row.status = "approved"
        await _remove_document(ctx, session, actor.tenant, row, actor.sub, detail)
    elif approve:
        row.status = "approved"
        await store_document(
            ctx,
            session,
            actor.tenant,
            row.collection,
            row.name,
            row.spec,
            actor.sub,
            event=TrailEventType.CONFIG_APPROVED,
            change_id=row.id,
            detail=detail,
        )
    else:
        row.status = "rejected"
        await ctx.trail.append(
            session,
            tenant=actor.tenant,
            event_type=TrailEventType.CONFIG_REJECTED,
            actor_sub=actor.sub,
            now=now,
            subject={"collection": row.collection, "name": row.name, "change_id": str(row.id)},
            data={"reason": reason, **flag},
        )
    return row
