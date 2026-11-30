"""The acting principal (a user as seen by the platform).

The principal is built by the gateway from mapped IdP claims (spec section 4)
and is immutable. It deliberately holds no display name: policy decisions must
never depend on, or leak, more identity than needed.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType

from papaia_studio_core.qualification import (
    DEFAULT_GRACE_DAYS,
    Evidence,
    QualificationLevel,
    QualificationStatus,
    qualification_status,
)

__all__ = ["AccountType", "Principal"]

_TRUE_VALUES = frozenset({"true", "1", "yes"})


class AccountType(StrEnum):
    """Kind of account. Only personal accounts may author or approve."""

    PERSONAL = "personal"
    SHARED = "shared"
    FUNCTIONAL = "functional"
    SERVICE = "service"


@dataclass(frozen=True, slots=True)
class Principal:
    """An authenticated subject within one tenant.

    ``person_id`` is an optional, IdP-provided key of the natural person
    (e.g. an employee number). Separation-of-duties checks compare people by
    this key so that a second account of the same person cannot approve the
    first account's work.
    """

    sub: str
    tenant: str
    groups: frozenset[str] = frozenset()
    roles: frozenset[str] = frozenset()
    qualifications: tuple[Evidence, ...] = ()
    attributes: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    person_id: str | None = None
    account_type: AccountType = AccountType.PERSONAL

    def __post_init__(self) -> None:
        if not self.sub or not self.tenant:
            raise ValueError("principal needs a non-empty sub and tenant")
        if "|" in self.tenant:
            raise ValueError("tenant ids must not contain '|'")
        if not isinstance(self.attributes, MappingProxyType):
            object.__setattr__(self, "attributes", MappingProxyType(dict(self.attributes)))

    @property
    def identity_key(self) -> str:
        """Key identifying the natural person (falls back to the subject)."""
        return f"person:{self.person_id}" if self.person_id else f"sub:{self.sub}"

    @property
    def is_personal_account(self) -> bool:
        """True for accounts owned by exactly one natural person."""
        return self.account_type is AccountType.PERSONAL

    def flag(self, name: str) -> bool:
        """Boolean attribute (``true``/``1``/``yes``, case-insensitive)."""
        return self.attributes.get(name, "").strip().lower() in _TRUE_VALUES

    def qualification(
        self,
        now: datetime,
        *,
        baseline: QualificationLevel = QualificationLevel.Q1,
        grace_days: int = DEFAULT_GRACE_DAYS,
    ) -> QualificationStatus:
        """Effective qualification status at ``now``."""
        return qualification_status(
            self.qualifications, now, baseline=baseline, grace_days=grace_days
        )
