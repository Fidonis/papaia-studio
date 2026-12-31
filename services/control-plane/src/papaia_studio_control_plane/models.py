"""SQLAlchemy 2 ORM models.

Conventions (spec principle 10 and section 7):

* Every table has ``tenant_id``; every query in the services filters on it.
  Unique constraints include ``tenant_id`` so that tenants can never collide.
* Primary keys are random UUIDs, so identifiers leak neither counts nor order.
* Timestamps are ``timestamptz`` and always written in UTC.
* No business data and no content: the control plane stores governance
  metadata. Personal identifiers that must be kept (subject request
  identifiers, trail actor mapping) are encrypted with dedicated keys.
* ``trail_events`` is append-only; the migration installs a trigger that
  rejects ``UPDATE`` and ``DELETE``.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    Sequence,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

__all__ = [
    "App",
    "AppCoAuthor",
    "AppOwner",
    "AppUsageDaily",
    "Base",
    "BuildRequest",
    "BundleImport",
    "Commit",
    "ConfigChange",
    "ConfigDocument",
    "Connector",
    "ConnectorTool",
    "DataHandover",
    "DataSource",
    "DataView",
    "DeletionJournalEntry",
    "Draft",
    "FlowEnableRequest",
    "FlowRunStart",
    "FlowObservation",
    "HandoverTask",
    "IdempotencyRecord",
    "IntegrationRequest",
    "KillSwitch",
    "KioskDevice",
    "KillSwitchState",
    "LegacyTool",
    "LlmModel",
    "MeErasure",
    "MePreference",
    "Notification",
    "PolicyVersion",
    "Preview",
    "PrincipalRecord",
    "ProblemReport",
    "QualificationEvidence",
    "Quota",
    "Recertification",
    "Release",
    "Review",
    "ReviewDecision",
    "ReviewDelegation",
    "ReviewerDeputy",
    "SecurityEvent",
    "SharedAppView",
    "StudioNotice",
    "SubjectRequest",
    "SubjectRevocation",
    "Team",
    "TeamMember",
    "TenantBranding",
    "TrailActorMapping",
    "TrailAnchor",
    "TrailEvent",
    "WcDigestMail",
    "WcDigestSubscription",
    "WcFeedItem",
    "WcObjection",
]

NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

TENANT_LEN = 64
SUB_LEN = 255
NAME_LEN = 64
#: "sha256:" plus 64 hex digits
PIN_LEN = 71


class Base(DeclarativeBase):
    """Declarative base with deterministic constraint names (stable migrations)."""

    metadata = MetaData(naming_convention=NAMING)
    type_annotation_map: dict[Any, Any] = {  # noqa: RUF012 - SQLAlchemy contract
        dict[str, Any]: JSONB,
        list[Any]: JSONB,
        datetime: DateTime(timezone=True),
    }


def _id() -> Mapped[uuid.UUID]:
    return mapped_column(primary_key=True, default=uuid.uuid4)


def _tenant() -> Mapped[str]:
    return mapped_column(String(TENANT_LEN), nullable=False, index=True)


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


# ---------------------------------------------------------------------------
# Identity cache, teams
# ---------------------------------------------------------------------------


class PrincipalRecord(Base):
    """Principal cache row (spec section 4): no local user database beyond this."""

    __tablename__ = "principals"
    __table_args__ = (UniqueConstraint("tenant_id", "sub"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    sub: Mapped[str] = mapped_column(String(SUB_LEN))
    person_id: Mapped[str | None] = mapped_column(String(SUB_LEN))
    display_name: Mapped[str | None] = mapped_column(String(255))
    user_name: Mapped[str | None] = mapped_column(String(255))
    external_id: Mapped[str | None] = mapped_column(String(255))
    department: Mapped[str | None] = mapped_column(String(255))
    account_type: Mapped[str] = mapped_column(String(16), default="personal")
    groups: Mapped[list[Any]] = mapped_column(default=list)
    roles: Mapped[list[Any]] = mapped_column(default=list)
    #: Level the identity provider named at the last console sign-in (0 to 4). Tokens
    #: other modules exchange carry no level; their calls use this one (ADR-0091).
    qualification: Mapped[int | None] = mapped_column(SmallInteger)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_seen_at: Mapped[datetime | None]
    deactivated_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created()


class Team(Base):
    """A team (container that owns apps), usually mirrored from an IdP group."""

    __tablename__ = "teams"
    __table_args__ = (UniqueConstraint("tenant_id", "name"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    name: Mapped[str] = mapped_column(String(NAME_LEN))
    display_name: Mapped[str] = mapped_column(String(255))
    external_id: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = _created()


class TeamMember(Base):
    """Membership of a principal in a team."""

    __tablename__ = "team_members"
    __table_args__ = (UniqueConstraint("tenant_id", "team_id", "sub"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))
    sub: Mapped[str] = mapped_column(String(SUB_LEN))
    created_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------------------
# Apps, drafts, commits, releases
# ---------------------------------------------------------------------------


class App(Base):
    """A registered app. ``state`` follows spec section 6.4."""

    __tablename__ = "apps"
    __table_args__ = (UniqueConstraint("tenant_id", "slug"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    slug: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    team: Mapped[str] = mapped_column(String(NAME_LEN))
    state: Mapped[str] = mapped_column(String(16), default="draft")
    created_by: Mapped[str] = mapped_column(String(SUB_LEN))
    forked_from_app_id: Mapped[uuid.UUID | None]
    forked_from_commit: Mapped[str | None] = mapped_column(String(64))
    #: What a copy brought along (``services/provenance.py``): pseudonyms of the authors
    #: and whether an uploaded file is in it. ``None``: no copy, or an older one.
    origin: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    current_release_id: Mapped[uuid.UUID | None]
    tier: Mapped[str | None] = mapped_column(String(1))
    data_class: Mapped[str | None] = mapped_column(String(32))
    reach: Mapped[str] = mapped_column(String(16), default="private")
    criticality: Mapped[str] = mapped_column(String(8), default="low")
    emergency_contact: Mapped[str | None] = mapped_column(String(255))
    seasonal: Mapped[bool] = mapped_column(Boolean, default=False)
    last_used_at: Mapped[datetime | None]
    inactivity_reminders: Mapped[int] = mapped_column(Integer, default=0)
    inactivity_reminded_at: Mapped[datetime | None]
    next_recert_due_at: Mapped[datetime | None]
    frozen_at: Mapped[datetime | None]
    #: Why the app is frozen (``manual``, ``review_rejected``,
    #: ``handover_expired``, ``recertification``). Each resolution lifts only
    #: its own reason; the app stays frozen while any reason remains.
    freeze_reasons: Mapped[list[Any]] = mapped_column(default=list)
    archived_at: Mapped[datetime | None]
    #: Administration forces review of every change (S11), independent of the
    #: manifest's ``metadata.audit_relevant``; only another person may clear it.
    audit_relevant_forced: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    audit_relevant_forced_by: Mapped[str | None] = mapped_column(String(SUB_LEN))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _created()


class AppOwner(Base):
    """Accountable person and deputy of an app (spec section 6.4)."""

    __tablename__ = "app_owners"
    __table_args__ = (
        UniqueConstraint("tenant_id", "app_id", "role"),
        UniqueConstraint("tenant_id", "app_id", "sub"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    sub: Mapped[str] = mapped_column(String(SUB_LEN), index=True)
    role: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = _created()


class AppShare(Base):
    """Who an app is shared with (spec S-09 ``share``, S-13), outside the manifest.

    ``principal`` is the ``sub`` of a named person or the immutable group id of
    ``platform/groups.json`` (never the group's name); ``only_me`` and
    ``organisation`` have none. ``principal_label`` is the display name when
    the share was made, for history only: listings show the current name.
    ``from_team`` marks the group row copied from the manifest's team reach:
    it also admits the team's SCIM members, as the manifest reach did.
    """

    __tablename__ = "app_shares"
    __table_args__ = (
        CheckConstraint(
            "audience_kind IN ('only_me', 'persons', 'idp_group', 'organisation')",
            name="audience_kind",
        ),
        CheckConstraint("role IN ('viewer', 'editor')", name="role"),
        CheckConstraint("state IN ('pending_review', 'active', 'revoked')", name="state"),
        CheckConstraint(
            "(audience_kind IN ('persons', 'idp_group')) = (principal IS NOT NULL)",
            name="principal",
        ),
        CheckConstraint("(state = 'revoked') = (revoked_at IS NOT NULL)", name="revoked"),
        CheckConstraint("NOT from_team OR audience_kind = 'idp_group'", name="from_team"),
        # NULL principals (only_me, organisation) count as equal: one open row each.
        Index(
            "uq_app_shares_open",
            "tenant_id",
            "app_id",
            "audience_kind",
            "principal",
            unique=True,
            postgresql_where=text("state <> 'revoked'"),
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"), index=True)
    audience_kind: Mapped[str] = mapped_column(String(16))
    principal: Mapped[str | None] = mapped_column(String(SUB_LEN))
    principal_label: Mapped[str | None] = mapped_column(String(255))
    from_team: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    #: Copied from the manifest reach: those people could open the app before,
    #: so the row gives no notice and no task "App ansehen" (S-14 no. 6).
    from_manifest: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    role: Mapped[str] = mapped_column(String(8), default="viewer")
    state: Mapped[str] = mapped_column(String(16))
    created_by: Mapped[str] = mapped_column(String(SUB_LEN))
    created_at: Mapped[datetime] = _created()
    activated_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
    revoked_by: Mapped[str | None] = mapped_column(String(SUB_LEN))


class AppCoAuthor(Base):
    """A co-author of an app (S-14 Nr. 2); named on every later commit, grants nothing."""

    __tablename__ = "app_co_authors"
    __table_args__ = (UniqueConstraint("tenant_id", "app_id", "sub"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    sub: Mapped[str] = mapped_column(String(SUB_LEN), index=True)
    added_by: Mapped[str] = mapped_column(String(SUB_LEN))
    created_at: Mapped[datetime] = _created()


class StudioNotice(Base):
    """A notice the gateway delivers: a review result or a share (S-14 no. 5, 6; ADR-0080).

    One row per event. ``payload`` holds what the texts need (version, app
    title, the acting person's name, link) and the recipients: named people
    (``sub``) and group ids, never a group's member list and never the
    reason of a rejection. It is emptied when the gateway reports the
    outcome; the row stays as the record that the event was served.
    ``not_before`` holds people back until their quiet hours end.
    """

    __tablename__ = "studio_notices"
    __table_args__ = (
        CheckConstraint("kind IN ('review_result', 'app_shared')", name="kind"),
        Index("ix_studio_notices_pending", "done_at", "claimed_until"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    #: Who decided the review: the gateway delivers right after that request.
    requested_by: Mapped[str] = mapped_column(String(SUB_LEN))
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    not_before: Mapped[datetime | None]
    claimed_until: Mapped[datetime | None]
    done_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created()


class SharedAppView(Base):
    """A person opened an app shared with them: the task "App ansehen" is done (S-14 no. 6).

    Kept at most 14 days, as long as the task could be listed.
    """

    __tablename__ = "shared_app_views"
    __table_args__ = (UniqueConstraint("tenant_id", "app_id", "sub"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    sub: Mapped[str] = mapped_column(String(SUB_LEN))
    opened_at: Mapped[datetime]


class Draft(Base):
    """A draft line of development: a branch in the app's internal Git repository."""

    __tablename__ = "drafts"
    __table_args__ = (UniqueConstraint("tenant_id", "app_id", "name"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(NAME_LEN))
    head_sha: Mapped[str] = mapped_column(String(64))
    updated_by: Mapped[str] = mapped_column(String(SUB_LEN))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _created()


class Commit(Base):
    """Index of Git commits with the (mutable, erasable) subject of the human author."""

    __tablename__ = "commits"
    __table_args__ = (UniqueConstraint("tenant_id", "app_id", "sha"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    sha: Mapped[str] = mapped_column(String(64))
    parent_sha: Mapped[str | None] = mapped_column(String(64))
    draft: Mapped[str] = mapped_column(String(NAME_LEN))
    author_sub: Mapped[str] = mapped_column(String(SUB_LEN), index=True)
    co_author_subs: Mapped[list[Any]] = mapped_column(default=list)
    message: Mapped[str] = mapped_column(Text, default="")
    via: Mapped[str] = mapped_column(String(16), default="api")
    created_at: Mapped[datetime] = _created()


class Release(Base):
    """An immutable release. Only ``status`` and promotion timestamps change."""

    __tablename__ = "releases"
    __table_args__ = (
        UniqueConstraint("tenant_id", "app_id", "number"),
        Index("ix_releases_tenant_id_digest", "tenant_id", "digest"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(Integer)
    commit_sha: Mapped[str] = mapped_column(String(64))
    digest: Mapped[str] = mapped_column(String(64))
    bundle_digest: Mapped[str] = mapped_column(String(64))
    manifest: Mapped[dict[str, Any]]
    sbom: Mapped[dict[str, Any]]
    check_report: Mapped[dict[str, Any]]
    risk: Mapped[dict[str, Any]]
    diff: Mapped[list[Any]]
    tier: Mapped[str] = mapped_column(String(1))
    data_class: Mapped[str] = mapped_column(String(32))
    approved_scopes: Mapped[list[Any]]
    tool_pins: Mapped[dict[str, Any]]
    prompt_digests: Mapped[dict[str, Any]]
    dependencies: Mapped[dict[str, Any]]
    author_snapshot: Mapped[dict[str, Any]]
    reviewed: Mapped[bool] = mapped_column(Boolean, default=False)
    #: Approved by the author herself (``reviewed`` is set too).
    self_approved: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    sampled: Mapped[bool] = mapped_column(Boolean, default=False)
    promote_on_approval: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(16))
    requested_by: Mapped[str] = mapped_column(String(SUB_LEN))
    previous_release_id: Mapped[uuid.UUID | None]
    #: The earlier release this one restores (spec S-09, S-12); ``None`` otherwise.
    restored_from_release_id: Mapped[uuid.UUID | None]
    promoted_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------------------
# Reviews
# ---------------------------------------------------------------------------


class Review(Base):
    """A review of one release: ``pre`` (blocking), ``post`` or ``sample`` (retrospective)."""

    __tablename__ = "reviews"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    release_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("releases.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(8))
    tier: Mapped[str] = mapped_column(String(1))
    #: Keys of the entries that must be decided; for one approver role its name.
    required_roles: Mapped[list[Any]]
    #: Who may decide each entry, frozen with names (``ApprovalEntry.to_dict``);
    #: empty for reviews of earlier releases, which name roles only.
    entries: Mapped[list[Any]] = mapped_column(default=list, server_default="[]")
    #: Reassignments so far; only decisions of the current round count.
    round: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    #: ``notify`` or ``revert_private`` of the rule; ``None``: the preset decides.
    on_overdue: Mapped[str | None] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    claimed_by: Mapped[str | None] = mapped_column(String(SUB_LEN))
    claimed_at: Mapped[datetime | None]
    due_at: Mapped[datetime]
    overdue_notified_at: Mapped[datetime | None]
    #: Second escalation stage (S2): the preset's fallback roles were notified.
    escalated_at: Mapped[datetime | None]
    closed_at: Mapped[datetime | None]
    #: The version that ran when the review was opened: an approval puts its own version
    #: live only while that one still runs. ``None``: none ran, or an older review.
    running_release_id: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = _created()


class ReviewDecision(Base):
    """One approval or rejection under one approver role."""

    __tablename__ = "review_decisions"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    review_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("reviews.id", ondelete="CASCADE"))
    approver_sub: Mapped[str] = mapped_column(String(SUB_LEN))
    role: Mapped[str] = mapped_column(String(32))
    decision: Mapped[str] = mapped_column(String(8))
    round: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    #: The author approved her own version (the platform's four eyes are off).
    self_approval: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    reason: Mapped[str | None] = mapped_column(Text)
    delegated_from: Mapped[str | None] = mapped_column(String(SUB_LEN))
    created_at: Mapped[datetime] = _created()


class ReviewDelegation(Base):
    """Delegation of one approver role on one review to another person."""

    __tablename__ = "review_delegations"
    __table_args__ = (UniqueConstraint("tenant_id", "review_id", "role", "to_sub"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    review_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("reviews.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(32))
    from_sub: Mapped[str] = mapped_column(String(SUB_LEN))
    to_sub: Mapped[str] = mapped_column(String(SUB_LEN))
    created_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------------------
# Qualification, notifications
# ---------------------------------------------------------------------------


class QualificationEvidence(Base):
    """Stored evidence: exactly level, achieved_at, source, module_version, valid_until.

    ``signature`` is an HMAC over these fields plus tenant and subject (the
    signed attribute store); rows whose signature does not verify are ignored.
    ``reminded_days`` is notification state (30/7 days), not learning data.
    """

    __tablename__ = "qualification_evidence"
    __table_args__ = (Index("ix_qualification_evidence_tenant_sub", "tenant_id", "sub"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    sub: Mapped[str] = mapped_column(String(SUB_LEN))
    level: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(16))
    achieved_at: Mapped[datetime]
    valid_until: Mapped[datetime | None]
    module_version: Mapped[str | None] = mapped_column(String(64))
    signature: Mapped[str] = mapped_column(String(64))
    reminded_days: Mapped[int | None] = mapped_column(Integer)
    revoked_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created()


class Notification(Base):
    """In-platform notification. App-related wording only; never states personal reasons."""

    __tablename__ = "notifications"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    recipient_sub: Mapped[str | None] = mapped_column(String(SUB_LEN), index=True)
    recipient_role: Mapped[str | None] = mapped_column(String(32), index=True)
    #: Directory group id; its members read the notice.
    recipient_group: Mapped[str | None] = mapped_column(String(255), index=True)
    kind: Mapped[str] = mapped_column(String(48))
    app_id: Mapped[uuid.UUID | None]
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)
    read_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------------------
# Inventory, lifecycle
# ---------------------------------------------------------------------------


class LegacyTool(Base):
    """A tool that is not hosted on papaia Studio (spreadsheet, desktop DB, low-code app, ...)."""

    __tablename__ = "legacy_tools"
    __table_args__ = (UniqueConstraint("tenant_id", "name"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(24))
    location: Mapped[str] = mapped_column(String(500))
    team: Mapped[str] = mapped_column(String(NAME_LEN))
    accountable_sub: Mapped[str] = mapped_column(String(SUB_LEN))
    deputy_sub: Mapped[str | None] = mapped_column(String(SUB_LEN))
    data_class: Mapped[str] = mapped_column(String(32))
    purpose: Mapped[str] = mapped_column(Text, default="")
    criticality: Mapped[str] = mapped_column(String(8), default="low")
    target_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), default="active")
    decommission_evidence: Mapped[str | None] = mapped_column(Text)
    migrated_to_app_id: Mapped[uuid.UUID | None]
    next_recert_due_at: Mapped[datetime | None]
    created_by: Mapped[str] = mapped_column(String(SUB_LEN))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _created()


class HandoverTask(Base):
    """Ownership handover after leaver/mover events or lapsed qualification."""

    __tablename__ = "handover_tasks"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    app_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    legacy_tool_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("legacy_tools.id", ondelete="CASCADE")
    )
    from_sub: Mapped[str] = mapped_column(String(SUB_LEN))
    team: Mapped[str] = mapped_column(String(NAME_LEN))
    trigger: Mapped[str] = mapped_column(String(16))
    deadline: Mapped[datetime]
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    completed_by: Mapped[str | None] = mapped_column(String(SUB_LEN))
    completed_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created()


class Recertification(Base):
    """A due recertification of an app or legacy tool (G/T yearly, H/K half-yearly)."""

    __tablename__ = "recertifications"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    app_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    legacy_tool_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("legacy_tools.id", ondelete="CASCADE")
    )
    due_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    answers: Mapped[dict[str, Any]] = mapped_column(default=dict)
    confirmed_by: Mapped[str | None] = mapped_column(String(SUB_LEN))
    confirmed_at: Mapped[datetime | None]
    escalated_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created()


class AppUsageDaily(Base):
    """Aggregated daily usage reported by the gateway (no per-user data)."""

    __tablename__ = "app_usage_daily"
    __table_args__ = (UniqueConstraint("tenant_id", "app_id", "day"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    day: Mapped[date] = mapped_column(Date)
    calls: Mapped[int] = mapped_column(BigInteger, default=0)
    distinct_users: Mapped[int] = mapped_column(Integer, default=0)
    #: LLM tokens consumed by the app on that day (quota usage, ADR-0023).
    llm_tokens: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")


# ---------------------------------------------------------------------------
# Catalog
# ---------------------------------------------------------------------------


class Connector(Base):
    """A registered connector (MCP server or data-view backend)."""

    __tablename__ = "connectors"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name"),
        Index("ix_connectors_tenant_origin", "tenant_id", "origin"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    name: Mapped[str] = mapped_column(String(NAME_LEN))
    url: Mapped[str] = mapped_column(String(1000))
    transport: Mapped[str] = mapped_column(String(32), default="streamable_http")
    auth_mode: Mapped[str] = mapped_column(String(32))
    audience: Mapped[str] = mapped_column(String(255))
    location: Mapped[str] = mapped_column(String(16), default="local")
    processor_agreement: Mapped[bool] = mapped_column(Boolean, default=False)
    #: ``token_exchange`` (secret *references* only), ``timeout_seconds``,
    #: ``context_assertion`` (S1) and ``document_classification`` (S4).
    config: Mapped[dict[str, Any]] = mapped_column(default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    #: Knowledge-map source id (KM-4); informational, changes no data flow.
    knowledge_source: Mapped[str | None] = mapped_column(String(128))
    #: Where the entry came from: ``platform:<addon>/<id>@<version>`` when it
    #: was connected from the platform services catalogue (ADR-0070), ``None``
    #: when registered by hand. The ``source`` kill level matches on it.
    origin: Mapped[str | None] = mapped_column(String(255))
    #: Who decides about the source's data: ``person:<sub>`` or ``group:<name>``.
    data_owner: Mapped[str | None] = mapped_column(String(300))
    #: ``active`` or ``pending_creation`` (B-4EYES, ADR-0035).
    state: Mapped[str] = mapped_column(String(24), default="active", server_default="active")
    created_by: Mapped[str] = mapped_column(String(SUB_LEN))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _created()


class OfferedSource(Base):
    """An entry of the platform catalog, offered as a connection (S-03, ADR-0070).

    An offer grants nothing: connecting it creates a connector proposal.
    ``state`` is ``offered`` while the catalog lists the entry and
    ``missing`` once a valid catalog no longer does.
    """

    __tablename__ = "offered_sources"
    __table_args__ = (UniqueConstraint("tenant_id", "source_id"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    source_id: Mapped[str] = mapped_column(String(128))
    #: Add-on name or ``core:<profile>``.
    provider: Mapped[str] = mapped_column(String(70))
    version: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(24))
    #: The catalog entry as rendered (no secrets: the contract has none).
    entry: Mapped[dict[str, Any]] = mapped_column(default=dict)
    #: ``sha256:<hex>`` of the entry; approvals bound to an entry bind to it.
    content_hash: Mapped[str] = mapped_column(String(71))
    consumable: Mapped[bool] = mapped_column(Boolean, default=False)
    state: Mapped[str] = mapped_column(String(16), default="offered")
    first_seen_at: Mapped[datetime] = _created()
    last_seen_at: Mapped[datetime] = _created()
    missing_since: Mapped[datetime | None]


class ConnectorTool(Base):
    """A pinned connector tool with its schema hash and drift state."""

    __tablename__ = "connector_tools"
    __table_args__ = (UniqueConstraint("tenant_id", "connector_id", "name"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    connector_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("connectors.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(NAME_LEN))
    access: Mapped[str] = mapped_column(String(8), default="read")
    data_class: Mapped[str] = mapped_column(String(32))
    required_groups: Mapped[list[Any]] = mapped_column(default=list)
    input_schema: Mapped[dict[str, Any]] = mapped_column(default=dict)
    description: Mapped[str | None] = mapped_column(Text)
    output_schema: Mapped[dict[str, Any] | None] = mapped_column()
    #: ``sha256:<hex>`` over the wire definition (ADR-0016), same function as the gateway.
    schema_hash: Mapped[str] = mapped_column(String(PIN_LEN))
    pinned_by: Mapped[str] = mapped_column(String(SUB_LEN))
    pinned_at: Mapped[datetime] = _created()
    observed_schema_hash: Mapped[str | None] = mapped_column(String(PIN_LEN))
    observed_at: Mapped[datetime | None]
    drift: Mapped[bool] = mapped_column(Boolean, default=False)
    missing: Mapped[bool] = mapped_column(Boolean, default=False)
    #: A weakening of ``access``, ``data_class`` or ``required_groups``
    #: proposed by a connector administrator, waiting for a data owner (four
    #: eyes, threat model A23). The effective values above stay unchanged.
    pending_change: Mapped[dict[str, Any] | None] = mapped_column()
    pending_by: Mapped[str | None] = mapped_column(String(SUB_LEN))
    pending_at: Mapped[datetime | None]
    #: Definition the gateway last observed for a drifted tool (``description``,
    #: ``input_schema``, ``output_schema``), so ``:pin`` can adopt it as is.
    observed_definition: Mapped[dict[str, Any] | None] = mapped_column()


class DataView(Base):
    """An admin-curated data view (ADR-0006)."""

    __tablename__ = "data_views"
    __table_args__ = (UniqueConstraint("tenant_id", "name"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    name: Mapped[str] = mapped_column(String(NAME_LEN))
    #: ``source``, ``query``, ``columns``, ``k_column``, ``max_rows``, ``rows_path``.
    definition: Mapped[dict[str, Any]] = mapped_column(default=dict)
    params: Mapped[dict[str, Any]] = mapped_column(default=dict)
    result_schema: Mapped[dict[str, Any]] = mapped_column(default=dict)
    data_class: Mapped[str] = mapped_column(String(32))
    owner_sub: Mapped[str] = mapped_column(String(SUB_LEN))
    purpose: Mapped[str] = mapped_column(Text)
    aggregating: Mapped[bool] = mapped_column(Boolean, default=False)
    k_min: Mapped[int | None] = mapped_column(Integer)
    required_groups: Mapped[list[Any]] = mapped_column(default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _created()


class DataSource(Base):
    """Where data views run; credentials are secret references resolved by the gateway."""

    __tablename__ = "data_sources"
    __table_args__ = (UniqueConstraint("tenant_id", "name"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    name: Mapped[str] = mapped_column(String(NAME_LEN))
    kind: Mapped[str] = mapped_column(String(16))
    dsn_ref: Mapped[str | None] = mapped_column(String(1100))
    base_url: Mapped[str | None] = mapped_column(String(2048))
    credential_ref: Mapped[str | None] = mapped_column(String(1100))
    pool_max_size: Mapped[int] = mapped_column(Integer, default=4)
    statement_timeout_ms: Mapped[int] = mapped_column(Integer, default=15_000)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    #: ``service``, ``user_context`` or ``user_token`` (S5, ADR-0039).
    identity: Mapped[str] = mapped_column(String(16), default="service", server_default="service")
    #: Kind-specific settings without secrets: ``user_context``,
    #: ``token_exchange``, ``dialect``, ``path``, ``format``, ``encoding``,
    #: ``delimiter``, ``decimal``, ``dataset_id`` (M7, S5, C3, C9; OData dialect).
    options: Mapped[dict[str, Any]] = mapped_column(default=dict, server_default="{}")
    #: ``active`` or ``pending_creation`` (B-4EYES, ADR-0035).
    state: Mapped[str] = mapped_column(String(24), default="active", server_default="active")
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _created()


class LlmModel(Base):
    """A logical model alias in the LLM catalog."""

    __tablename__ = "llm_models"
    __table_args__ = (UniqueConstraint("tenant_id", "alias"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    alias: Mapped[str] = mapped_column(String(NAME_LEN))
    #: Backends in preference order: ``id``, ``base_url``, ``model``, ``api_key_ref``,
    #: ``location``, ``max_class``, ``images`` (only when true). ``location``/``max_class``
    #: below mirror the first one.
    backends: Mapped[list[Any]] = mapped_column(default=list)
    location: Mapped[str] = mapped_column(String(16))
    max_class: Mapped[str] = mapped_column(String(32))
    required_groups: Mapped[list[Any]] = mapped_column(default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    #: ``active`` or ``pending_creation`` (B-4EYES, ADR-0035).
    state: Mapped[str] = mapped_column(String(24), default="active", server_default="active")
    created_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------------------
# Kill switches, policies
# ---------------------------------------------------------------------------


class KillSwitch(Base):
    """A kill switch at one level of the hierarchy (spec section 6.5)."""

    __tablename__ = "kill_switches"
    __table_args__ = (Index("ix_kill_switches_tenant_active", "tenant_id", "active"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    level: Mapped[str] = mapped_column(String(16))
    target: Mapped[str] = mapped_column(String(300))
    reason: Mapped[str] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(SUB_LEN))
    confirmed_by: Mapped[str | None] = mapped_column(String(SUB_LEN))
    confirmed_at: Mapped[datetime | None]
    escalated_at: Mapped[datetime | None]
    lifted_by: Mapped[str | None] = mapped_column(String(SUB_LEN))
    lifted_at: Mapped[datetime | None]
    lift_reason: Mapped[str | None] = mapped_column(Text)
    #: Open request to lift (KE-15): a different person completes it.
    lift_requested_by: Mapped[str | None] = mapped_column(String(SUB_LEN))
    lift_requested_at: Mapped[datetime | None]
    lift_request_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()


class KillSwitchState(Base):
    """Monotonic per-tenant version of the kill-switch set (row lock serialises writers)."""

    __tablename__ = "kill_switch_state"

    tenant_id: Mapped[str] = mapped_column(String(TENANT_LEN), primary_key=True)
    version: Mapped[int] = mapped_column(BigInteger, default=0)
    #: Bumped on every change that alters a policy bundle or a resolved release;
    #: gateways drop their caches when it moves (ADR-0016).
    policy_version: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")


class PolicyVersion(Base):
    """A versioned policy document (preset); activation needs an approval."""

    __tablename__ = "policy_versions"
    __table_args__ = (UniqueConstraint("tenant_id", "kind", "version"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    kind: Mapped[str] = mapped_column(String(16))
    version: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(NAME_LEN))
    content: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="proposed")
    proposed_by: Mapped[str] = mapped_column(String(SUB_LEN))
    decided_by: Mapped[str | None] = mapped_column(String(SUB_LEN))
    decided_at: Mapped[datetime | None]
    decision_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------------------
# Governance trail
# ---------------------------------------------------------------------------


class TrailEvent(Base):
    """Append-only, hash-chained governance event (spec section 7)."""

    __tablename__ = "trail_events"
    __table_args__ = (
        UniqueConstraint("tenant_id", "seq"),
        Index("ix_trail_events_tenant_type", "tenant_id", "event_type"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    seq: Mapped[int] = mapped_column(BigInteger)
    event_type: Mapped[str] = mapped_column(String(48))
    actor: Mapped[str | None] = mapped_column(String(64))
    occurred_at: Mapped[datetime]
    body: Mapped[dict[str, Any]]
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class TrailActorMapping(Base):
    """Pseudonym -> subject, encrypted with the separate mapping key (crypto-shredding)."""

    __tablename__ = "trail_actor_mappings"
    __table_args__ = (UniqueConstraint("tenant_id", "pseudonym", "key_id"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    pseudonym: Mapped[str] = mapped_column(String(64))
    key_id: Mapped[str] = mapped_column(String(64))
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = _created()


class TrailAnchor(Base):
    """Daily anchor (last hash of the day) exported to syslog/SIEM."""

    __tablename__ = "trail_anchors"
    __table_args__ = (UniqueConstraint("tenant_id", "day"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    day: Mapped[date] = mapped_column(Date)
    seq: Mapped[int] = mapped_column(BigInteger)
    hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = _created()


class TrailExportPosition(Base):
    """Last trail event per tenant the SIEM acknowledged (at-least-once export, ADR-0068)."""

    __tablename__ = "trail_export_positions"
    __table_args__ = (UniqueConstraint("tenant_id", "sink"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    sink: Mapped[str] = mapped_column(String(32))
    last_seq: Mapped[int] = mapped_column(BigInteger)
    updated_at: Mapped[datetime]


# ---------------------------------------------------------------------------
# Data subjects
# ---------------------------------------------------------------------------


class SubjectRequest(Base):
    """GDPR Art. 15/17 request. Identifiers are encrypted; results hold row keys only."""

    __tablename__ = "subject_requests"
    __table_args__ = (
        UniqueConstraint("tenant_id", "reference"),
        Index("ix_subject_requests_tenant_subject", "tenant_id", "subject_sub"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    reference: Mapped[str] = mapped_column(String(120))
    #: ``access`` (Art. 15) or ``erasure`` (Art. 17).
    kind: Mapped[str] = mapped_column(String(16), default="access", server_default="access")
    status: Mapped[str] = mapped_column(String(24), default="searched")
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    identifiers_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    results: Mapped[list[Any]] = mapped_column(default=list)
    created_by: Mapped[str] = mapped_column(String(SUB_LEN))
    export_approved_by: Mapped[str | None] = mapped_column(String(SUB_LEN))
    export_approved_at: Mapped[datetime | None]
    erasure_requested_by: Mapped[str | None] = mapped_column(String(SUB_LEN))
    erasure_requested_at: Mapped[datetime | None]
    erasure_approved_by: Mapped[str | None] = mapped_column(String(SUB_LEN))
    rejected_by: Mapped[str | None] = mapped_column(String(SUB_LEN))
    rejected_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    #: ``coordinator`` or ``self`` (S10: filed by the person about themselves).
    origin: Mapped[str] = mapped_column(
        String(16), default="coordinator", server_default="coordinator"
    )
    #: The person's own subject for ``origin = self`` (status view, no decryption).
    subject_sub: Mapped[str | None] = mapped_column(String(SUB_LEN))
    #: Optional note of a self-service request (the person's own words).
    note: Mapped[str | None] = mapped_column(Text)
    #: The reason a coordinator gave with the decision (ADR-0100). Written for the
    #: person: only their own "My data" and export show it.
    answer: Mapped[str | None] = mapped_column(Text)
    #: Rows of the platform's own lists of the person the search found, as
    #: ``[{"table": ..., "ids": [...]}]`` (references only, ``erasure.OWN_LISTS``).
    own_lists: Mapped[list[Any]] = mapped_column(default=list, server_default="[]")
    #: Accounts the identifiers named. 0 means that ``own_lists`` is empty because nobody
    #: was recognised; ``None`` for corrections and for requests from before ADR-0100.
    matched_accounts: Mapped[int | None]
    created_at: Mapped[datetime] = _created()


class DeletionJournalEntry(Base):
    """What was erased (app, table, row keys), never the content. Re-applied after restore."""

    __tablename__ = "deletion_journal"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("subject_requests.id", ondelete="RESTRICT")
    )
    app_id: Mapped[uuid.UUID]
    schema_name: Mapped[str] = mapped_column(String(63))
    table_name: Mapped[str] = mapped_column(String(63))
    row_keys: Mapped[list[Any]]
    executed_by: Mapped[str] = mapped_column(String(64))
    executed_at: Mapped[datetime]
    reapplied_at: Mapped[datetime | None]


class ErasureApplied(Base):
    """Highest erasure journal ``seq`` this database has applied (sicherheit §4.9).

    Written in the transaction of every journaled deletion and of every line
    ``erasure-replay`` applies again; the start check compares it with the
    journal at the backup target. It only rises.
    """

    __tablename__ = "erasure_applied"
    __table_args__ = (CheckConstraint("seq >= 0", name="seq"),)

    module: Mapped[str] = mapped_column(String(40), primary_key=True)
    seq: Mapped[int] = mapped_column(BigInteger)
    applied_at: Mapped[datetime]


# ---------------------------------------------------------------------------
# Security events, information flow, problem reports
# ---------------------------------------------------------------------------


class SecurityEvent(Base):
    """A security-relevant observation: denial burst, bridge event, anomaly (spec section 7).

    Reported by the gateway (pseudonymous actor, never payloads or arguments)
    or raised by the control plane itself. ``details`` holds only the closed
    set of keys documented in ADR-0023.
    """

    __tablename__ = "security_events"
    __table_args__ = (
        Index("ix_security_events_tenant_occurred", "tenant_id", "occurred_at"),
        Index("ix_security_events_tenant_kind", "tenant_id", "kind"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = mapped_column(String(TENANT_LEN), nullable=False)
    occurred_at: Mapped[datetime]
    source: Mapped[str] = mapped_column(String(16))
    kind: Mapped[str] = mapped_column(String(64))
    severity: Mapped[str] = mapped_column(String(16))
    reason_code: Mapped[str | None] = mapped_column(String(48))
    app_id: Mapped[uuid.UUID | None]
    release_id: Mapped[str | None] = mapped_column(String(128))
    scope: Mapped[str | None] = mapped_column(String(300))
    data_class: Mapped[str | None] = mapped_column(String(32))
    sink: Mapped[str | None] = mapped_column(String(16))
    actor_pseudonym: Mapped[str | None] = mapped_column(String(64))
    count: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    details: Mapped[dict[str, Any]] = mapped_column(default=dict, server_default="{}")
    #: Automatic response taken on arrival (``notify``, ``freeze``, ``kill``).
    response: Mapped[str | None] = mapped_column(String(16))
    acknowledged_by: Mapped[str | None] = mapped_column(String(SUB_LEN))
    acknowledged_at: Mapped[datetime | None]
    ack_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()


class FlowObservation(Base):
    """Daily count of labelled data reaching one sink of one app (information flow)."""

    __tablename__ = "flow_observations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "app_id", "day", "sink", "target", "source_class"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    release_id: Mapped[str | None] = mapped_column(String(128))
    day: Mapped[date] = mapped_column(Date)
    source_class: Mapped[str] = mapped_column(String(32))
    sink: Mapped[str] = mapped_column(String(16))
    target: Mapped[str] = mapped_column(String(300), default="", server_default="")
    allowed: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    denied: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    updated_at: Mapped[datetime]


class ProblemReport(Base):
    """A problem report from the frame bar; the message is encrypted with the data key."""

    __tablename__ = "problem_reports"
    __table_args__ = (UniqueConstraint("tenant_id", "support_code"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    release_id: Mapped[uuid.UUID | None]
    category: Mapped[str] = mapped_column(String(24))
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    message_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    inner_path: Mapped[str | None] = mapped_column(String(512))
    support_code: Mapped[str] = mapped_column(String(24))
    reporter_pseudonym: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="open")
    resolved_by: Mapped[str | None] = mapped_column(String(SUB_LEN))
    resolved_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------------------
# Configuration as code, quotas, previews
# ---------------------------------------------------------------------------


class ConfigDocument(Base):
    """A configuration document of a collection without a dedicated table (ADR-0023)."""

    __tablename__ = "config_documents"
    __table_args__ = (UniqueConstraint("tenant_id", "collection", "name"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    collection: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(128))
    spec: Mapped[dict[str, Any]]
    content_hash: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_by: Mapped[str] = mapped_column(String(SUB_LEN))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime]


class ConfigChange(Base):
    """A configuration change waiting for an approval (four eyes)."""

    __tablename__ = "config_changes"
    __table_args__ = (Index("ix_config_changes_tenant_status", "tenant_id", "status"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = mapped_column(String(TENANT_LEN), nullable=False)
    collection: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(128))
    spec: Mapped[dict[str, Any]]
    diff: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    proposed_by: Mapped[str] = mapped_column(String(SUB_LEN))
    decided_by: Mapped[str | None] = mapped_column(String(SUB_LEN))
    decided_at: Mapped[datetime | None]
    decision_reason: Mapped[str | None] = mapped_column(Text)
    #: Partial approvals of a change that needs more than one (ADR-0070: a
    #: second administrator and the data owner): ``[{"sub", "as", "at"}]``.
    approvals: Mapped[list[Any]] = mapped_column(default=list)
    created_at: Mapped[datetime] = _created()


class AppStorageUsage(Base):
    """What an app keeps, as the gateway last reported it (ADR-0118)."""

    __tablename__ = "app_storage_usage"

    app_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("apps.id", ondelete="CASCADE"), primary_key=True
    )
    tenant_id: Mapped[str] = _tenant()
    store_rows: Mapped[int] = mapped_column(BigInteger)
    file_bytes: Mapped[int] = mapped_column(BigInteger)
    reported_at: Mapped[datetime]


class FileSafetyReport(Base):
    """How the gateway handles picked files, as it last reported (ADR-0117)."""

    __tablename__ = "file_safety_reports"

    tenant_id: Mapped[str] = mapped_column(String(TENANT_LEN), primary_key=True)
    max_bytes: Mapped[int] = mapped_column(BigInteger)
    #: Groups of permitted types (``pdf``, ``image``, ``text``, ``office``).
    kinds: Mapped[list[Any]]
    #: Name of the configured scanner (``clamav``); ``None`` without one.
    scanner: Mapped[str | None] = mapped_column(String(32))
    scanner_required: Mapped[bool] = mapped_column(Boolean)
    reported_at: Mapped[datetime]


class Quota(Base):
    """An LLM token budget for one app, one team, or the default for all of them."""

    __tablename__ = "quotas"
    __table_args__ = (UniqueConstraint("tenant_id", "scope", "target", "kind"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    scope: Mapped[str] = mapped_column(String(16))
    target: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(24))
    limit_value: Mapped[int | None] = mapped_column(BigInteger)
    period: Mapped[str] = mapped_column(String(8))
    updated_by: Mapped[str] = mapped_column(String(SUB_LEN))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime]


class Preview(Base):
    """A short-lived build of a draft commit for the builder preview."""

    __tablename__ = "previews"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    draft: Mapped[str] = mapped_column(String(NAME_LEN))
    commit_sha: Mapped[str] = mapped_column(String(64))
    digest: Mapped[str] = mapped_column(String(64))
    manifest: Mapped[dict[str, Any]]
    created_by: Mapped[str] = mapped_column(String(SUB_LEN))
    expires_at: Mapped[datetime]
    created_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------------------
# HTTP plumbing
# ---------------------------------------------------------------------------


class IdempotencyRecord(Base):
    """Stored response for an ``Idempotency-Key`` (per tenant and principal)."""

    __tablename__ = "idempotency_records"
    __table_args__ = (UniqueConstraint("tenant_id", "principal_sub", "key"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    principal_sub: Mapped[str] = mapped_column(String(SUB_LEN))
    key: Mapped[str] = mapped_column(String(255))
    request_hash: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(8), default="pending")
    status_code: Mapped[int | None] = mapped_column(Integer)
    response_body: Mapped[bytes | None] = mapped_column(LargeBinary)
    response_content_type: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------------------
# Release 0.2: revocation feed, works council, deputies, kiosks, imports
# ---------------------------------------------------------------------------

#: Global sequence of the revocation feed (one read position per gateway, all tenants).
REVOCATION_SEQUENCE = Sequence("subject_revocations_seq", metadata=Base.metadata)


class SubjectRevocation(Base):
    """One entry of the revocation feed the gateway polls (M6, ADR-0036)."""

    __tablename__ = "subject_revocations"
    __table_args__ = (Index("ix_subject_revocations_tenant_sub", "tenant_id", "sub"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    seq: Mapped[int] = mapped_column(
        BigInteger,
        REVOCATION_SEQUENCE,
        server_default=REVOCATION_SEQUENCE.next_value(),
        unique=True,
    )
    sub: Mapped[str] = mapped_column(String(SUB_LEN))
    kind: Mapped[str] = mapped_column(String(24))
    sid: Mapped[str | None] = mapped_column(String(255))
    device_id: Mapped[uuid.UUID | None]
    reason: Mapped[str] = mapped_column(String(32))
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = _created()


class WcFeedItem(Base):
    """A works-council feed item for one release (M8, ADR-0040)."""

    __tablename__ = "wc_feed_items"
    __table_args__ = (
        UniqueConstraint("tenant_id", "release_id"),
        Index("ix_wc_feed_items_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    release_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("releases.id", ondelete="CASCADE"))
    category: Mapped[str] = mapped_column(String(16))
    purpose_category: Mapped[str] = mapped_column(String(64))
    summary: Mapped[dict[str, Any]]
    status: Mapped[str] = mapped_column(String(24))
    objection_deadline: Mapped[datetime | None]
    carried_from: Mapped[uuid.UUID | None]
    published_at: Mapped[datetime]
    decided_at: Mapped[datetime | None]
    agreement_ref: Mapped[str | None] = mapped_column(String(200))
    deadline_notified_at: Mapped[datetime | None]

    @property
    def created_at(self) -> datetime:
        """Pagination key (feed items are ordered by publication)."""
        return self.published_at


class WcObjection(Base):
    """An objection of the works council against a feed item."""

    __tablename__ = "wc_objections"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("wc_feed_items.id", ondelete="CASCADE"))
    raised_by: Mapped[str] = mapped_column(String(SUB_LEN))
    reason: Mapped[str] = mapped_column(Text)
    raised_at: Mapped[datetime]
    withdrawn_at: Mapped[datetime | None]
    withdrawn_by: Mapped[str | None] = mapped_column(String(SUB_LEN))


class WcDigestSubscription(Base):
    """Mail digest settings of one works-council member (M8, ADR-0056).

    The address comes from the IdP (verified only) with a works-council
    request and is sealed with the data encryption key; the job deletes the
    row when the person loses the role or is deactivated. ``announced_until``
    is the publication time up to which new items were announced, so an
    announcement never repeats and a new member is not flooded with old items.
    """

    __tablename__ = "wc_digest_subscriptions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "sub"),
        CheckConstraint("cadence IN ('weekly', 'daily')", name="cadence"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    sub: Mapped[str] = mapped_column(String(SUB_LEN))
    address_nonce: Mapped[bytes | None] = mapped_column(LargeBinary)
    address_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    idp_locale: Mapped[str | None] = mapped_column(String(16))
    locale: Mapped[str | None] = mapped_column(String(2))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    cadence: Mapped[str] = mapped_column(String(8), default="weekly", server_default="weekly")
    immediate: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    announced_until: Mapped[datetime]
    last_sent_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _created()


class WcDigestMail(Base):
    """A composed digest mail waiting for the gateway (outbox, ADR-0056).

    Unique per member and period key, so replicas never compose a mail twice.
    Address and text are dropped as soon as the mail is delivered or given up;
    the row stays as the record that the period was served.
    """

    __tablename__ = "wc_digest_mails"
    __table_args__ = (
        UniqueConstraint("tenant_id", "sub", "period_key"),
        Index("ix_wc_digest_mails_pending", "delivered_at", "failed_at"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    sub: Mapped[str] = mapped_column(String(SUB_LEN))
    period_key: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(16))
    locale: Mapped[str] = mapped_column(String(2))
    item_count: Mapped[int] = mapped_column(Integer)
    address_nonce: Mapped[bytes | None] = mapped_column(LargeBinary)
    address_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    subject: Mapped[str | None] = mapped_column(String(200))
    body: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    claimed_until: Mapped[datetime | None]
    delivered_at: Mapped[datetime | None]
    failed_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created()


class ReviewerDeputy(Base):
    """A deputy a person named for some approver roles and a period (S2)."""

    __tablename__ = "reviewer_deputies"
    __table_args__ = (
        CheckConstraint("principal_sub <> deputy_sub", name="distinct"),
        CheckConstraint("valid_until > valid_from", name="order"),
        # The longest period is a customer setting checked by the API (ADR-0074,
        # migration 0021), not a constraint with a fixed number.
        Index("ix_reviewer_deputies_tenant_principal", "tenant_id", "principal_sub"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    principal_sub: Mapped[str] = mapped_column(String(SUB_LEN))
    deputy_sub: Mapped[str] = mapped_column(String(SUB_LEN))
    roles: Mapped[list[Any]]
    valid_from: Mapped[datetime]
    valid_until: Mapped[datetime]
    created_at: Mapped[datetime] = _created()


class KioskDevice(Base):
    """A registered kiosk or shift terminal (S9, ADR-0042); secrets stored as hashes only."""

    __tablename__ = "kiosk_devices"
    __table_args__ = (
        CheckConstraint("idle_seconds >= 30 AND idle_seconds <= 600", name="idle"),
        CheckConstraint("max_session_minutes >= 5 AND max_session_minutes <= 720", name="session"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    name: Mapped[str] = mapped_column(String(120))
    location: Mapped[str] = mapped_column(String(200))
    allowed_app_ids: Mapped[list[Any]]
    idle_seconds: Mapped[int] = mapped_column(Integer)
    max_session_minutes: Mapped[int] = mapped_column(Integer)
    allow_export: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    secret_hash: Mapped[str | None] = mapped_column(String(64))
    enrolment_code_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    enrolment_expires_at: Mapped[datetime | None]
    created_by: Mapped[str] = mapped_column(String(SUB_LEN))
    created_at: Mapped[datetime] = _created()
    revoked_at: Mapped[datetime | None]


class BundleImport(Base):
    """A ZIP or folder import into a draft (M5, ADR-0038)."""

    __tablename__ = "bundle_imports"

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    draft: Mapped[str] = mapped_column(String(NAME_LEN))
    commit_sha: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(String(SUB_LEN))
    archive_sha256: Mapped[str] = mapped_column(String(64))
    file_count: Mapped[int] = mapped_column(Integer)
    fixes: Mapped[list[Any]]
    created_at: Mapped[datetime] = _created()


class AppCatalogOrigin(Base):
    """Where a taken-over app came from: catalog, app, version and bundle hash (ADR-0116).

    ``base_commit`` is the commit the catalog's files arrived in (the take-over
    or the last applied update); a version whose files equal that commit is
    "unchanged". The row goes with the app.
    """

    __tablename__ = "app_catalog_origins"
    __table_args__ = (UniqueConstraint("app_id"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    catalog_id: Mapped[str] = mapped_column(String(NAME_LEN))
    catalog_name: Mapped[str] = mapped_column(String(120))
    entry_id: Mapped[str] = mapped_column(String(NAME_LEN))
    version: Mapped[str] = mapped_column(String(64))
    bundle_sha256: Mapped[str] = mapped_column(String(64))
    base_commit: Mapped[str] = mapped_column(String(64))
    installed_by: Mapped[str] = mapped_column(String(SUB_LEN))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _created()


class AppCatalogSnapshot(Base):
    """The last good copy of a catalog source and the state of fetching it (ADR-0119).

    ``index_json`` and ``signature`` are the raw bytes that verified; they are
    verified again against the source's current keys whenever they are read,
    so removing a key withdraws the copy at once. ``problem`` is the last
    refusal or failure, kept beside the last good copy.
    """

    __tablename__ = "app_catalog_snapshots"
    __table_args__ = (
        CheckConstraint(
            "received_via IS NULL OR received_via IN ('fetch', 'import')", name="received_via"
        ),
    )

    tenant_id: Mapped[str] = mapped_column(String(TENANT_LEN), primary_key=True)
    source: Mapped[str] = mapped_column(String(128), primary_key=True)
    index_json: Mapped[bytes | None] = mapped_column(LargeBinary)
    signature: Mapped[bytes | None] = mapped_column(LargeBinary)
    index_sha256: Mapped[str | None] = mapped_column(String(64))
    serial: Mapped[int | None] = mapped_column(BigInteger)
    key_id: Mapped[str | None] = mapped_column(String(16))
    received_via: Mapped[str | None] = mapped_column(String(8))
    etag: Mapped[str | None] = mapped_column(String(256))
    url: Mapped[str | None] = mapped_column(String(500))
    verified_at: Mapped[datetime | None]
    checked_at: Mapped[datetime | None]
    problem: Mapped[str | None] = mapped_column(String(64))
    problem_at: Mapped[datetime | None]
    next_fetch_at: Mapped[datetime | None]
    lease_until: Mapped[datetime | None]
    requested_at: Mapped[datetime | None]


class AppCatalogBundle(Base):
    """A bundle of a fetched or imported catalog, by its SHA-256 (ADR-0119)."""

    __tablename__ = "app_catalog_bundles"

    tenant_id: Mapped[str] = mapped_column(String(TENANT_LEN), primary_key=True)
    source: Mapped[str] = mapped_column(String(128), primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    size: Mapped[int] = mapped_column(BigInteger)
    stored_at: Mapped[datetime]


class TenantBranding(Base):
    """Name, tagline, logo and accent colour of the console (ADR-0059); one row per tenant.

    ``tagline`` ``None`` means the default line, an empty string hides it. The
    logo is stored inline: it is at most 512 KiB and read rarely (its URL
    carries the content hash, so browsers cache it). A proposed logo waits in
    ``pending_logo*`` until it is approved (ADR-0030).
    """

    __tablename__ = "tenant_branding"
    __table_args__ = (
        UniqueConstraint("tenant_id"),
        CheckConstraint("accent IN ('gold', 'blue', 'custom')", name="accent"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = mapped_column(String(TENANT_LEN), nullable=False)
    name: Mapped[str | None] = mapped_column(String(40))
    tagline: Mapped[str | None] = mapped_column(String(60))
    accent: Mapped[str] = mapped_column(String(8), default="gold", server_default="gold")
    accent_custom: Mapped[str | None] = mapped_column(String(7))
    logo: Mapped[bytes | None] = mapped_column(LargeBinary)
    logo_media_type: Mapped[str | None] = mapped_column(String(32))
    logo_sha256: Mapped[str | None] = mapped_column(String(64))
    pending_logo: Mapped[bytes | None] = mapped_column(LargeBinary)
    pending_logo_media_type: Mapped[str | None] = mapped_column(String(32))
    pending_logo_sha256: Mapped[str | None] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    updated_by: Mapped[str | None] = mapped_column(String(SUB_LEN))
    updated_at: Mapped[datetime] = _created()


class PersonalApp(Base):
    """An app a person starred or opened recently (ADR-0063); seen only by that person.

    ``favourite`` rows stay until the person removes them. ``recent`` rows are
    the last few apps the person opened, ordered by ``seq`` (a counter per
    person, not a time): the platform keeps *which* apps, never *when* or *how
    often*, and trims the list on every write. Nobody else can read these rows
    (no endpoint, report or export uses them for other people), they are
    deleted with the app, and when the person leaves.
    """

    __tablename__ = "personal_apps"
    __table_args__ = (
        UniqueConstraint("tenant_id", "sub", "kind", "app_id"),
        CheckConstraint("kind IN ('favourite', 'recent')", name="kind"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    sub: Mapped[str] = mapped_column(String(SUB_LEN))
    kind: Mapped[str] = mapped_column(String(16))
    app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    seq: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")


# ---------------------------------------------------------------------------
# Handover from papaia Data (S-15)
# ---------------------------------------------------------------------------


class DataHandover(Base):
    """One handover of an analysis version from papaia Data, per person and key (S-15).

    ``object`` is the validated ``papaia.data-handover/1`` object: identifiers,
    versions and chart proposals, never result values, query text or
    credentials (the schema refuses them). ``draft_id`` is reserved on arrival
    and is the id of the private draft app once it exists (state ``drafted``).
    """

    __tablename__ = "data_handovers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "sub", "idempotency_key"),
        UniqueConstraint("draft_id"),
        CheckConstraint("contract_version = 'papaia.data-handover/1'", name="contract_version"),
        CheckConstraint("state IN ('received', 'checked', 'refused', 'drafted')", name="state"),
        CheckConstraint("(state = 'refused') = (refusal_code IS NOT NULL)", name="refusal"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    sub: Mapped[str] = mapped_column(String(SUB_LEN))
    idempotency_key: Mapped[uuid.UUID]
    contract_version: Mapped[str] = mapped_column(String(64))
    object: Mapped[dict[str, Any]]
    state: Mapped[str] = mapped_column(String(16))
    draft_id: Mapped[uuid.UUID] = mapped_column(default=uuid.uuid4)
    refusal_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------------------
# Studio in the personal area (S-23, contract version 2)
# ---------------------------------------------------------------------------


class MePreference(Base):
    """Settings one person keeps in Studio and changes in the personal area.

    ``version`` counts every change and is the group's ETag, so a write that
    started from an older read is refused (``412 stale``). Holds no value of
    another person and no content.
    """

    __tablename__ = "me_preferences"
    __table_args__ = (UniqueConstraint("tenant_id", "sub"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    sub: Mapped[str] = mapped_column(String(SUB_LEN))
    #: Whether Studio keeps the list of recently used apps for the person (ADR-0063).
    remember_recent: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    updated_at: Mapped[datetime] = _created()


class MeErasure(Base):
    """A deletion a person made in the personal area: their receipt and the journal entry.

    ``app_ids`` names which list entries were removed (references, no content),
    so :func:`~papaia_studio_control_plane.services.subjects.reapply_journal`
    removes them again after a backup restore.
    """

    __tablename__ = "me_erasures"
    __table_args__ = (
        UniqueConstraint("receipt_id"),
        CheckConstraint(
            "category IN ('favourites', 'recent_apps', 'started_processes')", name="category"
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    sub: Mapped[str] = mapped_column(String(SUB_LEN))
    category: Mapped[str] = mapped_column(String(32))
    receipt_id: Mapped[str] = mapped_column(String(64))
    operation_id: Mapped[str] = mapped_column(String(64))
    deleted: Mapped[int] = mapped_column(Integer)
    app_ids: Mapped[list[Any]]
    executed_at: Mapped[datetime]
    reapplied_at: Mapped[datetime | None]


class BuildRequest(Base):
    """A person's request for the build right, one per person and day (S-15 Nr. 2, RE-77).

    Every person with the administrator role sees an open request as the task
    "Baurecht für <Name>"; the name is read from the principal cache when the
    task is listed, never copied here. The request closes when the person can
    build (``closed_at``); roles themselves are assigned only in the Manager.
    """

    __tablename__ = "build_requests"
    __table_args__ = (
        UniqueConstraint("tenant_id", "sub", "day"),
        CheckConstraint("state IN ('open', 'closed')", name="state"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    sub: Mapped[str] = mapped_column(String(SUB_LEN))
    day: Mapped[date] = mapped_column(Date)
    state: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = _created()
    closed_at: Mapped[datetime | None]


class IntegrationRequest(Base):
    """A person's request to enable a connection for apps, one per person and day (STU-31-A8).

    "Freischaltung anfragen" in the builder files it while no connection is
    enabled for apps. Every person who may enable connections sees it as a
    task until a connection becomes active after the request; nothing else
    closes it, and no row is ever changed. Only the subject is stored, never
    a name or a reason.
    """

    __tablename__ = "integration_requests"
    __table_args__ = (UniqueConstraint("tenant_id", "sub", "day"),)

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    sub: Mapped[str] = mapped_column(String(SUB_LEN))
    day: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = _created()


class FlowRunStart(Base):
    """A Flow run a person started from an app (ADR-0092): the list "my requests".

    Only the run id is kept, never the input, the state or the decision:
    those are read from Flow as the person. Rows live 90 days.
    """

    __tablename__ = "flow_run_starts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "sub", "app_id", "target", "run_id"),
        Index("ix_flow_run_starts_own", "tenant_id", "sub", "app_id", "target", "started_at"),
        Index("ix_flow_run_starts_started_at", "started_at"),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = mapped_column(String(TENANT_LEN), nullable=False)
    sub: Mapped[str] = mapped_column(String(SUB_LEN))
    app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    target: Mapped[str] = mapped_column(String(128))
    run_id: Mapped[str] = mapped_column(String(18))
    started_at: Mapped[datetime]


class FlowEnableRequest(Base):
    """A person's request to enable a Flow process for apps (ADR-0092).

    One open request per workflow. It closes when an approved start target
    for the workflow is in force (``fulfilled``) or an administrator declines
    it, or after 90 days without an answer (``declined`` without ``closed_by``).
    ``title`` is Flow's title of the process when the request was made; the
    person is stored by subject only. ``reason`` is what the administrator
    tells them with a decline.
    """

    __tablename__ = "flow_enable_requests"
    __table_args__ = (
        CheckConstraint("state IN ('open', 'fulfilled', 'declined')", name="state"),
        CheckConstraint("(state = 'open') = (closed_at IS NULL)", name="closed"),
        Index(
            "uq_flow_enable_requests_open",
            "tenant_id",
            "workflow",
            unique=True,
            postgresql_where=text("state = 'open'"),
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    tenant_id: Mapped[str] = _tenant()
    workflow: Mapped[str] = mapped_column(String(128))
    title: Mapped[str] = mapped_column(String(300))
    sub: Mapped[str] = mapped_column(String(SUB_LEN))
    state: Mapped[str] = mapped_column(String(16), default="open")
    created_at: Mapped[datetime] = _created()
    closed_at: Mapped[datetime | None]
    closed_by: Mapped[str | None] = mapped_column(String(SUB_LEN))
    reason: Mapped[str | None] = mapped_column(String(500))
