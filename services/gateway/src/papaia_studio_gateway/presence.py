"""Pages that are merely open: they are neither activity nor a load (ADR-0109).

Every open page asks ``GET /gw/v1/halt`` about every ten seconds. Two things
follow from that:

* **It is no activity.** A page nobody uses must reach the idle timeout. The
  console marks what it asks by itself with :data:`BACKGROUND_HEADER`; such a
  request reads the session but does not renew ``last_seen``. The mark can only
  shorten a session: whoever leaves it out gets the ordinary rule.
* **It must cost next to nothing.** :class:`SessionGlances` keeps what the
  database said about a session for a few seconds, for that one route. The route
  returns flags and no data, so a session ended on another replica may see them a
  moment longer; sign-out and revocation on this replica take effect at once.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from fastapi import Request

from papaia_studio_gateway.sessions import Session

__all__ = ["BACKGROUND_HEADER", "GLANCE_TTL", "SessionGlances", "is_background"]

#: Set by the console on reads nobody caused.
BACKGROUND_HEADER = "x-papaia-studio-background"
#: How long the halt route goes without the database for one session.
GLANCE_TTL = timedelta(seconds=30)
_LIMIT = 20_000


def is_background(request: Request) -> bool:
    """Whether the console says that nobody caused this request."""
    return request.headers.get(BACKGROUND_HEADER) == "1"


@dataclass(slots=True)
class SessionGlances:
    """Sessions as last read, by id digest."""

    #: Grows with every removal: a read that began before it must not be kept.
    epoch: int = 0
    _rows: dict[bytes, tuple[Session, datetime]] = field(default_factory=dict)

    def get(self, id_hash: bytes, now: datetime) -> Session | None:
        """The session, unless it was read too long ago."""
        found = self._rows.get(id_hash)
        if found is None or not timedelta(0) <= now - found[1] < GLANCE_TTL:
            return None
        return found[0]

    def put(self, session: Session, now: datetime, *, epoch: int) -> None:
        """Keep a session read since ``epoch`` was taken."""
        if epoch != self.epoch:
            return
        self._rows.pop(session.id_hash, None)
        self._rows[session.id_hash] = (session, now)
        while len(self._rows) > _LIMIT:
            self._rows.pop(next(iter(self._rows)))

    def forget(self, id_hash: bytes) -> None:
        """One session ended."""
        self.epoch += 1
        self._rows.pop(id_hash, None)

    def forget_where(self, ended: Callable[[Session], bool]) -> None:
        """Sessions ended or changed that another replica may have deleted already."""
        self.epoch += 1
        for id_hash in [k for k, (session, _) in self._rows.items() if ended(session)]:
            del self._rows[id_hash]
