"""Group directory of the platform (``platform/groups.json``, RE-14, spec S-13 no. 1).

The core writes the file next to ``services.json`` and mounts it read-only.
It names every group of the realm with its immutable ``id``, its ``path``,
the display name in German and English and whether it is ``technical`` (role
bundles, ``papaia.technical=true``). It carries no members and no personal
data. Studio only reads it: no runtime right on the identity provider.

* **Recipients.** The share dialog offers the groups that are not technical,
  by display name.
* **Binding to the id.** A share names the group ``id``. Sign-ins carry group
  paths in ``groups`` (and, once the platform sends it, the ids in
  ``group_ids``); :func:`with_group_ids` adds the id of every group the person
  holds by path, so a share still matches after a rename or a move, as long
  as the directory has been rendered again. The gateway adds each group's bare
  name, which another group elsewhere in the tree may bear as well: a name
  counts only for a person whose sign-in carries no path at all (a client of
  an earlier release).

The file is checked by the kit's reader (schema, unique ids) and the last
valid version is kept when a newer one is broken.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Literal

from papaia_kit.catalog import GroupList, GroupsReader

from papaia_studio_core.principal import Principal

__all__ = ["DirectoryState", "GroupDirectory", "with_group_ids"]

DirectoryState = Literal["ok", "absent", "invalid"]

#: Indexes kept for older directory versions (one per digest); a handful is plenty.
_INDEX_CACHE = 4
_indexes: dict[str, dict[str, str]] = {}


def _index(directory: GroupList) -> dict[str, str]:
    """Group path (with and without the leading slash) -> group id."""
    cached = _indexes.get(directory.digest)
    if cached is not None:
        return cached
    index: dict[str, str] = {}
    for group in directory.groups:
        index[group.path] = group.id
        index.setdefault(group.path.lstrip("/"), group.id)
    if len(_indexes) >= _INDEX_CACHE:
        _indexes.pop(next(iter(_indexes)))
    _indexes[directory.digest] = index
    return index


def with_group_ids(principal: Principal, directory: GroupList | None) -> Principal:
    """``principal`` with the ids of the directory groups it holds by path added to ``groups``."""
    if directory is None or not principal.groups:
        return principal
    index = _index(directory)
    paths = {group for group in principal.groups if group.startswith("/")}
    ids = {index[name] for name in paths or principal.groups if name in index}
    if ids <= principal.groups:
        return principal
    return dataclasses.replace(principal, groups=principal.groups | frozenset(ids))


class GroupDirectory:
    """The installation's group list, read lazily and kept at its last valid version."""

    def __init__(self, path: Path | None) -> None:
        self._reader = GroupsReader(path) if path is not None else None

    def current(self) -> GroupList | None:
        """The last valid directory, or ``None`` when none is configured or present."""
        return None if self._reader is None else self._reader.get()

    def refresh(self) -> GroupList | None:
        """Read the file now (after ``catalog render``); returns the valid content."""
        return None if self._reader is None else self._reader.refresh()

    @property
    def state(self) -> DirectoryState:
        """``ok`` with a valid list, ``absent`` without file, ``invalid`` while it is broken."""
        if self._reader is None:
            return "absent"
        if self.current() is None:
            return "absent" if self._reader.status.absent or self._reader.status.ok else "invalid"
        return "ok"

    def enrich(self, principal: Principal) -> Principal:
        """:func:`with_group_ids` against the current directory."""
        return with_group_ids(principal, self.current())
