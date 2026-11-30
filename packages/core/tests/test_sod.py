"""Separation of duties, including bypass attempts."""

from __future__ import annotations

from papaia_studio_core.decision import ReasonCode
from papaia_studio_core.principal import AccountType, Principal
from papaia_studio_core.sod import (
    CommitRef,
    SodContext,
    SodViolation,
    check_separation_of_duties,
    distinct_approvers,
)

REVIEWER = Principal(sub="u-rev", tenant="acme", person_id="p-rev")


def _ctx(**kwargs: object) -> SodContext:
    defaults: dict[str, object] = {"requester_sub": "u-req", "commits": (CommitRef("u-dev"),)}
    defaults.update(kwargs)
    return SodContext(**defaults)  # type: ignore[arg-type]


def test_independent_reviewer_passes() -> None:
    result = check_separation_of_duties(REVIEWER, _ctx())
    assert result.ok and result.decision.allow


def test_requester_cannot_approve() -> None:
    result = check_separation_of_duties(REVIEWER, _ctx(requester_sub="u-rev"))
    assert result.violations == (SodViolation.APPROVER_IS_REQUESTER,)
    assert result.decision.reason_code is ReasonCode.SEPARATION_OF_DUTIES


def test_author_cannot_approve_including_co_author_and_committer() -> None:
    for commit in (
        CommitRef("u-rev"),
        CommitRef("u-dev", co_author_subs=frozenset({"u-rev"})),
        CommitRef("u-dev", committer_sub="u-rev"),
    ):
        result = check_separation_of_duties(REVIEWER, _ctx(commits=(CommitRef("u-x"), commit)))
        assert SodViolation.APPROVER_IS_AUTHOR in result.violations


def test_second_account_of_same_person_is_detected() -> None:
    """The author commits as u-rev-admin, a second account of the reviewer."""
    ctx = _ctx(commits=(CommitRef("u-rev-admin"),), identity_links={"u-rev-admin": "p-rev"})
    result = check_separation_of_duties(REVIEWER, ctx)
    assert SodViolation.APPROVER_IS_AUTHOR in result.violations
    assert SodViolation.LINKED_ACCOUNT in result.violations


def test_link_on_approver_side_only() -> None:
    reviewer = Principal(sub="u-rev2", tenant="acme")
    ctx = _ctx(requester_sub="u-main", identity_links={"u-rev2": "p-9", "u-main": "p-9"})
    result = check_separation_of_duties(reviewer, ctx)
    assert set(result.violations) == {
        SodViolation.APPROVER_IS_REQUESTER,
        SodViolation.LINKED_ACCOUNT,
    }


def test_fork_origin_author_cannot_approve_fork() -> None:
    ctx = _ctx(fork_origin_commits=(CommitRef("u-a"), CommitRef("u-rev")))
    assert check_separation_of_duties(REVIEWER, ctx).violations == (
        SodViolation.APPROVER_AUTHORED_FORK_ORIGIN,
    )


def test_team_role_delegated_by_involved_person() -> None:
    ctx = _ctx(delegated_from="u-dev")
    assert (
        SodViolation.DELEGATED_BY_INVOLVED_PERSON
        in check_separation_of_duties(REVIEWER, ctx).violations
    )
    linked = _ctx(delegated_from="u-dev-2", identity_links={"u-dev-2": "p-dev", "u-dev": "p-dev"})
    assert (
        SodViolation.DELEGATED_BY_INVOLVED_PERSON
        in check_separation_of_duties(REVIEWER, linked).violations
    )
    assert check_separation_of_duties(REVIEWER, _ctx(delegated_from="u-boss")).ok


def test_shared_account_cannot_approve() -> None:
    shared = Principal(sub="team-purchasing", tenant="acme", account_type=AccountType.SHARED)
    assert check_separation_of_duties(shared, _ctx()).violations == (
        SodViolation.NON_PERSONAL_ACCOUNT,
    )


def test_all_violations_are_reported() -> None:
    ctx = _ctx(
        requester_sub="u-rev",
        commits=(CommitRef("u-rev"),),
        fork_origin_commits=(CommitRef("u-rev"),),
    )
    assert len(check_separation_of_duties(REVIEWER, ctx).violations) == 3


def test_distinct_approvers() -> None:
    a = Principal(sub="a", tenant="t", person_id="p1")
    b = Principal(sub="b", tenant="t", person_id="p1")
    c = Principal(sub="c", tenant="t")
    assert distinct_approvers([a, c])
    assert not distinct_approvers([a, b])
