"""Platform roles (docs/security/security-model.md section 7) and approver roles.

Roles arrive as the ``ty_roles`` claim of the principal assertion; the
gateway maps IdP groups to these names (``RoleMapping``). Administrative
powers are split so that no single role can both act and hide the action.
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum

from papaia_studio_core.risk import ApproverRole

__all__ = [
    "COMPLIANCE_READERS",
    "Role",
    "approver_platform_role",
]


class Role(StrEnum):
    """Roles known to the control plane."""

    PLATFORM_ADMIN = "platform_admin"
    CONNECTOR_ADMIN = "connector_admin"
    KILLSWITCH = "killswitch"
    PRIVACY_COORDINATOR = "privacy_coordinator"
    ISO_BREAKGLASS = "iso_breakglass"
    HELPDESK = "helpdesk"
    QUALIFICATION_ADMIN = "qualification_admin"
    INVENTORY_ADMIN = "inventory_admin"
    WORKS_COUNCIL_READER = "works_council_reader"
    DPO_READER = "dpo_reader"
    AUDITOR = "auditor"
    # approver roles (review matrix, spec section 6.2)
    TEAM_REVIEWER = "team_reviewer"
    DATA_OWNER = "data_owner"
    ISO = "iso"
    DPO = "dpo"
    WORKS_COUNCIL = "works_council"


#: Read-only compliance roles: registry, approvals, aggregated usage, trail.
COMPLIANCE_READERS = frozenset({Role.WORKS_COUNCIL_READER, Role.DPO_READER, Role.AUDITOR})

_APPROVER_TO_ROLE = {
    ApproverRole.TEAM_REVIEWER: Role.TEAM_REVIEWER,
    ApproverRole.DATA_OWNER: Role.DATA_OWNER,
    ApproverRole.ISO: Role.ISO,
    ApproverRole.DPO: Role.DPO,
    ApproverRole.WORKS_COUNCIL: Role.WORKS_COUNCIL,
}


def approver_platform_role(role: ApproverRole) -> Role | None:
    """Platform role a principal needs to act as ``role`` in a review.

    ``None`` for :attr:`ApproverRole.PEER`: a peer holds no platform role; any
    other person whose qualification permits sharing at the release's reach
    may approve (small organisations, ADR-0037). Separation of duties applies
    to peers exactly as to role holders.
    """
    return _APPROVER_TO_ROLE.get(role)


def review_recipients(role: str, fallback_roles: Iterable[str]) -> list[Role]:
    """Platform roles told about a review that needs ``role`` (M9, S2).

    A ``peer`` holds no platform role, so the preset's fallback roles
    (``review_fallback.notify_roles``) are told instead; every other approver
    role maps to the platform role of the same name. Unknown names are skipped
    rather than failing the release request.
    """
    if role == ApproverRole.PEER.value:
        names: Iterable[str] = fallback_roles
    else:
        names = (role,)
    return [Role(n) for n in names if n in Role._value2member_map_]
