"""The platform four-eyes setting, as Studio reads it (E-18, S-14 Nr. 3).

One installation setting ``approvals.four_eyes`` (``on``/``off``) in the
platform catalogue the core renders (``platform/services.json``) decides for
every module whether an approval needs a second person. As part of the platform
Studio keeps no setting of its own; no preset and no size profile switches
anything here. Without the platform the operator's own value counts
(:func:`standalone_four_eyes`).

* Security profile ``kritis`` (Studio's own or the catalogue's) is always
  ``on``.
* Otherwise the catalogue's value counts; a catalogue without the block means
  the platform default ``off``.
* Fail closed: no catalogue configured, an unreadable or oversized file, an
  unknown profile or any value other than exactly ``on``/``off`` count as
  ``on``.

The setting decides the *person* rule only: whether the submitter (requester,
author, co-author, a linked account of them) may approve her own change.
Whether the approver holds the reviewer, data-owner or administrator role
stays the server-side role check of each route, and functional accounts never
approve. While the setting is off, an approval by the submitter carries the
audit flag ``selbstfreigabe: true``.

The reader parses only the fields it needs (``format``, ``security_profile``,
``approvals``); the services list is validated where offered sources are read.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Final, Literal

from papaia_studio_core.security_profile import SecurityProfile
from papaia_studio_core.sod import SodViolation

__all__ = [
    "FOUR_EYES_DEFAULT",
    "KIT_SELF_REVIEW_CODE",
    "MAX_BYTES",
    "SELF_APPROVAL_FLAG",
    "SELF_REVIEW_CODE",
    "SELF_REVIEW_MESSAGE_KEY",
    "FourEyes",
    "FourEyesSetting",
    "Source",
    "read_four_eyes",
    "self_approval_detail",
    "standalone_four_eyes",
    "waivable",
]

FourEyes = Literal["on", "off"]
#: ``kritis``: forced on; ``catalog``: the catalogue's value or its default;
#: ``unavailable``: no readable catalogue, forced on (fail closed);
#: ``standalone``: Studio without the platform, the operator's value.
Source = Literal["kritis", "catalog", "standalone", "unavailable"]

FOUR_EYES_DEFAULT: Final[FourEyes] = "off"
SELF_APPROVAL_FLAG: Final = "selbstfreigabe"
#: Studio's message for a refused self-review (alias of the kit code below).
SELF_REVIEW_CODE: Final = "STUDIO-REVIEW-001"
KIT_SELF_REVIEW_CODE: Final = "PK-REVIEW-SELF"
SELF_REVIEW_MESSAGE_KEY: Final = "review.self"
#: Same bound as the services catalogue; larger files are refused unread.
MAX_BYTES: Final = 1024 * 1024
_FORMAT: Final = "papaia.platform-services/1"

#: Violations that only say "the approver is the submitter (or acts for her)".
#: While four eyes are off they do not block; anything else always does.
_PERSON_VIOLATIONS: Final = frozenset(
    {
        SodViolation.APPROVER_IS_REQUESTER,
        SodViolation.APPROVER_IS_AUTHOR,
        SodViolation.APPROVER_AUTHORED_FORK_ORIGIN,
        SodViolation.LINKED_ACCOUNT,
        SodViolation.DELEGATED_BY_INVOLVED_PERSON,
    }
)


@dataclass(frozen=True, slots=True)
class FourEyesSetting:
    """The value in effect and where it came from."""

    value: FourEyes
    source: Source

    @property
    def required(self) -> bool:
        """True when an approval needs a second person."""
        return self.value == "on"


_ON_KRITIS: Final = FourEyesSetting("on", "kritis")
_ON_UNAVAILABLE: Final = FourEyesSetting("on", "unavailable")


def _document(data: bytes | None) -> dict[str, object] | None:
    """The catalogue as a JSON object of the right format, else ``None``."""
    if data is None or len(data) > MAX_BYTES:
        return None
    try:
        document = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(document, dict) or document.get("format") != _FORMAT:
        return None
    return document


def _stated(document: dict[str, object]) -> FourEyesSetting:
    """The value a ``standard`` catalogue states (its default without a block)."""
    if "approvals" not in document:
        return FourEyesSetting(FOUR_EYES_DEFAULT, "catalog")
    approvals = document["approvals"]
    if not isinstance(approvals, dict) or set(approvals) - {"four_eyes"}:
        return _ON_UNAVAILABLE
    value = approvals.get("four_eyes", FOUR_EYES_DEFAULT)
    # Compare by type as well: only the exact strings count.
    if type(value) is str and value in ("on", "off"):
        return FourEyesSetting("on" if value == "on" else "off", "catalog")
    return _ON_UNAVAILABLE


def read_four_eyes(data: bytes | None, profile: SecurityProfile) -> FourEyesSetting:
    """The setting in effect from the catalogue bytes (``None``: no catalogue)."""
    if profile is SecurityProfile.KRITIS:
        return _ON_KRITIS
    document = _document(data)
    if document is None:
        return _ON_UNAVAILABLE
    stated = document.get("security_profile", SecurityProfile.STANDARD.value)
    if stated == SecurityProfile.KRITIS.value:
        return _ON_KRITIS
    if stated != SecurityProfile.STANDARD.value:
        return _ON_UNAVAILABLE
    return _stated(document)


def standalone_four_eyes(value: FourEyes, profile: SecurityProfile) -> FourEyesSetting:
    """The setting of an installation without the platform; ``kritis`` stays on."""
    if profile is SecurityProfile.KRITIS:
        return _ON_KRITIS
    return FourEyesSetting(value, "standalone")


def waivable(violations: Iterable[SodViolation]) -> bool:
    """Whether ``violations`` are all person violations (and there is at least one)."""
    found = set(violations)
    return bool(found) and found <= _PERSON_VIOLATIONS


def self_approval_detail(setting: FourEyesSetting, *, self_approval: bool) -> Mapping[str, bool]:
    """Audit detail of an approval: ``{"selbstfreigabe": True}`` for a self-approval.

    Raises :class:`ValueError` for a self-approval while four eyes are on; the
    caller must have refused it before.
    """
    if not self_approval:
        return {}
    if setting.required:
        raise ValueError("self-approval while four eyes are required")
    return {SELF_APPROVAL_FLAG: True}
