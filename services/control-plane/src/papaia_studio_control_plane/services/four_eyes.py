"""The platform four-eyes setting in the control plane (E-18, S-14 Nr. 3).

Read on every decision from the platform catalogue the core renders
(``PAPAIA_STUDIO_CP_PLATFORM_SERVICES_FILE``) and from the service's security
profile; see :mod:`papaia_studio_core.four_eyes` for the rule. Without a
configured or readable catalogue the setting is ``on`` (fail closed), so a
standalone installation keeps its second person.

The file is small and read only when an approval is decided or the setup
page asks, so a change the operator makes in the core takes effect at the
next request without a restart.
"""

from __future__ import annotations

from pathlib import Path

from papaia_studio_control_plane.settings import Settings
from papaia_studio_core.four_eyes import MAX_BYTES, FourEyesSetting, read_four_eyes

__all__ = ["current"]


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
    data = _read(path) if path is not None else None
    return read_four_eyes(data, settings.security_profile)
