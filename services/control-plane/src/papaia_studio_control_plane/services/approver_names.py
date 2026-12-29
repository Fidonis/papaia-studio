"""People named as approvers, for access and erasure requests (GDPR Art. 15 and 17, ADR-0109).

The approval rules name people, and every version and review keeps the names of
those who could have approved it. The names of people who may approve are no
record of a decision, so an erasure removes them: the account id becomes the
person's pseudonym of the governance trail and the name goes. That somebody
could decide, and every decision that was made, stays.

What does not change: a decision itself (``ReviewDecision``) is an approval the
person gave as a reviewer, which the organisation must keep
(docs/compliance/gdpr.md). A rule that named the person keeps an entry nobody
meets: versions wait, the settings page warns and administrators get a task.

For a request these places count as one list of the platform,
:data:`~papaia_studio_control_plane.erasure.APPROVER_NAMES`; its entries are
the principal records of the people found, so the erasure journal can name them
without an account id.
"""

from __future__ import annotations

import copy
import uuid
from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import Any, Final

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import (
    App,
    ConfigChange,
    ConfigDocument,
    PrincipalRecord,
    Release,
    Review,
)
from papaia_studio_control_plane.services import configdocs
from papaia_studio_control_plane.services.common import lock_apps
from papaia_studio_core.approvals import ERASED_PREFIX

__all__ = ["copy_rows", "erase", "find"]

#: Trail actor of the change of the rules an erasure makes.
ERASURE_ACTOR: Final = "system:erasure"
_RULES: Final = "approval-rules"


def _named(sub: str) -> list[dict[str, Any]]:
    """What an entry list contains when it names ``sub`` (JSONB containment)."""
    return [{"alternatives": [{"kind": "person", "id": sub}]}]


def _places(node: Any, sub: str) -> list[dict[str, Any]]:
    """Every alternative in ``node`` that names ``sub``."""
    if isinstance(node, list):
        return [found for item in node for found in _places(item, sub)]
    if not isinstance(node, dict):
        return []
    if node.get("kind") == "person" and node.get("id") == sub:
        return [node]
    return [found for item in node.values() for found in _places(item, sub)]


def _anonymised(value: Any, sub: str, pseudonym: str) -> tuple[Any, list[str]]:
    """A copy of ``value`` without the person, and the names it held."""
    result = copy.deepcopy(value)
    names: list[str] = []
    for place in _places(result, sub):
        label = place.pop("label", None)
        if isinstance(label, dict):
            names += [str(name) for name in label.values() if name]
        place["id"] = pseudonym
    return result, names


async def _subs(
    session: AsyncSession, tenant: str, ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, str]:
    rows = await session.execute(
        select(PrincipalRecord.id, PrincipalRecord.sub).where(
            PrincipalRecord.tenant_id == tenant, PrincipalRecord.id.in_(ids)
        )
    )
    return {ident: sub for ident, sub in rows.all()}


async def _documents(session: AsyncSession, tenant: str) -> list[ConfigDocument]:
    rows = await session.execute(
        select(ConfigDocument)
        .where(ConfigDocument.tenant_id == tenant, ConfigDocument.collection == _RULES)
        .with_for_update()
    )
    return list(rows.scalars())


async def _changes(session: AsyncSession, tenant: str) -> list[ConfigChange]:
    rows = await session.execute(
        select(ConfigChange).where(
            ConfigChange.tenant_id == tenant, ConfigChange.collection == _RULES
        )
    )
    return list(rows.scalars())


async def find(session: AsyncSession, tenant: str, subs: Sequence[str]) -> list[str]:
    """Principal record ids of those among ``subs`` who are named anywhere."""
    if not subs:
        return []
    rules = [d.spec for d in await _documents(session, tenant)]
    rules += [c.spec for c in await _changes(session, tenant)]
    people = await session.execute(
        select(PrincipalRecord.id, PrincipalRecord.sub)
        .where(PrincipalRecord.tenant_id == tenant, PrincipalRecord.sub.in_(subs))
        .order_by(PrincipalRecord.sub)
    )
    found: list[str] = []
    for ident, sub in people.all():
        if _places(rules, sub) or await _in_versions(session, tenant, sub):
            found.append(str(ident))
    return found


async def _in_versions(session: AsyncSession, tenant: str, sub: str) -> bool:
    release = select(Release.id).where(
        Release.tenant_id == tenant, Release.risk["requirement"]["entries"].contains(_named(sub))
    )
    review = select(Review.id).where(
        Review.tenant_id == tenant, Review.entries.contains(_named(sub))
    )
    for query in (release, review):
        if (await session.execute(query.limit(1))).first() is not None:
            return True
    return False


async def copy_rows(
    session: AsyncSession, tenant: str, ids: Collection[uuid.UUID]
) -> list[dict[str, Any]]:
    """Where the people are named, for the copy: what they may approve, nobody else's name."""
    rows: list[dict[str, Any]] = []
    for sub in (await _subs(session, tenant, ids)).values():
        for document in await _documents(session, tenant):
            for tier, row in (document.spec.get("tiers") or {}).items():
                if _places(row, sub):
                    rows.append({"where": "approval_rules", "tier": tier})
            for rule in document.spec.get("additional") or []:
                if _places(rule, sub):
                    rows.append({"where": "approval_rules", "when": rule.get("when")})
        versions = await session.execute(
            select(App.name, Release.number, Release.created_at)
            .join(Release, Release.app_id == App.id)
            .outerjoin(Review, Review.release_id == Release.id)
            .where(
                Release.tenant_id == tenant,
                Release.risk["requirement"]["entries"].contains(_named(sub))
                | Review.entries.contains(_named(sub)),
            )
            .distinct()
            .order_by(App.name, Release.number)
        )
        rows += [
            {"where": "version", "app": name, "version": number, "requested_at": at.isoformat()}
            for name, number, at in versions.all()
        ]
    return rows


async def erase(
    ctx: AppContext,
    session: AsyncSession,
    tenant: str,
    ids: Collection[uuid.UUID],
    *,
    before: datetime | None = None,
) -> int:
    """Replace the people by their pseudonym everywhere; places changed. Idempotent.

    ``before``: leave alone what was written later, when an old erasure is
    applied again by hand and somebody named the person anew since.
    """
    subs = list((await _subs(session, tenant, ids)).values())
    # Every decision locks the app before its versions, its reviews and the trail; so does
    # this, once and in that order, or the two could wait for each other.
    apps: set[uuid.UUID] = set()
    for sub in subs:
        releases, reviews = _versions(tenant, sub, before)
        apps.update((await session.execute(releases.with_only_columns(Release.app_id))).scalars())
        apps.update((await session.execute(reviews.with_only_columns(Review.app_id))).scalars())
    await lock_apps(session, apps)
    changed = 0
    for sub in subs:
        pseudonym = f"{ERASED_PREFIX}{ctx.trail.pseudonym(tenant, sub)}"
        for document in await _documents(session, tenant):
            if before is not None and document.updated_at > before:
                continue
            spec, _ = _anonymised(document.spec, sub, pseudonym)
            if spec == document.spec:
                continue
            author = document.updated_by
            await configdocs.store_document(
                ctx,
                session,
                tenant,
                document.collection,
                document.name,
                spec,
                ERASURE_ACTOR,
                detail={"reason": "person_erased"},
            )
            document.updated_by = author
            changed += 1
        changed += await _erase_changes(session, tenant, sub, pseudonym, before)
        changed += await _erase_versions(session, tenant, sub, pseudonym, before)
    await session.flush()
    return changed


async def _erase_changes(
    session: AsyncSession, tenant: str, sub: str, pseudonym: str, before: datetime | None
) -> int:
    changed = 0
    for change in await _changes(session, tenant):
        if before is not None and change.created_at > before:
            continue
        spec, names = _anonymised(change.spec, sub, pseudonym)
        text = change.diff.replace(sub, pseudonym)
        for name in names:
            text = text.replace(name, "–")
        if spec == change.spec and text == change.diff:
            continue
        # A name the YAML folded over two lines was not replaced: then no diff is kept.
        if any(name.split()[0] in text for name in names if name.split()):
            text = ""
        change.spec, change.diff = spec, text
        change.content_hash = configdocs.canonical_hash(spec)
        changed += 1
    return changed


def _versions(
    tenant: str, sub: str, before: datetime | None
) -> tuple[Select[Release], Select[Review]]:
    """The versions and reviews that name ``sub`` as an approver."""
    releases = select(Release).where(
        Release.tenant_id == tenant, Release.risk["requirement"]["entries"].contains(_named(sub))
    )
    reviews = select(Review).where(Review.tenant_id == tenant, Review.entries.contains(_named(sub)))
    if before is not None:
        releases = releases.where(Release.created_at <= before)
        reviews = reviews.where(Review.created_at <= before)
    return releases, reviews


async def _erase_versions(
    session: AsyncSession, tenant: str, sub: str, pseudonym: str, before: datetime | None
) -> int:
    """Called with the apps locked (:func:`erase`)."""
    releases, reviews = _versions(tenant, sub, before)
    changed = 0
    for release in (await session.execute(releases.with_for_update())).scalars():
        risk: Mapping[str, Any]
        risk, _ = _anonymised(release.risk, sub, pseudonym)
        release.risk = dict(risk)
        changed += 1
    for review in (await session.execute(reviews.with_for_update())).scalars():
        review.entries, _ = _anonymised(review.entries, sub, pseudonym)
        changed += 1
    return changed
