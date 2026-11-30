"""Decision, reason codes and obligations shared by all evaluators.

Every authorization in the core (gateway calls, author actions, separation of
duties) returns the same :class:`Decision` shape, so services log, audit and
render denials uniformly. ``reason_code`` is a stable machine identifier; the
plain-language text comes from :mod:`papaia_studio_core.messages` and never contains
resource names, because the user may not be allowed to see them.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

__all__ = [
    "Decision",
    "Obligation",
    "ObligationKind",
    "ReasonCode",
]


class ReasonCode(StrEnum):
    """Stable reason codes. Values are part of the public API and logs."""

    OK = "ok"
    # gateway rule order (spec section 5.3)
    TENANT_MISMATCH = "tenant_mismatch"
    KILLED = "killed"
    UNDECLARED = "undeclared"
    UNAPPROVED = "unapproved"
    USER_FORBIDDEN = "user_forbidden"
    AUTHOR_CEILING = "author_ceiling"
    CLASS_POLICY = "class_policy"
    LLM_ROUTE_UNAVAILABLE = "llm_route_unavailable"
    CONSTRAINT = "constraint"
    RATE_LIMITED = "rate_limited"
    SCHEMA_DRIFT = "schema_drift"
    #: The platform service a connector was connected from is gone (ADR-0070).
    SOURCE_MISSING = "source_missing"
    # author actions (spec section 6.1)
    QUALIFICATION_REQUIRED = "qualification_required"
    QUALIFICATION_EXPIRED = "qualification_expired"
    ATTRIBUTE_REQUIRED = "attribute_required"
    ACCOUNT_NOT_PERSONAL = "account_not_personal"
    # review (spec section 6.2)
    SEPARATION_OF_DUTIES = "separation_of_duties"
    # release 0.2: run after rule 5 (author ceiling), before rule 6
    SERVICE_VIEW_CLASS = "service_view_class"
    KIOSK_NOT_ALLOWED = "kiosk_not_allowed"
    OFFLINE_NOT_ALLOWED = "offline_not_allowed"

    @property
    def message_key(self) -> str:
        """Key into :mod:`papaia_studio_core.messages`."""
        return f"policy.{self.value}"


class ObligationKind(StrEnum):
    """Duties the enforcing service must fulfil when a decision allows a call."""

    ROUTE_LLM_LOCAL_ONLY = "route_llm_local_only"
    ROUTE_LLM_LOCATIONS = "route_llm_locations"
    AGGREGATE_MIN_K = "aggregate_min_k"
    CONFIRM_DESTRUCTIVE = "confirm_destructive"
    LOG_DETAIL = "log_detail"
    MAX_ROWS = "max_rows"


@dataclass(frozen=True, slots=True)
class Obligation:
    """An obligation with an optional parameter.

    ``value`` carries ``k`` for ``aggregate_min_k``, the row cap for
    ``max_rows`` and a comma-separated, sorted location list for
    ``route_llm_locations``.
    """

    kind: ObligationKind
    value: str | int | None = None

    def __str__(self) -> str:
        return self.kind.value if self.value is None else f"{self.kind.value}={self.value}"


@dataclass(frozen=True, slots=True)
class Decision:
    """Result of an authorization check."""

    allow: bool
    reason_code: ReasonCode
    obligations: tuple[Obligation, ...] = ()

    @classmethod
    def permit(cls, obligations: tuple[Obligation, ...] = ()) -> Decision:
        """An allowing decision; obligations are de-duplicated and sorted."""
        return cls(True, ReasonCode.OK, tuple(sorted(set(obligations), key=str)))

    @classmethod
    def deny(cls, reason: ReasonCode) -> Decision:
        """A denying decision. Denials never carry obligations."""
        if reason is ReasonCode.OK:
            raise ValueError("a denial needs a reason other than 'ok'")
        return cls(False, reason, ())

    @property
    def message_key(self) -> str:
        """Key for the plain-language message of this decision."""
        return self.reason_code.message_key

    def obligation(self, kind: ObligationKind) -> Obligation | None:
        """The obligation of ``kind``, if present."""
        for item in self.obligations:
            if item.kind is kind:
                return item
        return None
