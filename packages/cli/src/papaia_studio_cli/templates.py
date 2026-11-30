"""Starter templates (spec section 11): discovery, loading and personalisation.

Templates are plain app directories (``templates/<name>/papaia-studio.yaml`` plus
code and synthetic fixtures). They are looked up, in this order, in

1. the directory named by ``PAPAIA_STUDIO_TEMPLATES_DIR``;
2. the copy packaged into the wheel (``papaia_studio_cli/_templates``);
3. the ``templates/`` directory of a source checkout of the repository.

Loading goes through :meth:`papaia_studio_core.checks.Bundle.from_directory`, the
same loader the server uses: symlinks are refused and size limits apply, so a
template can never smuggle files from outside its directory into an app.
The CLI (``papaia-studio init``) and the builder MCP server (``list_templates``,
``create_draft``) share this module.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from papaia_studio_core.checks import Bundle
from papaia_studio_core.manifest import (
    MANIFEST_FILENAME,
    SLUG_PATTERN,
    ManifestError,
    load_manifest,
)

__all__ = [
    "Template",
    "TemplateError",
    "find_templates_dir",
    "list_templates",
    "load_template",
    "personalize_manifest",
]

_TEMPLATE_NAME: Final = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_SLUG: Final = re.compile(SLUG_PATTERN)
_PACKAGED_DIR: Final = "_templates"


class TemplateError(ValueError):
    """A template is missing, invalid or cannot be applied."""


@dataclass(frozen=True, slots=True)
class Template:
    """A starter template and the description from its manifest."""

    name: str
    description: str
    path: Path


def _repo_templates() -> Path | None:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "templates"
        if (parent / "pyproject.toml").is_file() and candidate.is_dir():
            return candidate
    return None


def find_templates_dir() -> Path | None:
    """The first existing template directory in lookup order."""
    explicit = os.environ.get("PAPAIA_STUDIO_TEMPLATES_DIR")
    if explicit:
        path = Path(explicit)
        return path if path.is_dir() else None
    packaged = Path(__file__).resolve().parent / _PACKAGED_DIR
    if packaged.is_dir():
        return packaged
    return _repo_templates()


def _describe(path: Path) -> str | None:
    manifest_path = path / MANIFEST_FILENAME
    if path.is_symlink() or not manifest_path.is_file() or manifest_path.is_symlink():
        return None
    try:
        manifest = load_manifest(manifest_path.read_text(encoding="utf-8"))
    except (ManifestError, OSError, UnicodeDecodeError):
        return None
    return manifest.metadata.description or manifest.metadata.name


def list_templates(directory: Path | None = None) -> list[Template]:
    """Valid templates, sorted by name. Invalid directories are skipped."""
    root = directory or find_templates_dir()
    if root is None:
        return []
    result: list[Template] = []
    for child in sorted(root.iterdir()):
        if not child.is_dir() or not _TEMPLATE_NAME.match(child.name):
            continue
        description = _describe(child)
        if description is not None:
            result.append(Template(child.name, description, child))
    return result


def load_template(name: str, directory: Path | None = None) -> dict[str, bytes]:
    """Files of template ``name`` as ``{relative path: content}``.

    Raises :class:`TemplateError` for unknown names or templates the bundle
    loader rejects (symlinks, invalid paths, size limits).
    """
    if not _TEMPLATE_NAME.match(name):
        raise TemplateError("Template names consist of lowercase letters, digits and dashes.")
    available = {t.name: t for t in list_templates(directory)}
    template = available.get(name)
    if template is None:
        known = ", ".join(sorted(available)) or "none installed"
        raise TemplateError(f"Unknown template. Available templates: {known}.")
    bundle = Bundle.from_directory(template.path)
    if bundle.load_findings:
        raise TemplateError("The template contains files that are not allowed in an app.")
    return {
        path: content
        for path, content in bundle.files.items()
        if "__pycache__" not in path.split("/") and not path.split("/")[-1].startswith(".DS_")
    }


def _replace_field(text: str, field: str, value: str) -> tuple[str, bool]:
    """Replace the first ``metadata.<field>:`` value; keeps comments and layout."""
    in_metadata = False
    lines = text.splitlines(keepends=True)
    for index, line in enumerate(lines):
        stripped = line.rstrip("\r\n")
        if re.match(r"^metadata:\s*(#.*)?$", stripped):
            in_metadata = True
            continue
        if in_metadata and stripped and not stripped[0].isspace() and not stripped.startswith("#"):
            break
        match = re.match(rf"^(\s+{field}:\s*)([^#\n]*?)(\s*#.*)?$", stripped)
        if in_metadata and match:
            ending = line[len(stripped) :]
            lines[index] = f"{match.group(1)}{value}{match.group(3) or ''}{ending}"
            return "".join(lines), True
    return text, False


def _yaml_scalar(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def personalize_manifest(
    files: Mapping[str, bytes], slug: str, name: str | None
) -> dict[str, bytes]:
    """Set ``metadata.slug`` (and ``metadata.name``) in the template manifest.

    The manifest is edited textually so that the template's explanatory
    comments survive, then validated; a template whose manifest cannot be
    personalised is rejected instead of producing a broken app.
    """
    if not _SLUG.match(slug):
        raise TemplateError(
            "The app address (slug) must be 3 to 40 characters: lowercase letters, digits "
            "and dashes."
        )
    result = dict(files)
    raw = result.get(MANIFEST_FILENAME)
    if raw is None:
        raise TemplateError("The template has no manifest.")
    text = raw.decode("utf-8")
    text, slug_done = _replace_field(text, "slug", slug)
    if name is not None:
        if not name.strip() or any(ch in name for ch in "\r\n"):
            raise TemplateError("The app name must be a single, non-empty line.")
        text, _ = _replace_field(text, "name", _yaml_scalar(name.strip()))
    if not slug_done:
        raise TemplateError("The template manifest has no metadata.slug to set.")
    try:
        manifest = load_manifest(text)
    except ManifestError as exc:
        raise TemplateError("The template manifest is not valid after personalisation.") from exc
    if manifest.metadata.slug != slug:
        raise TemplateError("The template manifest could not be personalised.")
    result[MANIFEST_FILENAME] = text.encode("utf-8")
    return result
