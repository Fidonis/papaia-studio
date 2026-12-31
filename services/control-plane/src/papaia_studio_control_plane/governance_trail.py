"""Governance trail service (spec section 7).

Append-only, hash-chained per tenant with :mod:`papaia_studio_core.trail`:
``hash = sha256(prev_hash || canonical_json(event))``. Appends take a
per-tenant advisory lock so that concurrent writers on several replicas
produce one linear chain; the lock is transaction scoped, so the event and
the change it describes commit (or roll back) together.

Actors and every other subject mentioned in an event are stored as
pseudonyms ``HMAC-SHA256(k_trail, tenant|sub)``. The pseudonym -> subject
mapping is kept in a separate table encrypted with a *different* key
(AES-256-GCM); destroying that key after retention crypto-shreds the
mapping while the chain stays verifiable. Re-identification is a
break-glass action that is itself trailed and notifies DPO and works
council.

A daily anchor (the last hash of each day) is stored and emitted as a
structured log record on ``papaia_studio.trail.anchor`` for syslog/SIEM
shipping; verification can start from any anchor.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.crypto import DecryptionError, Sealer
from papaia_studio_control_plane.db import advisory_xact_lock
from papaia_studio_control_plane.models import (
    KillSwitchState,
    TrailActorMapping,
    TrailAnchor,
    TrailEvent,
)
from papaia_studio_core.pseudonym import pseudonymize
from papaia_studio_core.trail import GENESIS_HASH, compute_event_hash

__all__ = ["TrailEventType", "TrailService", "TrailVerification", "lock_tenant_state"]

ANCHOR_LOGGER = logging.getLogger("papaia_studio.trail.anchor")
MAPPING_PURPOSE = "trail-actor"
_BATCH = 1000


class TrailEventType(StrEnum):
    """Event types (spec section 7 list plus platform administration)."""

    APP_CREATED = "app.created"
    APP_FORKED = "app.forked"
    APP_UPDATED = "app.updated"
    APP_CO_AUTHOR_ADDED = "app.co_author_added"
    APP_CO_AUTHOR_REMOVED = "app.co_author_removed"
    APP_FROZEN = "app.frozen"
    APP_UNFROZEN = "app.unfrozen"
    APP_ARCHIVED = "app.archived"
    APP_RESTORED = "app.restored"
    #: An archived app and its data deleted for good (erasure journal, §4.9).
    APP_ERASED = "app.erased"
    DRAFT_COMMITTED = "draft.committed"
    RELEASE_REQUESTED = "release.requested"
    RELEASE_BLOCKED = "release.blocked"
    RELEASE_DEPUTY_MISSING = "release.deputy_missing"
    RELEASE_PROMOTED = "release.promoted"
    RELEASE_ROLLED_BACK = "release.rolled_back"
    RELEASE_WITHDRAWN = "release.withdrawn"
    SCOPE_CHANGED = "scope.changed"
    VISIBILITY_CHANGED = "visibility.changed"
    # sharing outside the manifest (spec S-13)
    SHARE_CREATED = "share.created"
    SHARE_ACTIVATED = "share.activated"
    SHARE_REVOKED = "share.revoked"
    #: A share or review notice was delivered (S-14 no. 5, 6): counts, no names.
    STUDIO_SHARE_NOTIFIED = "studio.share.notified"
    STUDIO_REVIEW_NOTIFIED = "studio.review.notified"
    REVIEW_CREATED = "review.created"
    REVIEW_CLAIMED = "review.claimed"
    REVIEW_DELEGATED = "review.delegated"
    REVIEW_APPROVED = "review.approved"
    REVIEW_REJECTED = "review.rejected"
    REVIEW_CHANGES_REQUESTED = "review.changes_requested"
    REVIEW_SOD_DENIED = "review.sod_denied"
    #: A live version took over the open review of the version it replaced.
    REVIEW_PASSED_ON = "review.passed_on"
    #: An administrator moved an open review to the approvers of the rule in force.
    REVIEW_REASSIGNED = "review.reassigned"
    OWNER_CHANGED = "owner.changed"
    HANDOVER_CREATED = "handover.created"
    HANDOVER_COMPLETED = "handover.completed"
    DATA_HANDOVER_RECEIVED = "data_handover.received"
    DATA_HANDOVER_CHECKED = "data_handover.checked"
    DATA_HANDOVER_REFUSED = "data_handover.refused"
    DATA_HANDOVER_DRAFTED = "data_handover.drafted"
    BUILD_REQUEST_CREATED = "build_request.created"
    BUILD_REQUEST_CLOSED = "build_request.closed"
    INTEGRATION_REQUEST_CREATED = "integration_request.created"
    FLOW_ENABLE_REQUESTED = "flow_enable_request.created"
    FLOW_ENABLE_DECLINED = "flow_enable_request.declined"
    FLOW_ENABLE_FULFILLED = "flow_enable_request.fulfilled"
    RECERT_CONFIRMED = "recertification.confirmed"
    KILL_TRIGGERED = "kill.triggered"
    KILL_CONFIRMED = "kill.confirmed"
    KILL_LIFT_REQUESTED = "kill.lift_requested"
    KILL_LIFTED = "kill.lifted"
    KILL_LIFT_DENIED = "kill.lift_denied"
    KILL_ESCALATED = "kill.escalated"
    POLICY_PROPOSED = "policy.proposed"
    POLICY_ACTIVATED = "policy.activated"
    POLICY_REJECTED = "policy.rejected"
    QUALIFICATION_IMPORTED = "qualification.imported"
    QUALIFICATION_QUIZ = "qualification.quiz_passed"
    CONNECTOR_CHANGED = "connector.changed"
    TOOL_PINNED = "connector.tool_pinned"
    TOOL_CHANGE_PROPOSED = "connector.tool_change_proposed"
    TOOL_CHANGE_APPROVED = "connector.tool_change_approved"
    SCHEMA_DRIFT = "connector.schema_drift"
    VIEW_CHANGED = "view.changed"
    DATA_SOURCE_CHANGED = "data_source.changed"
    LLM_MODEL_CHANGED = "llm_model.changed"
    #: An administrator had the gateway send a test request to a model in force (ADR-0110).
    LLM_MODEL_TESTED = "llm_model.tested"
    LEGACY_TOOL_CHANGED = "legacy_tool.changed"
    PRINCIPAL_DEACTIVATED = "principal.deactivated"
    PRINCIPAL_MOVED = "principal.moved"
    SUBJECT_SEARCHED = "subject.searched"
    SUBJECT_EXPORT_APPROVED = "subject.export_approved"
    SUBJECT_EXPORTED = "subject.exported"
    SUBJECT_ERASURE_REQUESTED = "subject.erasure_requested"
    SUBJECT_ERASED = "subject.erased"
    DELETION_JOURNAL_REAPPLIED = "subject.journal_reapplied"
    TRAIL_REIDENTIFIED = "trail.reidentified"
    TRAIL_EXPORTED = "trail.exported"
    # administration and information flow (ADR-0020, ADR-0023)
    CONFIG_APPLIED = "config.applied"
    CONFIG_PROPOSED = "config.proposed"
    CONFIG_APPROVED = "config.approved"
    CONFIG_REJECTED = "config.rejected"
    QUOTA_CHANGED = "quota.changed"
    #: A signed app catalog was fetched or imported and replaced the copy in force (ADR-0120).
    APP_CATALOG_UPDATED = "app_catalog.updated"
    ACCESS_SIMULATED = "admin.access_simulated"
    SECURITY_EVENT_ACKNOWLEDGED = "security_event.acknowledged"
    QUALIFICATION_REVOKED = "qualification.revoked"
    PROBLEM_REPORTED = "problem.reported"
    PROBLEM_RESOLVED = "problem.resolved"
    SUBJECT_REQUEST_REJECTED = "subject.request_rejected"
    COMMIT_RESTORED = "draft.restored"
    # release 0.2 (contract backlog-0.2)
    CATALOG_CREATION_PROPOSED = "catalog.creation_proposed"
    CATALOG_CREATION_APPROVED = "catalog.creation_approved"
    CATALOG_CREATION_REJECTED = "catalog.creation_rejected"
    CATALOG_SEED_APPLIED = "catalog.seed_applied"
    PRINCIPAL_ACCESS_REVOKED = "principal.access_revoked"
    WC_ITEM_PUBLISHED = "wc.item_published"
    WC_OBJECTION_RAISED = "wc.objection_raised"
    WC_OBJECTION_WITHDRAWN = "wc.objection_withdrawn"
    WC_AGREEMENT_RECORDED = "wc.agreement_recorded"
    WC_DEEMED_CONSENT = "wc.deemed_consent"
    WC_DIGEST_SETTINGS_CHANGED = "wc.digest_settings_changed"
    WC_DIGEST_SENT = "wc.digest_sent"
    DEPUTY_ADDED = "deputy.added"
    DEPUTY_REMOVED = "deputy.removed"
    REVIEW_ESCALATED = "review.escalated"
    KIOSK_DEVICE_CREATED = "kiosk.device_created"
    KIOSK_DEVICE_CHANGED = "kiosk.device_changed"
    KIOSK_DEVICE_REVOKED = "kiosk.device_revoked"
    KIOSK_ENROLMENT_ISSUED = "kiosk.enrolment_code_issued"
    KIOSK_DEVICE_ENROLLED = "kiosk.device_enrolled"
    SUBJECT_SELF_REQUESTED = "subject.self_requested"
    #: A correction request (Art. 16) closed as done.
    SUBJECT_RECTIFIED = "subject.rectified"
    # Studio in the personal area (S-23): the changed keys or the category, never values.
    ME_SETTINGS_CHANGED = "me.settings_changed"
    ME_DATA_ERASED = "me.data_erased"
    APP_AUDIT_RELEVANT_CHANGED = "app.audit_relevant_changed"
    DRAFT_IMPORTED = "draft.imported"
    RELEASE_POST_REVIEW_REVERTED = "release.post_review_reverted"
    PROFILE_PROPOSED = "profile.proposed"
    PROFILE_BOOTSTRAP_ACTIVATED = "profile.bootstrap_activated"
    BRANDING_CHANGED = "branding.changed"
    # platform services catalogue (ADR-0070)
    PLATFORM_SOURCES_CHANGED = "platform.sources_changed"
    CONFIG_APPROVAL_RECORDED = "config.approval_recorded"
    # version history and export (spec S-11, S-12)
    RELEASE_RESTORED = "release.restored"
    APP_EXPORTED = "app.exported"


#: Events that change a policy bundle or a resolved release. Appending one bumps
#: the tenant's ``policy_version`` in the same transaction, so gateways drop
#: cached bundles and releases at their next poll (ADR-0016). Tying the bump to
#: the trail means no change can alter policy without also being on record.
POLICY_EVENTS = frozenset(
    {
        TrailEventType.APP_FROZEN,
        TrailEventType.APP_UNFROZEN,
        TrailEventType.APP_ARCHIVED,
        TrailEventType.APP_RESTORED,
        TrailEventType.APP_ERASED,
        TrailEventType.RELEASE_PROMOTED,
        TrailEventType.RELEASE_ROLLED_BACK,
        TrailEventType.RELEASE_POST_REVIEW_REVERTED,
        TrailEventType.OWNER_CHANGED,
        # A share that takes effect or ends changes who may open an app; the
        # gateway drops its cached releases at the next poll (S-13 no. 5).
        TrailEventType.SHARE_CREATED,
        TrailEventType.SHARE_ACTIVATED,
        TrailEventType.SHARE_REVOKED,
        TrailEventType.POLICY_ACTIVATED,
        TrailEventType.PROFILE_BOOTSTRAP_ACTIVATED,
        TrailEventType.CONNECTOR_CHANGED,
        TrailEventType.TOOL_PINNED,
        TrailEventType.TOOL_CHANGE_APPROVED,
        TrailEventType.SCHEMA_DRIFT,
        TrailEventType.VIEW_CHANGED,
        TrailEventType.DATA_SOURCE_CHANGED,
        TrailEventType.LLM_MODEL_CHANGED,
        TrailEventType.PRINCIPAL_DEACTIVATED,
        TrailEventType.KILL_TRIGGERED,
        TrailEventType.KILL_LIFTED,
        TrailEventType.CONFIG_APPLIED,
        TrailEventType.CONFIG_APPROVED,
        TrailEventType.QUOTA_CHANGED,
        TrailEventType.QUALIFICATION_REVOKED,
        TrailEventType.CATALOG_CREATION_APPROVED,
        TrailEventType.CATALOG_CREATION_REJECTED,
        TrailEventType.CATALOG_SEED_APPLIED,
        TrailEventType.APP_AUDIT_RELEVANT_CHANGED,
        # An offered source went missing or came back: bundles mark connectors.
        TrailEventType.PLATFORM_SOURCES_CHANGED,
    }
)


async def lock_tenant_state(session: AsyncSession, tenant: str) -> None:
    """Take the tenant's trail lock before touching the ``kill_switch_state`` row.

    A change that bumps a counter and appends a trail event must take the two
    locks in one order. Without this, a request that appended first (trail
    lock, then row) and one that bumped first (row, then trail lock) deadlock;
    PostgreSQL aborts one of them and the caller sees a 500 (found by two
    catalog changes in parallel during the 0.2 integration run). Advisory
    transaction locks are re-entrant, so the later append takes it again
    without waiting.
    """
    await advisory_xact_lock(session, "trail", tenant)


async def bump_policy_version(session: AsyncSession, tenant: str) -> int:
    """Increment the tenant's policy version; returns the new value."""
    await lock_tenant_state(session, tenant)
    stmt = (
        insert(KillSwitchState)
        .values(tenant_id=tenant, version=0, policy_version=1)
        .on_conflict_do_update(
            index_elements=["tenant_id"],
            set_={"policy_version": KillSwitchState.policy_version + 1},
        )
        .returning(KillSwitchState.policy_version)
    )
    return int((await session.execute(stmt)).scalar_one())


@dataclass(frozen=True, slots=True)
class TrailVerification:
    """Result of verifying a tenant's chain."""

    ok: bool
    checked: int
    first_invalid_seq: int | None
    last_seq: int | None
    last_hash: str


class TrailService:
    """Writes, verifies and exports the governance trail."""

    def __init__(self, pseudonym_key: bytes, mapping_sealer: Sealer) -> None:
        self._pseudonym_key = pseudonym_key
        self._sealer = mapping_sealer

    @property
    def mapping_sealer(self) -> Sealer:
        """Seals the mapping of pseudonyms to people (the start check compares its key)."""
        return self._sealer

    def pseudonym(self, tenant: str, sub: str) -> str:
        """Pseudonym of ``sub`` (stable per tenant and key)."""
        return pseudonymize(self._pseudonym_key, tenant, sub)

    async def pseudonymize(self, session: AsyncSession, tenant: str, sub: str) -> str:
        """Pseudonym of ``sub``; stores the encrypted mapping on first use."""
        pseudonym = self.pseudonym(tenant, sub)
        nonce, ciphertext = self._sealer.seal(
            sub.encode("utf-8"), tenant=tenant, purpose=MAPPING_PURPOSE
        )
        await session.execute(
            insert(TrailActorMapping)
            .values(
                tenant_id=tenant,
                pseudonym=pseudonym,
                key_id=self._sealer.key_id,
                nonce=nonce,
                ciphertext=ciphertext,
            )
            .on_conflict_do_nothing(index_elements=["tenant_id", "pseudonym", "key_id"])
        )
        return pseudonym

    async def append(
        self,
        session: AsyncSession,
        *,
        tenant: str,
        event_type: TrailEventType,
        actor_sub: str | None,
        now: datetime,
        subject: Mapping[str, Any] | None = None,
        data: Mapping[str, Any] | None = None,
    ) -> TrailEvent:
        """Append one event to the tenant chain (inside the caller's transaction)."""
        actor = await self.pseudonymize(session, tenant, actor_sub) if actor_sub else None
        await advisory_xact_lock(session, "trail", tenant)
        last = (
            await session.execute(
                select(TrailEvent.seq, TrailEvent.hash)
                .where(TrailEvent.tenant_id == tenant)
                .order_by(TrailEvent.seq.desc())
                .limit(1)
            )
        ).first()
        seq = (last.seq + 1) if last is not None else 1
        prev_hash = last.hash if last is not None else GENESIS_HASH
        body: dict[str, Any] = {
            "v": 1,
            "seq": seq,
            "tenant": tenant,
            "ts": now,
            "type": event_type.value,
            "actor": actor,
            "subject": dict(subject or {}),
            "data": dict(data or {}),
        }
        digest = compute_event_hash(prev_hash, body)
        # Store the canonical (JSON-normalised) body so that verification
        # recomputes exactly what was hashed.
        stored = json.loads(json.dumps(body, default=_json_default))
        event = TrailEvent(
            tenant_id=tenant,
            seq=seq,
            event_type=event_type.value,
            actor=actor,
            occurred_at=now,
            body=stored,
            prev_hash=prev_hash,
            hash=digest,
        )
        session.add(event)
        await session.flush()
        if event_type in POLICY_EVENTS:
            await bump_policy_version(session, tenant)
        return event

    async def iter_events(
        self,
        session: AsyncSession,
        tenant: str,
        *,
        after_seq: int = 0,
        until: datetime | None = None,
    ) -> AsyncIterator[TrailEvent]:
        """Events in chain order, fetched in batches."""
        next_after = after_seq
        while True:
            query = (
                select(TrailEvent)
                .where(TrailEvent.tenant_id == tenant, TrailEvent.seq > next_after)
                .order_by(TrailEvent.seq)
                .limit(_BATCH)
            )
            if until is not None:
                query = query.where(TrailEvent.occurred_at < until)
            rows = (await session.execute(query)).scalars().all()
            if not rows:
                return
            for row in rows:
                yield row
            next_after = rows[-1].seq

    async def verify(
        self, session: AsyncSession, tenant: str, *, from_anchor: TrailAnchor | None = None
    ) -> TrailVerification:
        """Recompute the chain from the genesis or from a trusted anchor."""
        prev = from_anchor.hash if from_anchor is not None else GENESIS_HASH
        expected_seq = (from_anchor.seq if from_anchor is not None else 0) + 1
        checked = 0
        last_seq: int | None = from_anchor.seq if from_anchor is not None else None
        async for event in self.iter_events(session, tenant, after_seq=expected_seq - 1):
            if event.seq != expected_seq or event.prev_hash != prev:
                return TrailVerification(False, checked, event.seq, last_seq, prev)
            try:
                recomputed = compute_event_hash(prev, event.body)
            except ValueError:
                return TrailVerification(False, checked, event.seq, last_seq, prev)
            if recomputed != event.hash or event.body.get("seq") != event.seq:
                return TrailVerification(False, checked, event.seq, last_seq, prev)
            prev = event.hash
            last_seq = event.seq
            expected_seq += 1
            checked += 1
        return TrailVerification(True, checked, None, last_seq, prev)

    async def anchor_day(self, session: AsyncSession, tenant: str, day: date) -> TrailAnchor | None:
        """Store and emit the anchor for ``day`` (idempotent)."""
        existing = (
            await session.execute(
                select(TrailAnchor).where(TrailAnchor.tenant_id == tenant, TrailAnchor.day == day)
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing
        end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=UTC)
        last = (
            await session.execute(
                select(TrailEvent.seq, TrailEvent.hash)
                .where(TrailEvent.tenant_id == tenant, TrailEvent.occurred_at < end)
                .order_by(TrailEvent.seq.desc())
                .limit(1)
            )
        ).first()
        if last is None:
            return None
        anchor = TrailAnchor(tenant_id=tenant, day=day, seq=last.seq, hash=last.hash)
        session.add(anchor)
        await session.flush()
        ANCHOR_LOGGER.info(
            json.dumps(
                {
                    "event": "papaia_studio.trail.anchor",
                    "tenant": tenant,
                    "day": day.isoformat(),
                    "seq": last.seq,
                    "hash": last.hash,
                },
                sort_keys=True,
            )
        )
        return anchor

    async def reidentify(
        self, session: AsyncSession, tenant: str, pseudonyms: list[str]
    ) -> dict[str, str | None]:
        """Map pseudonyms back to subjects (``None`` when shredded or unknown)."""
        rows = (
            (
                await session.execute(
                    select(TrailActorMapping).where(
                        TrailActorMapping.tenant_id == tenant,
                        TrailActorMapping.pseudonym.in_(pseudonyms),
                        TrailActorMapping.key_id == self._sealer.key_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        result: dict[str, str | None] = dict.fromkeys(pseudonyms)
        for row in rows:
            try:
                result[row.pseudonym] = self._sealer.open(
                    row.nonce, row.ciphertext, tenant=tenant, purpose=MAPPING_PURPOSE
                ).decode("utf-8")
            except DecryptionError:
                result[row.pseudonym] = None
        return result


def _json_default(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    raise TypeError(f"unsupported type {type(value).__name__}")
