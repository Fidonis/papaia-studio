"""Which control-plane routes each channel may reach (ADR-0021, ADR-0030).

The rule table lives in :mod:`papaia_studio_core.channels` so that the control
plane checks exactly the same rules from the principal assertion (SR-06).
This module adapts it to the gateway's :class:`~papaia_studio_gateway.oauth.Channel`.
"""

from __future__ import annotations

from papaia_studio_core import channels as _rules
from papaia_studio_gateway.oauth import Channel

__all__ = ["channel_allows", "needs_step_up"]


def channel_allows(channel: Channel, method: str, path: str) -> bool:
    """Whether ``channel`` may send ``method`` to ``/api/v1/<path>``.

    ``path`` is relative to ``/api/v1/`` and already validated (no dot
    segments, no encoded separators).
    """
    return _rules.channel_allows(channel.value, method, path)


def needs_step_up(method: str, path: str) -> bool:
    """Whether a shell request must come from a recent sign-in."""
    return _rules.needs_step_up(method, path)
