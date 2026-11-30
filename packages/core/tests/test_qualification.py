"""Qualification levels, expiry/grace logic and author-action authorization."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from papaia_studio_core.classes import DataClass
from papaia_studio_core.decision import ReasonCode
from papaia_studio_core.manifest import Reach
from papaia_studio_core.principal import AccountType, Principal
from papaia_studio_core.qualification import (
    ATTR_PROFESSIONAL_SECRET,
    ATTR_SPECIAL_CATEGORIES,
    AuthorAction,
    AuthorActionKind,
    AuthorContext,
    Evidence,
    EvidenceSource,
    QualificationLevel,
    QualificationState,
    add_months,
    authorize_author_action,
    qualification_status,
    required_level,
)
from papaia_studio_core.scopes import Scope

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
Q = QualificationLevel


def ev(
    level: Q, *, until_days: int | None, source: EvidenceSource = EvidenceSource.LMS
) -> Evidence:
    achieved = NOW - timedelta(days=400)
    until = None if until_days is None else NOW + timedelta(days=until_days)
    return Evidence(level, source, achieved, until)


def test_level_parse() -> None:
    assert Q.parse("Q3") is Q.Q3
    assert Q.parse(" q2 ") is Q.Q2
    assert Q.parse("4") is Q.Q4
    assert Q.parse(1) is Q.Q1
    for bad in ["Q9", "x", "Qx"]:
        with pytest.raises(ValueError):
            Q.parse(bad)
    with pytest.raises(ValueError):
        Q.parse(True)


def test_evidence_validation() -> None:
    with pytest.raises(ValueError, match="timezone"):
        Evidence(Q.Q1, EvidenceSource.LMS, datetime(2026, 1, 1))  # noqa: DTZ001
    with pytest.raises(ValueError, match="after"):
        Evidence(Q.Q1, EvidenceSource.LMS, NOW, NOW - timedelta(days=1))


def test_quiz_is_capped_at_q2() -> None:
    status = qualification_status([ev(Q.Q4, until_days=300, source=EvidenceSource.QUIZ)], NOW)
    assert status.level is Q.Q2


def test_baseline_and_none() -> None:
    status = qualification_status([], NOW, baseline=Q.Q1)
    assert status.level is Q.Q1
    assert status.state is QualificationState.NONE
    with pytest.raises(ValueError, match="timezone"):
        qualification_status([], datetime(2026, 1, 1))  # noqa: DTZ001


def test_valid_unlimited_and_expiring_reminders() -> None:
    assert qualification_status([ev(Q.Q2, until_days=None)], NOW).state is QualificationState.VALID
    far = qualification_status([ev(Q.Q3, until_days=200)], NOW)
    assert far.state is QualificationState.VALID and far.reminder_days is None
    month = qualification_status([ev(Q.Q3, until_days=20)], NOW)
    assert month.state is QualificationState.EXPIRING and month.reminder_days == 30
    week = qualification_status([ev(Q.Q3, until_days=5)], NOW)
    assert week.reminder_days == 7
    assert week.grace_until == week.valid_until + timedelta(days=30)  # type: ignore[operator]


def test_longest_valid_evidence_decides_reminder() -> None:
    status = qualification_status([ev(Q.Q3, until_days=5), ev(Q.Q3, until_days=300)], NOW)
    assert status.reminder_days is None


def test_grace_period_keeps_maintenance_level_only() -> None:
    status = qualification_status([ev(Q.Q3, until_days=-10)], NOW, baseline=Q.Q1, grace_days=30)
    assert status.state is QualificationState.GRACE
    assert status.level is Q.Q1
    assert status.maintenance_level is Q.Q3
    assert status.grace_until == NOW + timedelta(days=20)


def test_after_grace_level_drops_to_baseline() -> None:
    status = qualification_status([ev(Q.Q3, until_days=-31)], NOW, baseline=Q.Q1, grace_days=30)
    assert status.state is QualificationState.EXPIRED
    assert status.level is Q.Q1 and status.maintenance_level is Q.Q1


def test_future_evidence_is_not_valid_yet() -> None:
    future = Evidence(Q.Q3, EvidenceSource.LMS, NOW + timedelta(days=1), None)
    assert qualification_status([future], NOW).level is Q.Q0


@pytest.mark.parametrize(
    ("start", "months", "expected"),
    [
        (datetime(2026, 1, 31, tzinfo=UTC), 1, datetime(2026, 2, 28, tzinfo=UTC)),
        (datetime(2028, 1, 31, tzinfo=UTC), 1, datetime(2028, 2, 29, tzinfo=UTC)),
        (datetime(2026, 11, 15, tzinfo=UTC), 24, datetime(2028, 11, 15, tzinfo=UTC)),
        (datetime(2026, 12, 1, tzinfo=UTC), 1, datetime(2027, 1, 1, tzinfo=UTC)),
    ],
)
def test_add_months(start: datetime, months: int, expected: datetime) -> None:
    assert add_months(start, months) == expected


A = AuthorActionKind


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        (AuthorAction(A.BUILD_PRIVATE), Q.Q1),
        (AuthorAction(A.EDIT_DRAFT, DataClass.INTERNAL), Q.Q1),
        (AuthorAction(A.EDIT_DRAFT, DataClass.PARTNER_CONTACT), Q.Q2),
        (AuthorAction(A.EDIT_DRAFT, DataClass.PERSONAL), Q.Q3),
        (AuthorAction(A.FORK), Q.Q2),
        (AuthorAction(A.SHARE, reach=Reach.PRIVATE), Q.Q1),
        (AuthorAction(A.SHARE, reach=Reach.TESTGROUP), Q.Q1),
        (AuthorAction(A.SHARE, DataClass.INTERNAL, reach=Reach.TESTGROUP), Q.Q2),
        (AuthorAction(A.SHARE, reach=Reach.TEAM), Q.Q2),
        (AuthorAction(A.SHARE, reach=Reach.DEPARTMENT), Q.Q2),
        (AuthorAction(A.SHARE, reach=Reach.ORG), Q.Q3),
        (AuthorAction(A.SHARE, DataClass.EMPLOYEE, reach=Reach.TEAM), Q.Q3),
        (AuthorAction.request_scope(Scope.tool("p", "t", "read"), DataClass.INTERNAL), Q.Q1),
        (AuthorAction.request_scope(Scope.tool("p", "t", "read"), DataClass.PARTNER_CONTACT), Q.Q2),
        (AuthorAction.request_scope(Scope.tool("p", "t", "read"), DataClass.CONFIDENTIAL), Q.Q3),
        (AuthorAction.request_scope(Scope.tool("p", "t", "write"), DataClass.PUBLIC), Q.Q3),
        (AuthorAction.request_scope(Scope.view("v"), DataClass.INTERNAL), Q.Q2),
        (AuthorAction.request_scope(Scope.export("csv"), DataClass.INTERNAL), Q.Q2),
        (AuthorAction.request_scope(Scope.export("csv"), DataClass.PERSONAL), Q.Q3),
        (AuthorAction.request_scope(Scope.llm("m"), DataClass.PUBLIC), Q.Q1),
        (AuthorAction.request_scope(Scope.llm("m", with_data=True), DataClass.INTERNAL), Q.Q3),
        (AuthorAction.request_scope(Scope.egress("mail", "x"), DataClass.PUBLIC), Q.Q3),
        (AuthorAction.request_scope(Scope.store("t"), DataClass.INTERNAL), Q.Q1),
        (AuthorAction(A.REQUEST_SCOPE, DataClass.PERSONAL), Q.Q3),
        (AuthorAction(A.REQUEST_PUBLISH, DataClass.INTERNAL, reach=Reach.TEAM), Q.Q2),
        (AuthorAction(A.REQUEST_PUBLISH, DataClass.INTERNAL, reach=Reach.ORG), Q.Q3),
        (AuthorAction(A.APPROVE, DataClass.INTERNAL), Q.Q4),
    ],
)
def test_required_level_table(action: AuthorAction, expected: Q) -> None:
    assert required_level(action) is expected


def _principal(level: Q | None, until_days: int | None = 300, **kwargs: Any) -> Principal:
    quals = (ev(level, until_days=until_days),) if level is not None else ()
    return Principal(sub="u1", tenant="acme", qualifications=quals, **kwargs)


CTX = AuthorContext(now=NOW)


def test_authorize_allows_with_sufficient_level() -> None:
    decision = authorize_author_action(
        _principal(Q.Q2), AuthorAction(A.SHARE, reach=Reach.TEAM), CTX
    )
    assert decision.allow and decision.reason_code is ReasonCode.OK


def test_authorize_denies_missing_level() -> None:
    decision = authorize_author_action(
        _principal(None), AuthorAction(A.SHARE, reach=Reach.TEAM), CTX
    )
    assert decision.reason_code is ReasonCode.QUALIFICATION_REQUIRED


def test_q0_baseline_blocks_private_building() -> None:
    ctx = AuthorContext(now=NOW, baseline=Q.Q0)
    assert not authorize_author_action(_principal(None), AuthorAction(A.BUILD_PRIVATE), ctx).allow


def test_grace_allows_maintenance_but_freezes_publishing() -> None:
    author = _principal(Q.Q3, until_days=-5)
    edit = AuthorAction(A.EDIT_DRAFT, DataClass.CONFIDENTIAL)
    assert authorize_author_action(author, edit, CTX).allow
    publish = AuthorAction(A.REQUEST_PUBLISH, DataClass.CONFIDENTIAL, reach=Reach.TEAM)
    assert (
        authorize_author_action(author, publish, CTX).reason_code
        is ReasonCode.QUALIFICATION_EXPIRED
    )
    share = AuthorAction(A.SHARE, reach=Reach.TEAM)
    # Q1 baseline is not enough for team sharing; the expired Q3 does not count.
    assert (
        authorize_author_action(author, share, CTX).reason_code is ReasonCode.QUALIFICATION_EXPIRED
    )


def test_after_grace_everything_beyond_baseline_is_required_again() -> None:
    author = _principal(Q.Q3, until_days=-60)
    edit = AuthorAction(A.EDIT_DRAFT, DataClass.CONFIDENTIAL)
    assert (
        authorize_author_action(author, edit, CTX).reason_code is ReasonCode.QUALIFICATION_REQUIRED
    )


@pytest.mark.parametrize(
    ("data_class", "attributes", "allowed"),
    [
        (DataClass.CONFIDENTIAL, {}, True),
        (DataClass.SPECIAL, {}, False),
        (DataClass.SPECIAL, {ATTR_SPECIAL_CATEGORIES: "true"}, True),
        (DataClass.SPECIAL, {ATTR_PROFESSIONAL_SECRET: "yes"}, False),
        (DataClass.PROFESSIONAL_SECRET, {ATTR_PROFESSIONAL_SECRET: "1"}, True),
        (DataClass.PROFESSIONAL_SECRET, {ATTR_PROFESSIONAL_SECRET: "no"}, False),
    ],
)
def test_special_classes_need_attributes(
    data_class: DataClass, attributes: dict[str, str], allowed: bool
) -> None:
    author = _principal(Q.Q3, attributes=attributes)
    decision = authorize_author_action(
        author, AuthorAction.request_scope(Scope.view("v"), data_class), CTX
    )
    assert decision.allow is allowed
    if not allowed:
        assert decision.reason_code is ReasonCode.ATTRIBUTE_REQUIRED


def test_reviewer_approves_up_to_own_class() -> None:
    reviewer = _principal(Q.Q4)
    assert authorize_author_action(
        reviewer, AuthorAction(A.APPROVE, DataClass.CONFIDENTIAL), CTX
    ).allow
    special = AuthorAction(A.APPROVE, DataClass.SPECIAL)
    assert (
        authorize_author_action(reviewer, special, CTX).reason_code is ReasonCode.ATTRIBUTE_REQUIRED
    )
    assert not authorize_author_action(_principal(Q.Q3), AuthorAction(A.APPROVE), CTX).allow


@pytest.mark.parametrize(
    "account", [AccountType.SHARED, AccountType.FUNCTIONAL, AccountType.SERVICE]
)
def test_non_personal_accounts_cannot_author(account: AccountType) -> None:
    author = _principal(Q.Q4, account_type=account)
    decision = authorize_author_action(author, AuthorAction(A.BUILD_PRIVATE), CTX)
    assert decision.reason_code is ReasonCode.ACCOUNT_NOT_PERSONAL


def test_principal_helpers() -> None:
    p = Principal(sub="s", tenant="t", attributes={"flag": " TRUE "}, person_id="e-1")
    assert p.flag("flag") and not p.flag("missing")
    assert p.identity_key == "person:e-1"
    assert Principal(sub="s", tenant="t").identity_key == "sub:s"
    assert p.qualification(NOW).level is Q.Q1
    for sub, tenant in [("", "t"), ("s", ""), ("s", "a|b")]:
        with pytest.raises(ValueError):
            Principal(sub=sub, tenant=tenant)
    with pytest.raises(TypeError):
        p.attributes["x"] = "y"  # type: ignore[index]
