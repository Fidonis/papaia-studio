"""Separation of duties for reviews (spec sections 6.1 and 6.2).

Rule: the approver is not the release requester and not any commit author in
the diff range, checked by subject. This module hardens that rule against the
known detours:

* **second account**: the same natural person with another account. People
  are compared by identity key (``person_id`` from the IdP where available,
  resolved for commit subjects through ``identity_links``).
* **shared commits**: co-authors and committers count as authors.
* **fork origin**: whoever authored the commits a fork was made from may not
  approve the fork (otherwise one could write code in app A, let a colleague
  fork it and approve one's own code).
* **team role detour**: approving under a review role that was delegated by
  an involved person, or from a shared/functional account.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from papaia_studio_core.decision import Decision, ReasonCode
from papaia_studio_core.principal import Principal

__all__ = [
    "CommitRef",
    "SodContext",
    "SodResult",
    "SodViolation",
    "check_separation_of_duties",
    "distinct_approvers",
]


class SodViolation(StrEnum):
    """Kinds of separation-of-duties violations."""

    APPROVER_IS_REQUESTER = "approver_is_requester"
    APPROVER_IS_AUTHOR = "approver_is_author"
    APPROVER_AUTHORED_FORK_ORIGIN = "approver_authored_fork_origin"
    LINKED_ACCOUNT = "linked_account"
    NON_PERSONAL_ACCOUNT = "non_personal_account"
    DELEGATED_BY_INVOLVED_PERSON = "delegated_by_involved_person"


@dataclass(frozen=True, slots=True)
class CommitRef:
    """People attached to one commit in the reviewed range."""

    author_sub: str
    committer_sub: str | None = None
    co_author_subs: frozenset[str] = frozenset()

    @property
    def subjects(self) -> frozenset[str]:
        """Every subject that contributed to the commit."""
        subs = {self.author_sub, *self.co_author_subs}
        if self.committer_sub:
            subs.add(self.committer_sub)
        return frozenset(subs)


@dataclass(frozen=True, slots=True)
class SodContext:
    """Facts about the review request.

    ``identity_links`` maps subjects to person ids (from the IdP or the
    principal cache) so that different accounts of one person are recognised.
    ``delegated_from`` is the subject that delegated the review role the
    approver acts under, if any.
    """

    requester_sub: str
    commits: tuple[CommitRef, ...]
    fork_origin_commits: tuple[CommitRef, ...] = ()
    identity_links: Mapping[str, str] = field(default_factory=dict)
    delegated_from: str | None = None


@dataclass(frozen=True, slots=True)
class SodResult:
    """Outcome with every violation found (not just the first)."""

    violations: tuple[SodViolation, ...]

    @property
    def ok(self) -> bool:
        """True when no violation was found."""
        return not self.violations

    @property
    def decision(self) -> Decision:
        """The result as a :class:`Decision`."""
        return Decision.permit() if self.ok else Decision.deny(ReasonCode.SEPARATION_OF_DUTIES)


def _key(sub: str, links: Mapping[str, str]) -> str:
    person = links.get(sub)
    return f"person:{person}" if person else f"sub:{sub}"


def check_separation_of_duties(approver: Principal, context: SodContext) -> SodResult:
    """Check that ``approver`` may approve the request described by ``context``."""
    links = context.identity_links
    me = approver.identity_key
    # The approver's own sub may also be linked (e.g. person id only in links).
    my_keys = {me, _key(approver.sub, links)}
    violations: list[SodViolation] = []

    def involved(subs: Iterable[str]) -> tuple[bool, bool]:
        """(same person, via a different account)."""
        hit = linked = False
        for sub in subs:
            if _key(sub, links) in my_keys or sub == approver.sub:
                hit = True
                linked = linked or sub != approver.sub
        return hit, linked

    if not approver.is_personal_account:
        violations.append(SodViolation.NON_PERSONAL_ACCOUNT)

    is_requester, linked_requester = involved([context.requester_sub])
    if is_requester:
        violations.append(SodViolation.APPROVER_IS_REQUESTER)

    authors = [sub for commit in context.commits for sub in commit.subjects]
    is_author, linked_author = involved(authors)
    if is_author:
        violations.append(SodViolation.APPROVER_IS_AUTHOR)

    origin = [sub for commit in context.fork_origin_commits for sub in commit.subjects]
    is_origin, linked_origin = involved(origin)
    if is_origin:
        violations.append(SodViolation.APPROVER_AUTHORED_FORK_ORIGIN)

    if linked_requester or linked_author or linked_origin:
        violations.append(SodViolation.LINKED_ACCOUNT)

    if context.delegated_from is not None:
        involved_keys = {_key(s, links) for s in [context.requester_sub, *authors, *origin]}
        if _key(context.delegated_from, links) in involved_keys:
            violations.append(SodViolation.DELEGATED_BY_INVOLVED_PERSON)

    return SodResult(tuple(violations))


def distinct_approvers(approvers: Iterable[Principal]) -> bool:
    """True when no natural person appears twice among the approvers.

    Tiers with several required roles (data owner and DPO) need different
    people; one person holding both roles cannot satisfy both.
    """
    seen: set[str] = set()
    for approver in approvers:
        if approver.identity_key in seen:
            return False
        seen.add(approver.identity_key)
    return True
