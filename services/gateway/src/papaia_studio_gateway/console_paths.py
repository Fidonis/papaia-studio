"""Addresses of the console: moved paths, named targets and their objects (S-25, PLT-74).

- :data:`MOVED`: the old paths of the console and where they lead now. The
  document route answers ``308`` with the query kept (oberflaeche 7, RE-40);
  the moves of the kit's administration map are among them. Paths below an
  old path move along where the page had sub-pages.
- :data:`TARGETS`: Studio's named targets as ``deploy/papaia-addon/papaia-app.yaml``
  declares them in the catalog entry (``ui[].targets``, ``admin_url``).
- :func:`object_of`: the object a console path names (app, draft, handover,
  Flow task). The document route asks the owner of the object, as the person,
  whether it is there for them before it serves the page; otherwise the page
  is the kit's state "Nicht gefunden oder nicht erlaubt" (``403``), the same
  for an object of others and one that does not exist.

Addresses carry identifiers only, never names, titles or mail addresses.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Final, Literal

__all__ = [
    "ADMIN_URL",
    "MOVED",
    "TARGETS",
    "WAY_BACK_PREFIXES",
    "Move",
    "ObjectRef",
    "Target",
    "moved_to",
    "object_of",
    "takes_way_back",
]

#: The catalog's ``admin_url``: the target ``admin`` resolves to it (kit pages.md 1).
ADMIN_URL: Final = "/admin/emergency-stop"

Check = Literal["app", "draft", "handover", "task"]


@dataclass(frozen=True)
class Move:
    """``old`` answers ``308`` to ``new``; with ``below`` paths under ``old`` move under it."""

    old: str
    new: str
    below: str | None = None


#: Old path -> new path (S-25; the kit's admin map: ``/admin/halt``, ``/admin/stop``,
#: ``/admin/connect``, ``/review``). ``/admin/connections`` is the console's own earlier
#: address of the same page (the kit names the platform's ``/admin/connect`` instead).
#: ``/admin/audit`` leads into the manager and is answered from the admin map with the
#: catalog.
MOVED: Final[tuple[Move, ...]] = (
    Move("/my-apps", "/apps", below="/apps"),
    Move("/builder", "/build/new", below="/build"),
    Move("/inbox", "/tasks"),
    Move("/admin/catalog", "/admin/integrations/catalog"),
    Move("/admin/kill-switches", ADMIN_URL, below=ADMIN_URL),
    Move("/admin/halt", ADMIN_URL),
    Move("/admin/stop", ADMIN_URL),
    Move("/admin/connections", "/admin/integrations"),
    Move("/admin/connect", "/admin/integrations"),
    Move("/admin/data-flows", "/admin/data-paths", below="/admin/data-paths"),
    Move("/review", "/reviews"),
)

#: Paths below ``/builder`` that were never console pages: the builder MCP
#: server's resource (served beside the gateway, never moved).
_NOT_MOVED_BELOW: Final = frozenset({"/builder/mcp"})


def _plain(path: str) -> bool:
    """Whether every segment of ``path`` is non-empty and not ``.`` or ``..``."""
    return path.startswith("/") and all(s not in {"", ".", ".."} for s in path.split("/")[1:])


def moved_to(path: str) -> str | None:
    """The new address of an old console path, or ``None`` when ``path`` did not move.

    The router matches without regard to case, so the old part does too; the
    rest of the path is kept as it is.
    """
    if not _plain(path):
        return None
    lowered = path.lower()
    for move in MOVED:
        if lowered == move.old:
            return move.new
        if move.below is not None and lowered.startswith(move.old + "/"):
            first = "/".join(lowered.split("/")[:3])
            if first in _NOT_MOVED_BELOW:
                return None
            return move.below + path[len(move.old) :]
    return None


@dataclass(frozen=True)
class Target:
    """A named target of Studio's catalog entry."""

    name: str
    pattern: str
    after_done: str | None = None
    #: Which owner confirms the object of the placeholder.
    check: Check | None = None


#: Studio's named targets (oberflaeche 2.5, S-25); ``admin`` is the catalog's ``admin_url``.
TARGETS: Final[tuple[Target, ...]] = (
    Target("overview", "/"),
    Target("app", "/apps/{app_id}", check="app"),
    Target("app_run", "/run/{app_id}", check="app"),
    Target("draft", "/build/{draft_id}", check="draft"),
    Target("handover", "/handover/{handover_id}", check="handover"),
    Target("tasks", "/tasks"),
    Target("task", "/tasks/{task_id}", after_done="/tasks", check="task"),
)

#: Own pages beside an object address: they name no object.
_OWN_PAGES: Final = frozenset({"/apps/new", "/build/new", "/build/developers", "/build/catalog"})
#: Flow's task ids (integers), as ``GET /gw/v1/tasks/{task_id}`` accepts them.
_TASK_ID: Final = re.compile(r"[0-9]{1,18}")


#: Pages another module opens for one thing (an app, a task): only they name the way back.
WAY_BACK_PREFIXES: Final = ("/run/", "/a/", "/tasks/")


def takes_way_back(path: str) -> bool:
    """Whether the page at ``path`` tells the console where the person came from."""
    lowered = path.lower()
    return any(lowered.startswith(p) and len(lowered) > len(p) for p in WAY_BACK_PREFIXES)


@dataclass(frozen=True)
class ObjectRef:
    """The object a console path names; ``value`` is ``None`` when it is malformed."""

    check: Check
    value: str | None


def _object_value(check: Check, raw: str) -> str | None:
    if check == "task":
        return raw if _TASK_ID.fullmatch(raw) else None
    try:
        parsed = uuid.UUID(raw)
    except ValueError:
        return None
    # Only the canonical spelling: another one would name the same object twice.
    return raw if str(parsed) == raw else None


def object_of(path: str) -> ObjectRef | None:
    """The object of a target with a placeholder that ``path`` names (or lies below)."""
    lowered = path.lower().rstrip("/")
    if lowered in _OWN_PAGES or any(lowered.startswith(p + "/") for p in _OWN_PAGES):
        return None
    segments = path.split("/")
    for target in TARGETS:
        if target.check is None:
            continue
        pattern = target.pattern.split("/")
        if len(segments) < len(pattern):
            continue
        if [s.lower() for s in segments[: len(pattern) - 1]] != pattern[:-1]:
            continue
        raw = segments[len(pattern) - 1]
        if raw == "" and len(segments) == len(pattern):
            # ``/apps/``: the list, not an object.
            return None
        if target.check == "task" and len(segments) != len(pattern):
            # A Flow task has no pages below it.
            return ObjectRef("task", None)
        return ObjectRef(target.check, _object_value(target.check, raw))
    return None
