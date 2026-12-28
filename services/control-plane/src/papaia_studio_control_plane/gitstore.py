"""Internal Git repository per app (spec principle 8: one history).

Every change from the console, CLI or builder is a commit in a bare
repository at ``<git_root>/<tenant>/<app_id>.git``. The control plane writes
objects directly with dulwich (no working tree, no shell-out to ``git``).

* Branches (``refs/heads/<draft>``) are drafts. Ref updates are
  compare-and-swap against the expected parent, so two writers racing on the
  same draft cannot silently overwrite each other; the caller additionally
  holds a per-app advisory lock so the database index and the ref move
  together.
* Commit authors are **pseudonyms** (``<pseudonym>@<tenant>.papaia-studio.invalid``):
  Git history is immutable, and an app repository must not contain personal
  data (VER-09). The database index maps commits to subjects for separation
  of duties and can be erased; the trail mapping key re-identifies.
* Paths go through the same normalisation as the check pipeline, so a
  commit can never contain ``..``, absolute paths or backslashes.

dulwich is synchronous; services call these methods via ``asyncio.to_thread``.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import uuid
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import cast

from dulwich.diff_tree import tree_changes
from dulwich.errors import NotCommitError
from dulwich.objects import Blob, Commit, ObjectID, ShaFile, Tree
from dulwich.refs import Ref
from dulwich.repo import Repo
from dulwich.walk import Walker

from papaia_studio_core.checks.bundle import normalize_bundle_path

__all__ = [
    "BRANCH_PATTERN",
    "CommitsBehind",
    "FileChange",
    "GitConflictError",
    "GitStore",
    "GitStoreError",
]

BRANCH_PATTERN = r"^[a-z0-9][a-z0-9-]{0,39}$"
_BRANCH_RE = re.compile(BRANCH_PATTERN)
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_FILE_MODE = stat.S_IFREG | 0o644
_TREE_MODE = stat.S_IFDIR


class GitStoreError(ValueError):
    """Invalid input (path, branch, sha) or missing object."""


class GitConflictError(RuntimeError):
    """The draft head moved since the caller read it."""


@dataclass(frozen=True, slots=True)
class FileChange:
    """Write ``content`` to ``path``; ``content=None`` deletes the file."""

    path: str
    content: bytes | None


@dataclass(frozen=True, slots=True)
class CommitsBehind:
    """Commits whose work a version contains; ``reaches_start``: one of them has no parent."""

    commits: frozenset[str]
    reaches_start: bool


def _ref(branch: str) -> Ref:
    if not _BRANCH_RE.match(branch):
        raise GitStoreError("invalid draft name")
    return cast(Ref, f"refs/heads/{branch}".encode("ascii"))


def _oid(sha: str) -> ObjectID:
    if not _SHA_RE.match(sha):
        raise GitStoreError("invalid commit id")
    return cast(ObjectID, sha.encode("ascii"))


class GitStore:
    """Bare repositories below ``root``."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def path(self, tenant: str, app_id: str) -> Path:
        """Repository path of an app."""
        return self._root / tenant / f"{app_id}.git"

    def remove(self, tenant: str, app_id: str) -> bool:
        """Delete the app's repository with its whole history; ``False`` when absent.

        The repository is renamed away first, so no reader opens half of it.
        """
        path = self.path(tenant, str(uuid.UUID(app_id)))
        if not path.is_dir():
            return False
        doomed = path.with_name(f".{path.name}-erased-{os.urandom(4).hex()}")
        path.rename(doomed)
        shutil.rmtree(doomed)
        return True

    def _open(self, tenant: str, app_id: str) -> Repo:
        path = self.path(tenant, app_id)
        if not path.is_dir():
            raise GitStoreError("repository does not exist")
        return Repo(str(path))

    def init(self, tenant: str, app_id: str) -> None:
        """Create the bare repository (idempotent)."""
        path = self.path(tenant, app_id)
        if path.is_dir():
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        Repo.init_bare(str(path), mkdir=True).close()

    def head(self, tenant: str, app_id: str, branch: str) -> str | None:
        """Commit id at the tip of ``branch``."""
        with self._open(tenant, app_id) as repo:
            ref = _ref(branch)
            if ref not in repo.refs:
                return None
            return repo.refs[ref].decode("ascii")

    def _flatten(self, repo: Repo, tree_id: ObjectID, prefix: str = "") -> dict[str, ObjectID]:
        result: dict[str, ObjectID] = {}
        tree = repo[tree_id]
        if not isinstance(tree, Tree):  # pragma: no cover - repository corruption
            raise GitStoreError("object is not a tree")
        for entry in tree.items():
            name = entry.path.decode("utf-8")
            full = f"{prefix}{name}"
            if stat.S_ISDIR(entry.mode):
                result.update(self._flatten(repo, entry.sha, f"{full}/"))
            else:
                result[full] = entry.sha
        return result

    def _commit(self, repo: Repo, sha: str) -> Commit:
        try:
            obj = repo[_oid(sha)]
        except KeyError as exc:
            raise GitStoreError("unknown commit") from exc
        if not isinstance(obj, Commit):
            raise GitStoreError("object is not a commit")
        return obj

    @staticmethod
    def _build_tree(files: Mapping[str, ObjectID], objects: list[ShaFile]) -> ObjectID:
        nested: dict[str, object] = {}
        for path, blob_id in files.items():
            parts = path.split("/")
            node = nested
            for part in parts[:-1]:
                child = node.setdefault(part, {})
                if not isinstance(child, dict):
                    raise GitStoreError("a path is used both as file and directory")
                node = child
            if isinstance(node.get(parts[-1]), dict):
                raise GitStoreError("a path is used both as file and directory")
            node[parts[-1]] = blob_id

        def build(node: dict[str, object]) -> ObjectID:
            tree = Tree()
            for name, value in sorted(node.items()):
                if isinstance(value, dict):
                    tree.add(name.encode("utf-8"), _TREE_MODE, build(value))
                else:
                    tree.add(name.encode("utf-8"), _FILE_MODE, cast(ObjectID, value))
            objects.append(tree)
            return tree.id

        return build(nested)

    def commit(  # noqa: PLR0913 - a commit has this many facts
        self,
        tenant: str,
        app_id: str,
        *,
        branch: str,
        parent: str | None,
        changes: Iterable[FileChange],
        author: str,
        message: str,
        when: datetime,
        base: str | None = None,
    ) -> str:
        """Create a commit on ``branch`` and move the ref from ``parent``.

        ``base`` seeds a new branch from another commit (fork or new draft);
        it is only allowed when ``parent`` is ``None``.
        """
        ref = _ref(branch)
        with self._open(tenant, app_id) as repo:
            start = parent or base
            files: dict[str, ObjectID] = {}
            if start is not None:
                files = self._flatten(repo, self._commit(repo, start).tree)
            objects: list[ShaFile] = []
            for change in changes:
                path = normalize_bundle_path(change.path)
                if path is None:
                    raise GitStoreError("invalid file path")
                if change.content is None:
                    if files.pop(path, None) is None:
                        raise GitStoreError("cannot delete a file that does not exist")
                    continue
                blob = Blob.from_string(change.content)
                objects.append(blob)
                files[path] = blob.id
            tree_id = self._build_tree(files, objects)
            commit = Commit()
            commit.tree = tree_id
            commit.parents = [_oid(parent)] if parent else []
            ident = author.encode("utf-8")
            commit.author = commit.committer = ident
            timestamp = int(when.timestamp())
            commit.author_time = commit.commit_time = timestamp
            commit.author_timezone = commit.commit_timezone = 0
            commit.encoding = b"UTF-8"
            commit.message = message.encode("utf-8")
            objects.append(commit)
            repo.object_store.add_objects([(obj, None) for obj in objects])
            if parent is None:
                if not repo.refs.add_if_new(ref, commit.id):
                    raise GitConflictError("draft already exists")
            elif not repo.refs.set_if_equals(ref, _oid(parent), commit.id):
                raise GitConflictError("draft head moved")
            return commit.id.decode("ascii")

    def files_at(self, tenant: str, app_id: str, sha: str) -> dict[str, bytes]:
        """All files of a commit."""
        with self._open(tenant, app_id) as repo:
            flat = self._flatten(repo, self._commit(repo, sha).tree)
            result: dict[str, bytes] = {}
            for path, blob_id in flat.items():
                blob = repo[blob_id]
                if isinstance(blob, Blob):
                    result[path] = blob.as_raw_string()
            return result

    def commits_between(
        self, tenant: str, app_id: str, head: str, exclude: str | None
    ) -> list[str]:
        """Commit ids reachable from ``head`` but not from ``exclude`` (newest first)."""
        with self._open(tenant, app_id) as repo:
            self._commit(repo, head)
            excluded = [_oid(exclude)] if exclude else None
            try:
                walker = Walker(repo.object_store, [_oid(head)], exclude=excluded)
                return [entry.commit.id.decode("ascii") for entry in walker]
            except (KeyError, NotCommitError) as exc:  # pragma: no cover - corruption
                raise GitStoreError("history is not readable") from exc

    def commits_behind(
        self, tenant: str, app_id: str, head: str, reviewed: Collection[str]
    ) -> CommitsBehind:
        """Commits whose work is in ``head`` but in none of the ``reviewed`` versions.

        Those since the reviewed versions ``head`` builds on, and every commit of
        the app, on any draft, that wrote a file of ``head`` which no reviewed
        version has at this path. Content equal to a reviewed version has none.
        """
        with self._open(tenant, app_id) as repo:
            top = self._commit(repo, head)
            trees = [self._commit(repo, sha).tree for sha in sorted(set(reviewed))]
            if top.tree in trees:
                return CommitsBehind(frozenset(), reaches_start=False)
            try:
                history = [e.commit for e in Walker(repo.object_store, [_oid(head)])]
                known = {c.id for c in history}
                built_on = [_oid(sha) for sha in reviewed if _oid(sha) in known]
                walk = Walker(repo.object_store, [_oid(head)], exclude=built_on or None)
                found = {e.commit.id: e.commit for e in walk}
                seen: set[tuple[str, ObjectID]] = set()
                for tree in set(trees):
                    seen |= self._flatten(repo, tree).items()
                fresh = {
                    blob
                    for path, blob in self._flatten(repo, top.tree).items()
                    if (path, blob) not in seen
                }
                if fresh:
                    for entry in Walker(repo.object_store, [*self._heads(repo), _oid(head)]):
                        commit = entry.commit
                        if commit.id not in found and self._writes(repo, commit, fresh):
                            found[commit.id] = commit
            except (KeyError, NotCommitError) as exc:  # pragma: no cover - corruption
                raise GitStoreError("history is not readable") from exc
            return CommitsBehind(
                frozenset(sha.decode("ascii") for sha in found),
                reaches_start=any(not c.parents for c in found.values()),
            )

    @staticmethod
    def _heads(repo: Repo) -> list[ObjectID]:
        return sorted({repo.refs[r] for r in repo.refs.allkeys() if r.startswith(b"refs/heads/")})

    @staticmethod
    def _writes(repo: Repo, commit: Commit, blobs: Collection[ObjectID]) -> bool:
        """Whether ``commit`` put one of ``blobs`` at a path its parent did not have it at."""
        parent = repo[commit.parents[0]] if commit.parents else None
        before = parent.tree if isinstance(parent, Commit) else None
        return any(
            change.new is not None and change.new.sha in blobs
            for change in tree_changes(repo.object_store, before, commit.tree)
        )

    def is_ancestor(self, tenant: str, app_id: str, ancestor: str, descendant: str) -> bool:
        """True when ``ancestor`` is reachable from ``descendant``."""
        with self._open(tenant, app_id) as repo:
            self._commit(repo, descendant)
            walker = Walker(repo.object_store, [_oid(descendant)])
            return any(entry.commit.id.decode("ascii") == ancestor for entry in walker)
