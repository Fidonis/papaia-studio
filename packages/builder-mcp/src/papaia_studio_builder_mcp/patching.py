"""Strict unified-diff parsing and application for ``apply_patch``.

A builder client edits drafts only through unified diffs. Patches are
untrusted input from a remote LLM, so the parser is deliberately narrow:

* text patches only (no ``GIT binary patch``, no mode changes, renames or
  copies); line endings are preserved as found in the target file;
* every path is normalised like a bundle path (no absolute paths, no ``..``,
  no backslashes) and no path segment may start with ``.`` (``.git``,
  ``.env``): such files are not part of an app bundle;
* bounded: patch size, number of files and hunks, and the size of every
  resulting file and of the whole bundle;
* exact: hunk headers must match their bodies, context lines must match the
  file. A hunk may apply at an offset (the file changed above it) but never
  with fuzz, and hunks must not overlap.

The result is a new ``{path: bytes}`` mapping plus the list of changes; the
caller commits it. Nothing here touches the filesystem.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final

from papaia_studio_core.checks import SizeLimits
from papaia_studio_core.checks.bundle import normalize_bundle_path

__all__ = [
    "MAX_FILES_PER_PATCH",
    "MAX_HUNKS_PER_FILE",
    "MAX_PATCH_BYTES",
    "FilePatch",
    "Hunk",
    "PatchError",
    "PatchResult",
    "apply_patch",
    "parse_patch",
]

MAX_PATCH_BYTES: Final = 256 * 1024
MAX_FILES_PER_PATCH: Final = 50
MAX_HUNKS_PER_FILE: Final = 200
DEV_NULL: Final = "/dev/null"

_HUNK_HEADER: Final = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_IGNORED_GIT_HEADERS: Final = ("index ", "new file mode 100644", "deleted file mode 100644")
_REJECTED_GIT_HEADERS: Final = (
    "old mode",
    "new mode",
    "new file mode",
    "deleted file mode",
    "rename from",
    "rename to",
    "copy from",
    "copy to",
    "similarity index",
    "dissimilarity index",
    "GIT binary patch",
    "Binary files",
)


class PatchError(ValueError):
    """The patch is invalid or does not apply; the message is safe to show."""


@dataclass(frozen=True, slots=True)
class Hunk:
    """One hunk: old start line (1-based) and the body lines with their prefix."""

    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: tuple[str, ...]
    #: Whether the last old/new line lacks a trailing newline ("\\ No newline").
    old_no_newline: bool = False
    new_no_newline: bool = False


@dataclass(frozen=True, slots=True)
class FilePatch:
    """Changes to one file. ``old_path`` ``None`` creates, ``new_path`` ``None`` deletes."""

    old_path: str | None
    new_path: str | None
    hunks: tuple[Hunk, ...]

    @property
    def path(self) -> str:
        """The file the patch applies to."""
        path = self.new_path or self.old_path
        if path is None:  # pragma: no cover - excluded by the parser
            raise PatchError("A file patch has no path.")
        return path


@dataclass(frozen=True, slots=True)
class PatchResult:
    """Files after the patch and what changed."""

    files: dict[str, bytes]
    written: tuple[str, ...] = field(default_factory=tuple)
    deleted: tuple[str, ...] = field(default_factory=tuple)


def _clean_path(raw: str, prefix: str) -> str | None:
    """Path from a ``---``/``+++`` header; ``None`` for ``/dev/null``."""
    value = raw.split("\t", 1)[0].strip()
    if value == DEV_NULL:
        return None
    if value.startswith(prefix):
        value = value[len(prefix) :]
    path = normalize_bundle_path(value)
    if path is None or any(part.startswith(".") for part in path.split("/")):
        raise PatchError(f"The path '{value[:200]}' is not allowed in an app.")
    return path


def _parse_hunk(lines: list[str], index: int, header: re.Match[str]) -> tuple[Hunk, int]:
    old_start, new_start = int(header.group(1)), int(header.group(3))
    old_count = int(header.group(2)) if header.group(2) is not None else 1
    new_count = int(header.group(4)) if header.group(4) is not None else 1
    body: list[str] = []
    seen_old = seen_new = 0
    old_no_newline = new_no_newline = False
    while index < len(lines) and (seen_old < old_count or seen_new < new_count):
        line = lines[index]
        tag = line[:1]
        if tag == " " or line == "":
            seen_old += 1
            seen_new += 1
            body.append(" " + line[1:])
        elif tag == "-":
            seen_old += 1
            body.append(line)
        elif tag == "+":
            seen_new += 1
            body.append(line)
        else:
            break
        index += 1
        if index < len(lines) and lines[index].startswith("\\"):
            if tag in {" ", ""}:
                old_no_newline = new_no_newline = True
            elif tag == "-":
                old_no_newline = True
            else:
                new_no_newline = True
            index += 1
    if (seen_old, seen_new) != (old_count, new_count):
        raise PatchError("A hunk does not match its line counts. Regenerate the patch.")
    hunk = Hunk(
        old_start, old_count, new_start, new_count, tuple(body), old_no_newline, new_no_newline
    )
    return hunk, index


def _file_header(lines: list[str], index: int) -> tuple[str | None, str | None]:
    """Old and new path from the ``---``/``+++`` pair starting at ``index``."""
    if index + 1 >= len(lines) or not lines[index + 1].startswith("+++ "):
        raise PatchError("A '---' header is not followed by a '+++' header.")
    old_path = _clean_path(lines[index][4:], "a/")
    new_path = _clean_path(lines[index + 1][4:], "b/")
    if old_path is None and new_path is None:
        raise PatchError("A file patch must name a file.")
    if old_path is not None and new_path is not None and old_path != new_path:
        raise PatchError("Renaming files is not supported. Delete and create instead.")
    return old_path, new_path


def parse_patch(text: str) -> tuple[FilePatch, ...]:
    """Parse a unified diff into file patches (see module docstring for the rules)."""
    if len(text.encode("utf-8")) > MAX_PATCH_BYTES:
        raise PatchError("The patch is larger than 256 KiB. Split it into smaller patches.")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    lines = [line.removesuffix("\r") for line in lines]
    patches: list[FilePatch] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.startswith(_REJECTED_GIT_HEADERS) and not line.startswith(_IGNORED_GIT_HEADERS):
            raise PatchError("Only text changes are supported: no binary, mode or rename changes.")
        if not line.startswith("--- "):
            index += 1
            continue
        old_path, new_path = _file_header(lines, index)
        index += 2
        hunks: list[Hunk] = []
        while index < len(lines) and (match := _HUNK_HEADER.match(lines[index])):
            if len(hunks) >= MAX_HUNKS_PER_FILE:
                raise PatchError("Too many hunks for one file.")
            hunk, index = _parse_hunk(lines, index + 1, match)
            hunks.append(hunk)
        if not hunks:
            raise PatchError("A file patch has no hunks.")
        patches.append(FilePatch(old_path, new_path, tuple(hunks)))
        if len(patches) > MAX_FILES_PER_PATCH:
            raise PatchError(f"A patch may change at most {MAX_FILES_PER_PATCH} files.")
    if not patches:
        raise PatchError("The text is not a unified diff (no '---'/'+++' file headers).")
    paths = [p.path for p in patches]
    if len(paths) != len(set(paths)):
        raise PatchError("A file appears more than once in the patch.")
    return tuple(patches)


def _split_lines(text: str) -> tuple[list[str], str, bool]:
    """Lines without endings, the dominant line ending, and the final-newline flag."""
    newline = "\r\n" if "\r\n" in text else "\n"
    if text == "":
        return [], newline, True
    ends_with_newline = text.endswith(("\n", "\r\n"))
    body = text[: -len(newline)] if text.endswith(newline) else text
    return body.split(newline), newline, ends_with_newline


def _find(lines: list[str], old: list[str], expected: int, floor: int) -> int:
    """Start index of ``old`` in ``lines`` at or after ``floor``, nearest to ``expected``."""
    limit = len(lines) - len(old)
    candidates = sorted(range(floor, limit + 1), key=lambda i: (abs(i - expected), i))
    for start in candidates:
        if lines[start : start + len(old)] == old:
            return start
    raise PatchError(
        "The patch does not apply: the file has changed. Read the file again and regenerate "
        "the patch."
    )


def _apply_file(original: str | None, patch: FilePatch) -> str | None:
    lines, newline, final_newline = _split_lines(original or "")
    if original is None and patch.old_path is not None:
        raise PatchError(f"The file '{patch.path}' does not exist in the draft.")
    if original is not None and patch.old_path is None:
        raise PatchError(f"The file '{patch.path}' already exists; patch it instead.")
    floor = 0
    for hunk in patch.hunks:
        old = [line[1:] for line in hunk.lines if line[:1] in {" ", "-"}]
        new = [line[1:] for line in hunk.lines if line[:1] in {" ", "+"}]
        expected = max(0, hunk.old_start - 1) if hunk.old_count else hunk.old_start
        start = _find(lines, old, expected, floor) if old else min(expected, len(lines))
        if start < floor:
            raise PatchError("Hunks overlap or are out of order. Regenerate the patch.")
        lines[start : start + len(old)] = new
        floor = start + len(new)
        if hunk.old_no_newline or hunk.new_no_newline:
            final_newline = not hunk.new_no_newline
    if patch.new_path is None:
        if lines:
            raise PatchError(f"Deleting '{patch.path}' requires removing all of its lines.")
        return None
    text = newline.join(lines)
    if lines and final_newline:
        text += newline
    return text


def apply_patch(
    files: Mapping[str, bytes], patch_text: str, limits: SizeLimits | None = None
) -> PatchResult:
    """Apply ``patch_text`` to ``files``; raises :class:`PatchError` on any problem."""
    limits = limits or SizeLimits()
    result = dict(files)
    written: list[str] = []
    deleted: list[str] = []
    for file_patch in parse_patch(patch_text):
        path = file_patch.path
        raw = result.get(path)
        try:
            original = raw.decode("utf-8") if raw is not None else None
        except UnicodeDecodeError as exc:
            raise PatchError(f"The file '{path}' is not text and cannot be patched.") from exc
        updated = _apply_file(original, file_patch)
        if updated is None:
            del result[path]
            deleted.append(path)
            continue
        data = updated.encode("utf-8")
        if len(data) > limits.max_file_bytes:
            raise PatchError(f"The file '{path}' would exceed the size limit.")
        result[path] = data
        written.append(path)
    if len(result) > limits.max_files:
        raise PatchError("The app would have too many files.")
    if sum(len(v) for v in result.values()) > limits.max_total_bytes:
        raise PatchError("The app would exceed the bundle size limit.")
    return PatchResult(result, tuple(written), tuple(deleted))
