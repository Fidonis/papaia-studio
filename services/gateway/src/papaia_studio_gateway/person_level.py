"""The person's qualification level as the control plane counts it, for what the console offers.

A token names a level only when the installation sets one (``ty_qual`` or a
group). A fresh installation sets none, and still everybody may build private
apps: the active preset gives a base level, and training inside Studio adds to
it. Only the control plane knows both. A console that looked at the token alone
hid "Neue App" from everybody and refused the builder's address.

The same answer says whether the person may have reviews to decide without
holding a review role (``reviewer``): a colleague who may approve as a peer.

Both decide what is shown and which page opens; every right is checked
again by the control plane on each call. They are kept for a few seconds per
person, because every page of the console asks for them.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from typing import Final

import httpx

from papaia_studio_core.qualification import QualificationLevel
from papaia_studio_gateway.claims import Identity

__all__ = ["LEVEL_PATH", "PersonLevels"]

LEVEL_PATH: Final = "/api/v1/qualifications/me"
_KEEP_SECONDS: Final = 20.0
_KEEP_PERSONS: Final = 4096
_OK: Final = 200

#: Reads a path of the control plane's API as the person; ``None`` if unreachable.
Read = Callable[[str], Awaitable[httpx.Response | None]]


def _asserted(identity: Identity) -> int:
    return 0 if identity.qualification is None else int(identity.qualification)


def _facts(response: httpx.Response | None) -> tuple[int, bool] | None:
    if response is None or response.status_code != _OK:
        return None
    try:
        body = response.json()
        return int(QualificationLevel.parse(body["level"])), body.get("reviewer") is True
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


class PersonLevels:
    """Levels by person, read from the control plane and kept for a short time."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._kept: OrderedDict[tuple[str, str, int], tuple[float, int, bool]] = OrderedDict()

    async def of(self, identity: Identity, read: Read) -> int:
        """The person's level now; the one of the token while the control plane does not answer."""
        return (await self._read(identity, read))[0]

    async def reviews(self, identity: Identity, read: Read) -> bool:
        """Whether reviews may wait for the person although no review role says so."""
        return (await self._read(identity, read))[1]

    async def _read(self, identity: Identity, read: Read) -> tuple[int, bool]:
        asserted = _asserted(identity)
        key = (identity.tenant, identity.sub, asserted)
        kept = self._kept.get(key)
        now = self._clock()
        if kept is not None and now < kept[0]:
            return kept[1], kept[2]
        facts = _facts(await read(LEVEL_PATH))
        if facts is None:
            return asserted, False
        self._kept[key] = (now + _KEEP_SECONDS, *facts)
        self._kept.move_to_end(key)
        while len(self._kept) > _KEEP_PERSONS:
            self._kept.popitem(last=False)
        return facts
