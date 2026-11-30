"""Qualification levels and author-action authorization (spec section 6.1).

Qualification is a permission dimension: every author action (build, share,
request a scope, publish, fork, approve) is checked server-side against the
actor's *currently valid* qualification on every path (UI, CLI, builder).

Design notes:

* A principal can hold several pieces of :class:`Evidence` (for example the
  automatic Q1 for employees plus an expiring Q3 from the LMS). The effective
  level is the highest level among evidence that is valid *now*.
* Evidence from the built-in quiz is capped at Q2, whatever it claims.
* Expiry: during the grace period (default 30 days) after ``valid_until`` the
  author keeps the expired level for *maintaining* existing work
  (``build_private``, ``edit_draft``) but every action that expands reach,
  scopes or trust (share, request scope, publish, fork, approve) is frozen
  with ``qualification_expired``. Running apps are not affected.
* Levels are cumulative: Q4 (reviewer) includes everything Q3 may do.
* ``special`` (GDPR Art. 9) and ``professional_secret`` data additionally
  require an explicit attribute on the principal.
"""

from __future__ import annotations

import calendar
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import IntEnum, StrEnum
from typing import TYPE_CHECKING

from papaia_studio_core.classes import DataClass
from papaia_studio_core.decision import Decision, ReasonCode
from papaia_studio_core.manifest import Reach
from papaia_studio_core.scopes import Scope, ScopeKind

if TYPE_CHECKING:
    from papaia_studio_core.principal import Principal

__all__ = [
    "ATTR_PROFESSIONAL_SECRET",
    "ATTR_SPECIAL_CATEGORIES",
    "DEFAULT_GRACE_DAYS",
    "DEFAULT_REMINDER_DAYS",
    "QUIZ_MAX_LEVEL",
    "AuthorAction",
    "AuthorActionKind",
    "AuthorContext",
    "Evidence",
    "EvidenceSource",
    "QualificationLevel",
    "QualificationState",
    "QualificationStatus",
    "add_months",
    "authorize_author_action",
    "class_permitted",
    "qualification_status",
    "required_level",
]

#: Principal attribute that unlocks GDPR Art. 9 data for Q3+.
ATTR_SPECIAL_CATEGORIES = "ty_special_categories"
#: Principal attribute that unlocks professional-secret data for Q3+.
ATTR_PROFESSIONAL_SECRET = "ty_professional_secret"  # noqa: S105 - identifier, not a credential

DEFAULT_GRACE_DAYS = 30
DEFAULT_REMINDER_DAYS: tuple[int, ...] = (30, 7)


class QualificationLevel(IntEnum):
    """Q0 use, Q1 private builder, Q2 team builder, Q3 data builder, Q4 reviewer."""

    Q0 = 0
    Q1 = 1
    Q2 = 2
    Q3 = 3
    Q4 = 4

    @classmethod
    def parse(cls, value: str | int) -> QualificationLevel:
        """Parse ``"Q3"``, ``"q3"``, ``"3"`` or ``3``; raise ``ValueError`` otherwise."""
        if isinstance(value, bool):
            raise ValueError("boolean is not a qualification level")
        if isinstance(value, int):
            return cls(value)
        text = value.strip().upper().removeprefix("Q")
        if not text.isdigit():
            raise ValueError(f"invalid qualification level {value!r}")
        return cls(int(text))


QUIZ_MAX_LEVEL = QualificationLevel.Q2


class EvidenceSource(StrEnum):
    """Where a qualification came from (spec section 6.1)."""

    AUTOMATIC = "automatic"
    IDP_CLAIM = "idp_claim"
    IDP_GROUP = "idp_group"
    LMS = "lms"
    QUIZ = "quiz"
    ADMIN_IMPORT = "admin_import"


@dataclass(frozen=True, slots=True)
class Evidence:
    """One stored qualification record.

    Exactly the fields the spec allows to be stored: level, achieved_at,
    source, module_version, valid_until. No scores, attempts or durations.
    """

    level: QualificationLevel
    source: EvidenceSource
    achieved_at: datetime
    valid_until: datetime | None = None
    module_version: str | None = None

    def __post_init__(self) -> None:
        for name in ("achieved_at", "valid_until"):
            value = getattr(self, name)
            if value is not None and value.tzinfo is None:
                raise ValueError(f"{name} must be timezone aware")
        if self.valid_until is not None and self.valid_until <= self.achieved_at:
            raise ValueError("valid_until must be after achieved_at")

    @property
    def capped_level(self) -> QualificationLevel:
        """Level after source caps (the built-in quiz grants at most Q2)."""
        if self.source is EvidenceSource.QUIZ:
            return min(self.level, QUIZ_MAX_LEVEL)
        return self.level

    def is_valid_at(self, now: datetime) -> bool:
        """Valid from ``achieved_at`` (inclusive) to ``valid_until`` (exclusive)."""
        if now < self.achieved_at:
            return False
        return self.valid_until is None or now < self.valid_until


class QualificationState(StrEnum):
    """Lifecycle state of a principal's highest qualification."""

    NONE = "none"
    VALID = "valid"
    EXPIRING = "expiring"
    GRACE = "grace"
    EXPIRED = "expired"


@dataclass(frozen=True, slots=True)
class QualificationStatus:
    """Effective qualification at a point in time.

    ``level`` is what may be used for expanding actions; ``maintenance_level``
    additionally includes evidence in its grace period. ``reminder_days`` is
    set when a reminder threshold (30/7 days) has been reached.
    """

    level: QualificationLevel
    maintenance_level: QualificationLevel
    state: QualificationState
    valid_until: datetime | None = None
    grace_until: datetime | None = None
    reminder_days: int | None = None


def qualification_status(
    evidence: Iterable[Evidence],
    now: datetime,
    *,
    baseline: QualificationLevel = QualificationLevel.Q0,
    grace_days: int = DEFAULT_GRACE_DAYS,
    reminder_days: Iterable[int] = DEFAULT_REMINDER_DAYS,
) -> QualificationStatus:
    """Compute the effective qualification of a set of evidence at ``now``.

    ``baseline`` is the level every employee has without evidence (Q1, or Q0
    in presets that require a module even for private building).
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone aware")
    grace = timedelta(days=grace_days)
    items = tuple(evidence)
    valid = [e for e in items if e.is_valid_at(now)]
    # (evidence, valid_until) pairs keep the non-None expiry typed.
    expiring = [(e, e.valid_until) for e in items if e.valid_until is not None]
    in_grace = [(e, until) for e, until in expiring if until <= now < until + grace]
    expired = [e for e, until in expiring if now >= until + grace]

    level = max([baseline, *(e.capped_level for e in valid)])
    maintenance = max([level, *(e.capped_level for e, _ in in_grace)])

    if maintenance > level:
        _, grace_from = max(in_grace, key=lambda pair: (pair[0].capped_level, pair[1]))
        return QualificationStatus(
            level=level,
            maintenance_level=maintenance,
            state=QualificationState.GRACE,
            valid_until=grace_from,
            grace_until=grace_from + grace,
        )

    top = [e for e in valid if e.capped_level == level]
    if not top:
        lapsed = any(e.capped_level > level for e in expired)
        state = QualificationState.EXPIRED if lapsed else QualificationState.NONE
        return QualificationStatus(level=level, maintenance_level=level, state=state)

    # Among equally high evidence, the one valid longest decides reminders.
    limited = [e.valid_until for e in top if e.valid_until is not None]
    if len(limited) < len(top):
        return QualificationStatus(level, level, QualificationState.VALID)
    best_until = max(limited)
    remaining = best_until - now
    due = [d for d in sorted(reminder_days) if remaining <= timedelta(days=d)]
    reminder = due[0] if due else None
    state = QualificationState.EXPIRING if reminder is not None else QualificationState.VALID
    return QualificationStatus(
        level=level,
        maintenance_level=level,
        state=state,
        valid_until=best_until,
        grace_until=best_until + grace,
        reminder_days=reminder,
    )


def add_months(moment: datetime, months: int) -> datetime:
    """Add calendar months, clamping the day (31 Jan + 1 month = 28/29 Feb)."""
    month_index = moment.month - 1 + months
    year = moment.year + month_index // 12
    month = month_index % 12 + 1
    day = min(moment.day, calendar.monthrange(year, month)[1])
    return moment.replace(year=year, month=month, day=day)


# ---------------------------------------------------------------------------
# Author actions
# ---------------------------------------------------------------------------


class AuthorActionKind(StrEnum):
    """Author actions subject to qualification checks."""

    BUILD_PRIVATE = "build_private"
    EDIT_DRAFT = "edit_draft"
    SHARE = "share"
    REQUEST_SCOPE = "request_scope"
    REQUEST_PUBLISH = "request_publish"
    FORK = "fork"
    APPROVE = "approve"


#: Actions still possible with evidence in its grace period.
_MAINTENANCE_ACTIONS = frozenset({AuthorActionKind.BUILD_PRIVATE, AuthorActionKind.EDIT_DRAFT})


@dataclass(frozen=True, slots=True)
class AuthorAction:
    """An author action with the parameters that determine the required level.

    * ``data_class``: highest class touched (scope class, app class, or the
      class of the release to approve).
    * ``reach``: target reach for ``share`` and ``request_publish``.
    * ``scope``: the scope for ``request_scope``.
    """

    kind: AuthorActionKind
    data_class: DataClass = DataClass.PUBLIC
    reach: Reach | None = None
    scope: Scope | None = None

    @classmethod
    def request_scope(cls, scope: Scope, data_class: DataClass) -> AuthorAction:
        """Convenience constructor for scope requests."""
        return cls(AuthorActionKind.REQUEST_SCOPE, data_class=data_class, scope=scope)


@dataclass(frozen=True, slots=True)
class AuthorContext:
    """Evaluation context for author actions (taken from the active preset)."""

    now: datetime
    baseline: QualificationLevel = QualificationLevel.Q1
    grace_days: int = DEFAULT_GRACE_DAYS


def _class_level(data_class: DataClass) -> QualificationLevel:
    if data_class <= DataClass.INTERNAL:
        return QualificationLevel.Q1
    if data_class <= DataClass.PARTNER_CONTACT:
        return QualificationLevel.Q2
    return QualificationLevel.Q3


def _reach_level(reach: Reach | None, data_class: DataClass) -> QualificationLevel:
    if reach is None or reach is Reach.PRIVATE:
        return QualificationLevel.Q1
    if reach is Reach.TESTGROUP and data_class <= DataClass.PUBLIC:
        # Q1 may show a draft to a small test group as long as no company
        # data is involved (demo data only).
        return QualificationLevel.Q1
    if reach is Reach.ORG:
        return QualificationLevel.Q3
    return QualificationLevel.Q2


def _scope_level(scope: Scope | None, data_class: DataClass) -> QualificationLevel:
    level = _class_level(data_class)
    if scope is None:
        return level
    if scope.kind is ScopeKind.TOOL and scope.is_mutating:
        return QualificationLevel.Q3
    if scope.kind is ScopeKind.LLM and scope.with_data:
        return QualificationLevel.Q3
    if scope.kind is ScopeKind.EGRESS:
        return QualificationLevel.Q3
    if scope.kind in {ScopeKind.VIEW, ScopeKind.EXPORT}:
        # Views and exports start at Q2 even for internal data (spec table).
        return max(level, QualificationLevel.Q2)
    return level


def required_level(action: AuthorAction) -> QualificationLevel:  # noqa: PLR0911 - one rule per action
    """Minimum qualification level for an action (attributes checked separately)."""
    kind = action.kind
    if kind is AuthorActionKind.BUILD_PRIVATE:
        return QualificationLevel.Q1
    if kind is AuthorActionKind.EDIT_DRAFT:
        return _class_level(action.data_class)
    if kind is AuthorActionKind.FORK:
        return max(QualificationLevel.Q2, _class_level(action.data_class))
    if kind is AuthorActionKind.SHARE:
        return max(_reach_level(action.reach, action.data_class), _class_level(action.data_class))
    if kind is AuthorActionKind.REQUEST_SCOPE:
        return _scope_level(action.scope, action.data_class)
    if kind is AuthorActionKind.REQUEST_PUBLISH:
        return max(_reach_level(action.reach, action.data_class), _class_level(action.data_class))
    return QualificationLevel.Q4  # APPROVE


def class_permitted(principal: Principal, level: QualificationLevel, data_class: DataClass) -> bool:
    """Whether ``level`` plus the principal's attributes cover ``data_class``.

    For approvers this is "approve up to own class" (spec section 6.1).
    """
    if level < _class_level(data_class):
        return False
    if data_class is DataClass.SPECIAL:
        return principal.flag(ATTR_SPECIAL_CATEGORIES)
    if data_class is DataClass.PROFESSIONAL_SECRET:
        return principal.flag(ATTR_PROFESSIONAL_SECRET)
    return True


def authorize_author_action(
    principal: Principal, action: AuthorAction, context: AuthorContext
) -> Decision:
    """Authorize an author action against the principal's qualification.

    Order: personal account, required level (expired vs. never held), data
    class attributes. Separation of duties for approvals is a separate check
    (:func:`papaia_studio_core.sod.check_separation_of_duties`).
    """
    if not principal.is_personal_account:
        return Decision.deny(ReasonCode.ACCOUNT_NOT_PERSONAL)
    status = qualification_status(
        principal.qualifications,
        context.now,
        baseline=context.baseline,
        grace_days=context.grace_days,
    )
    usable = status.maintenance_level if action.kind in _MAINTENANCE_ACTIONS else status.level
    needed = required_level(action)
    if usable < needed:
        if status.maintenance_level >= needed:
            return Decision.deny(ReasonCode.QUALIFICATION_EXPIRED)
        return Decision.deny(ReasonCode.QUALIFICATION_REQUIRED)
    if not class_permitted(principal, usable, action.data_class):
        return Decision.deny(ReasonCode.ATTRIBUTE_REQUIRED)
    return Decision.permit()
