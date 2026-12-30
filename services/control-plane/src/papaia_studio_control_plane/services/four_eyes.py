"""The platform four-eyes setting in the control plane (E-18, S-14 Nr. 3).

Read on every decision from the platform catalogue the core renders
(``PAPAIA_STUDIO_CP_PLATFORM_SERVICES_FILE``) and from the service's security
profile; see :mod:`papaia_studio_core.four_eyes` for the rule. A catalogue that
cannot be read counts as ``on`` (fail closed). Studio without the platform (mode
``standalone``, no catalogue configured) follows the operator's
``PAPAIA_STUDIO_CP_STANDALONE_FOUR_EYES``, by default ``on``.

The file is small and read only when an approval is decided or the setup
page asks, so a change the operator makes in the core takes effect at the
next request without a restart.

The setting is the one switch for every approval (Fidonis/papaia#808):
reviews, connections and every other configuration change, policies, kill
switches, data-subject requests and the audit-relevant flag. Each decision
point calls :func:`decide_own` with whether the caller is the person who
submitted what she decides on; role, step-up, deadline and reason checks stay
with the route.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from papaia_studio_control_plane.errors import forbidden
from papaia_studio_control_plane.settings import Settings
from papaia_studio_core.four_eyes import (
    MAX_BYTES,
    FourEyesSetting,
    read_four_eyes,
    self_approval_detail,
    standalone_four_eyes,
)

__all__ = ["current", "decide_own"]


def _read(path: Path) -> bytes | None:
    """At most ``MAX_BYTES + 1`` bytes (so an oversized file is recognised), or ``None``."""
    try:
        with path.open("rb") as handle:
            return handle.read(MAX_BYTES + 1)
    except OSError:
        return None


def current(settings: Settings) -> FourEyesSetting:
    """The setting in effect for this installation."""
    path = settings.platform_services_file
    if path is None and settings.mode == "standalone":
        return standalone_four_eyes(settings.standalone_four_eyes, settings.security_profile)
    data = _read(path) if path is not None else None
    return read_four_eyes(data, settings.security_profile)


def decide_own(settings: Settings, *, own: bool, detail: str) -> Mapping[str, bool]:
    """Trail detail of a decision; refuses the submitter while four eyes are on.

    ``own`` says whether the caller submitted what she decides on (under any
    of her accounts). Not own: ``{}``. Own while the setting is on (always in
    ``kritis``, and when the catalogue cannot be read): ``403
    four_eyes_required`` with ``detail``. Own while it is off:
    ``{"selbstfreigabe": True}`` for the trail event of the decision.
    """
    if not own:
        return {}
    setting = current(settings)
    if setting.required:
        raise forbidden("four_eyes_required", detail)
    return self_approval_detail(setting, self_approval=True)
