# SPDX-License-Identifier: MIT
# Copyright Fidonis GmbH and contributors
"""Build the app catalog that ships with Studio (ADR-0116).

Every app of ``templates/app-catalog/<id>/`` is a block app: its screens
(``app.screens.json``) and a short description (``catalog.yaml``). This script
puts each one together with the files of ``templates/block-app`` and the
vendored block runtime, derives the manifest from the screens, packs a
ZIP and writes ``index.json`` with the hash of every bundle into
``papaia_studio_core/app_catalog/builtin/``. Deflate output can differ between
zlib builds, so freshness is judged by content: ``check_templates.py`` fails
when a committed bundle holds other files than a fresh build, when the index
says anything else than a fresh build would, or when a pinned hash does not
match its committed bundle. A bundle whose content did not change is never
written again, so its hash stays. After a change of
an app, of ``packages/blocks`` or of ``packages/sdk``, write it again::

    npm run vendor -w @papaia-studio/templates
    uv run --package papaia-studio-core python templates/scripts/app_catalog.py
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import sys
import zipfile
from pathlib import Path
from typing import Any, Final

import yaml

from papaia_studio_core.app_catalog import (
    BUILTIN_CATALOG_ID,
    CATALOG_FORMAT,
    requirements_of,
)
from papaia_studio_core.screens import derive_manifest_spec

ROOT: Final = Path(__file__).resolve().parents[2]
SOURCES: Final = ROOT / "templates" / "app-catalog"
TEMPLATE: Final = ROOT / "templates" / "block-app"
OUTPUT: Final = ROOT / "packages/core/src/papaia_studio_core/app_catalog/builtin"

CATALOG_NAME: Final = "Fidonis Mikro-Apps"
PUBLISHER: Final = "Fidonis"
TEAM: Final = "example-team"
_EXAMPLE_ONLY: Final = frozenset({"README.md", "app.screens.json", "app.screens.js"})
_DATE: Final = (1980, 1, 1, 0, 0, 0)
_SLUG_MAX: Final = 40
_HEADER: Final = (
    "# Block app of the app catalog {catalog} (ADR-0116). The screens are in\n"
    "# app.screens.json; spec.permissions and spec.store are derived from them.\n"
)


def screens_module(screens: Any) -> str:
    """``app.screens.js`` exactly as ``screensModule`` of ``@papaia-studio/blocks`` writes it."""
    body = json.dumps(screens, indent=2, ensure_ascii=False)
    return (
        "// Generated from app.screens.json. Do not edit; change app.screens.json instead.\n"
        f"export default {body};\n"
    )


def _template_files() -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for path in sorted(TEMPLATE.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(TEMPLATE).as_posix()
        if rel in _EXAMPLE_ONLY or rel.startswith("fixtures/") or rel == "papaia-studio.yaml":
            continue
        files[rel] = path.read_bytes()
    if not any(name.startswith("vendor/papaia-studio-blocks/") for name in files):
        raise SystemExit("templates/block-app/vendor is missing: npm run vendor first")
    return files


def _sdk_range() -> str:
    manifest = yaml.safe_load((TEMPLATE / "papaia-studio.yaml").read_text(encoding="utf-8"))
    return str(manifest["spec"]["sdk"])


def _index_html(html: str, name: str) -> str:
    escaped = re.sub(r"[&<>\"']", lambda m: f"&#{ord(m.group(0))};", name)
    html = re.sub(r'<html lang="[^"]*">', '<html lang="de">', html, count=1)
    return re.sub(r"<title>[^<]*</title>", f"<title>{escaped}</title>", html, count=1)


def manifest_text(app_id: str, meta: dict[str, Any], screens: Any) -> str:
    """The manifest of one catalog app: its metadata and the spec derived from its screens."""
    extra = dict(meta.get("metadata") or {})
    metadata: dict[str, Any] = {
        "slug": app_id[:_SLUG_MAX].strip("-"),
        "name": meta["name"],
        "description": meta["summary"],
        "team": TEAM,
        "purpose": extra.pop("purpose"),
        "criticality": extra.pop("criticality", "low"),
        "report_relevant": False,
    }
    if "retention_days" in extra:
        metadata["retention_days"] = extra.pop("retention_days")
    metadata["labels"] = extra.pop("labels", ["catalog", "blocks"])
    if extra:
        raise SystemExit(f"{app_id}: unknown metadata keys {sorted(extra)}")
    document = {
        "apiVersion": "papaia-studio/v1",
        "kind": "App",
        "metadata": metadata,
        "spec": {
            "runtime": "static",
            "entry": "index.html",
            "sdk": _sdk_range(),
            "visibility": {"reach": "private"},
            **derive_manifest_spec(screens),
        },
    }
    return _HEADER.format(catalog=CATALOG_NAME) + yaml.safe_dump(
        document, sort_keys=False, allow_unicode=True
    )


def pack(files: dict[str, bytes]) -> bytes:
    """A ZIP archive of the files: sorted, fixed dates and modes, deflated."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            info.create_system = 3
            archive.writestr(info, files[name])
    return buffer.getvalue()


def app_ids() -> list[str]:
    """The apps of the catalog, by id."""
    return sorted(p.name for p in SOURCES.iterdir() if (p / "catalog.yaml").is_file())


def bundle_files(app_id: str, template: dict[str, bytes] | None = None) -> dict[str, bytes]:
    """The files of one catalog app's bundle."""
    source = SOURCES / app_id
    meta = yaml.safe_load((source / "catalog.yaml").read_text(encoding="utf-8"))
    screens = json.loads((source / "app.screens.json").read_text(encoding="utf-8"))
    files = dict(template if template is not None else _template_files())
    files["index.html"] = _index_html(files["index.html"].decode("utf-8"), meta["name"]).encode(
        "utf-8"
    )
    files["app.screens.json"] = (source / "app.screens.json").read_bytes()
    files["app.screens.js"] = screens_module(screens).encode("utf-8")
    files["papaia-studio.yaml"] = manifest_text(app_id, meta, screens).encode("utf-8")
    return files


def unpack(data: bytes) -> dict[str, bytes]:
    """The files of a bundle."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}


def build(committed: dict[str, bytes] | None = None) -> dict[str, bytes]:
    """Every file of the built-in catalog, keyed by its path below ``builtin/``.

    A committed bundle with the same files is kept byte for byte (see the module
    documentation), so its pinned hash does not change with the zlib build.
    """
    committed = written() if committed is None else committed
    template = _template_files()
    out: dict[str, bytes] = {}
    entries: list[dict[str, Any]] = []
    for app_id in app_ids():
        meta = yaml.safe_load((SOURCES / app_id / "catalog.yaml").read_text(encoding="utf-8"))
        files = bundle_files(app_id, template)
        path = f"bundles/{app_id}-{meta['version']}.zip"
        previous = committed.get(path)
        data = previous if previous is not None and unpack(previous) == files else pack(files)
        out[path] = data
        manifest = yaml.safe_load(files["papaia-studio.yaml"].decode("utf-8"))
        entry: dict[str, Any] = {
            "id": app_id,
            "name": meta["name"],
            "summary": meta["summary"],
            "description": meta.get("description", ""),
            "vendor": PUBLISHER,
            "version": str(meta["version"]),
            "categories": list(meta.get("categories") or []),
        }
        if meta.get("icon"):
            entry["icon"] = meta["icon"]
        entry |= {
            "bundle": path,
            "sha256": hashlib.sha256(data).hexdigest(),
            "size": len(data),
            "requires": requirements_of(manifest).model_dump(mode="json"),
        }
        entries.append(entry)
    index = {
        "format": CATALOG_FORMAT,
        "id": BUILTIN_CATALOG_ID,
        "name": CATALOG_NAME,
        "publisher": PUBLISHER,
        "apps": entries,
    }
    out["index.json"] = (json.dumps(index, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    return out


def written() -> dict[str, bytes]:
    """The files of the built-in catalog as they are committed."""
    if not OUTPUT.is_dir():
        return {}
    return {
        p.relative_to(OUTPUT).as_posix(): p.read_bytes()
        for p in sorted(OUTPUT.rglob("*"))
        if p.is_file() and (p.name == "index.json" or p.suffix == ".zip")
    }


def is_current() -> bool:
    """Whether the committed catalog is what a build writes now (judged by content)."""
    committed = written()
    return bool(committed) and committed == build(committed)


def main() -> int:
    """Write the catalog and remove bundles no app refers to any more."""
    files = build()
    for stale in set(written()) - set(files):
        (OUTPUT / stale).unlink()
    for path, data in files.items():
        target = OUTPUT / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    total = sum(len(d) for p, d in files.items() if p.endswith(".zip"))
    print(f"{OUTPUT.relative_to(ROOT)}: {len(files) - 1} bundles, {total} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
