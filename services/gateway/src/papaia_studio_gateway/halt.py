"""The platform-wide emergency halt as the gateway sees it (spec S-06 no. 3, PLT-61, OPS-20).

The platform's host command writes ``state/halt.json`` (``{active, since,
reason, by}``) below the platform configuration folder, without the identity
service or any other running service. The papaia stack mounts the *folder*
read-only into the gateway (``/run/papaia-halt``): the file is replaced by a
rename, and a container that mounted the file itself would keep the old one.

:class:`HaltGuard` reads it the way every module does:

* :meth:`HaltGuard.check` before each write, send, delete, model call, flow
  start and delivery: one ``stat`` call, no network; the file is parsed again
  only when it changed. The halt therefore applies to the next effect after the
  command returned, well within the 10 s of OPS-20-A3 (wording of Ae-39).
* :meth:`HaltGuard.poll` from a timer every :data:`POLL_SECONDS`, for what has
  no effect to guard (the notice in the console, the log line).

Reading fails closed: a file that is not exactly the four fields, is larger
than :data:`MAX_FILE_BYTES`, is no regular file (a symbolic link) or cannot be
read, and a missing folder, all count as an active halt. No file means no
halt. Without a configured folder (stand-alone operation outside the papaia
stack) the guard never halts.

Reading own data stays possible during a halt; the gateway refuses only
effects (``STUDIO-HALT-002``). Setting and lifting are the platform's command;
the gateway never writes the folder.
"""

from __future__ import annotations

import json
import logging
import os
import stat
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Final

__all__ = [
    "HALT_FILE",
    "MAX_FILE_BYTES",
    "MODULE_CODE",
    "POLL_SECONDS",
    "REASON",
    "Effect",
    "HaltGuard",
    "HaltState",
    "parse",
    "read",
]

_LOG = logging.getLogger("papaia_studio.gateway.halt")

HALT_FILE: Final = "halt.json"
#: The timer re-reads the file at least this often, also without an effect to guard.
POLL_SECONDS: Final = 5.0
MAX_FILE_BYTES: Final = 4096
#: Reason code in decision log and error envelope; message key ``gateway.platform_halt``.
REASON: Final = "platform_halt"
#: Module code of the platform error table (spec S-06 no. 3).
MODULE_CODE: Final = "STUDIO-HALT-002"

_FIELDS: Final = frozenset({"active", "since", "reason", "by"})
_MAX_REASON: Final = 500
_MAX_BY: Final = 255


class Effect(StrEnum):
    """What the halt stops (security spec 4.11): everything that acts, nothing that reads."""

    WRITE = "write"
    SEND = "send"
    DELETE = "delete"
    MODEL = "model"
    FLOW_START = "flow_start"
    DELIVERY = "delivery"


@dataclass(frozen=True, slots=True)
class HaltState:
    """The halt as read; ``problem`` names why an unusable file counts as active."""

    active: bool
    since: int | None = None
    problem: str | None = None


_NO_HALT: Final = HaltState(False)


def _format_problem(document: Any) -> str | None:
    """Why ``document`` is not the documented format, or ``None``."""
    if not isinstance(document, dict) or set(document) != _FIELDS:
        return "unexpected fields"
    since, reason, by = document["since"], document["reason"], document["by"]
    checks = (
        (isinstance(document["active"], bool), "active is not a boolean"),
        (
            isinstance(since, int) and not isinstance(since, bool) and since >= 0,
            "since is not a time in seconds",
        ),
        (isinstance(reason, str) and len(reason) <= _MAX_REASON, "reason is not a short text"),
        (isinstance(by, str) and 0 < len(by) <= _MAX_BY, "by is not a name"),
    )
    return next((text for ok, text in checks if not ok), None)


def parse(data: bytes) -> HaltState:
    """The state in ``data``; anything but the documented format is an active halt."""
    if len(data) > MAX_FILE_BYTES:
        return HaltState(True, problem="larger than expected")
    try:
        document: Any = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return HaltState(True, problem="not JSON")
    problem = _format_problem(document)
    if problem is not None:
        return HaltState(True, problem=problem)
    # Reason and author stay in the file: the gateway neither logs nor shows them.
    return HaltState(document["active"], document["since"])


def read(path: Path) -> HaltState:
    """The state at ``path``: no file is no halt, an unreadable one is an active halt."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        if path.parent.is_dir():
            return _NO_HALT
        return HaltState(True, problem="halt folder missing")
    except OSError as exc:
        return HaltState(True, problem=f"unreadable ({type(exc).__name__})")
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            return HaltState(True, problem="not a regular file")
        return parse(handle.read(MAX_FILE_BYTES + 1))


class HaltGuard:
    """Reader of the platform halt; ``directory=None`` switches it off (stand-alone)."""

    def __init__(
        self,
        directory: Path | None = None,
        *,
        on_change: Callable[[HaltState], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._path = None if directory is None else directory / HALT_FILE
        self._key: tuple[object, ...] | None = None
        self._state = _NO_HALT
        self._on_change = on_change
        self._clock = clock
        self._checked_at: float | None = None

    @property
    def enabled(self) -> bool:
        """Whether a halt folder is configured."""
        return self._path is not None

    @property
    def checked_at(self) -> float | None:
        """Monotonic time of the last look at the file (readiness and tests)."""
        return self._checked_at

    def check(self) -> HaltState:
        """The current state: one ``stat``, parsed again only when the file changed."""
        path = self._path
        if path is None:
            return _NO_HALT
        key: tuple[object, ...] | None
        try:
            info = os.stat(path, follow_symlinks=False)
            key = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        except FileNotFoundError:
            key = ("missing", path.parent.is_dir())
        except OSError:
            key = None  # never cached: read() reports it as active
        if key is None or key != self._key:
            state = read(path)
            self._key = key
            if state != self._state:
                self._changed(self._state, state)
            self._state = state
        self._checked_at = self._clock()
        return self._state

    def halted(self) -> bool:
        """True while the platform halt is active (or the file is unusable)."""
        return self.check().active

    async def poll(self) -> None:
        """Timer step (every :data:`POLL_SECONDS`)."""
        self.check()

    def _changed(self, old: HaltState, new: HaltState) -> None:
        if new.active and not old.active:
            _LOG.warning("platform halt active", extra={"problem": new.problem})
        elif old.active and not new.active:
            _LOG.warning("platform halt lifted")
        if self._on_change is not None:
            self._on_change(new)
