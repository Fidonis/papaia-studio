# SPDX-License-Identifier: MIT
# Copyright Fidonis GmbH and contributors
"""Publish a signed app catalog (ADR-0119).

A catalog directory holds ``index.json`` and ``bundles/<file>.zip``. The
steps of a release::

    # once: a key pair; the private key never goes into a repository
    python templates/scripts/app_catalog_publish.py keygen --private-key ~/keys/catalog.pem

    # per release: hashes and sizes into the index, raise the serial, sign
    python templates/scripts/app_catalog_publish.py index  ./catalog --bump-serial
    python templates/scripts/app_catalog_publish.py sign ./catalog --private-key ~/keys/catalog.pem
    python templates/scripts/app_catalog_publish.py verify ./catalog --public-key <base64>

    # for installations without a route to the catalog's address
    python templates/scripts/app_catalog_publish.py pack   ./catalog --out acme-apps.zip

Then upload ``index.json``, ``index.json.sig`` and ``bundles/`` unchanged to
the https address the customers configure. Run it with
``uv run --package papaia-studio-core python templates/scripts/app_catalog_publish.py``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from papaia_studio_core.app_catalog import CatalogError, CatalogLimits, parse_index
from papaia_studio_core.app_catalog.signing import (
    INDEX_FILENAME,
    SIGNATURE_FILENAME,
    PublisherKey,
    bundles_of,
    generate_key_pair,
    key_id_of,
    load_signed,
    pack_catalog_file,
    public_key_of,
    sign_index,
)


def _bundles(directory: Path) -> dict[str, bytes]:
    folder = directory / "bundles"
    if not folder.is_dir():
        return {}
    return {f"bundles/{p.name}": p.read_bytes() for p in sorted(folder.glob("*.zip"))}


def keygen(args: argparse.Namespace) -> int:
    """Write a new private key (mode 0600) and print the public key and its id."""
    target = Path(args.private_key).expanduser()
    if target.exists() and not args.force:
        print(f"{target} exists; pass --force to replace it", file=sys.stderr)
        return 1
    pem, public = generate_key_pair()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(pem)
    print(f"private key: {target} (keep it secret, never commit it)")
    print(f"public key:  {public}")
    print(f"key id:      {key_id_of(public)}")
    return 0


def index(args: argparse.Namespace) -> int:
    """Write the SHA-256 and size of every bundle into the index; optionally raise the serial."""
    directory = Path(args.directory)
    path = directory / INDEX_FILENAME
    doc: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    bundles = _bundles(directory)
    for app in doc.get("apps", []):
        data = bundles.get(str(app.get("bundle")))
        if data is None:
            print(f"missing bundle {app.get('bundle')} of {app.get('id')}", file=sys.stderr)
            return 1
        app["sha256"] = hashlib.sha256(data).hexdigest()
        app["size"] = len(data)
    if args.bump_serial:
        doc["serial"] = int(doc.get("serial", 0)) + 1
    text = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
    try:
        parse_index(text.encode("utf-8"))
    except CatalogError as exc:
        print(f"the index is not valid: {exc}", file=sys.stderr)
        return 1
    path.write_text(text, encoding="utf-8")
    print(f"{path}: {len(doc.get('apps', []))} apps, serial {doc.get('serial', 0)}")
    return 0


def sign(args: argparse.Namespace) -> int:
    """Write ``index.json.sig`` next to the index."""
    directory = Path(args.directory)
    pem = Path(args.private_key).expanduser().read_bytes()
    data = (directory / INDEX_FILENAME).read_bytes()
    try:
        parse_index(data)
    except CatalogError as exc:
        print(f"the index is not valid: {exc}", file=sys.stderr)
        return 1
    (directory / SIGNATURE_FILENAME).write_bytes(sign_index(data, pem))
    print(f"signed with key {key_id_of(public_key_of(pem))}")
    return 0


def verify(args: argparse.Namespace) -> int:
    """Check signature and bundles exactly as an installation does."""
    directory = Path(args.directory)
    keys = [PublisherKey(public_key=k) for k in args.public_key]
    signature_path = directory / SIGNATURE_FILENAME
    try:
        catalog, verified = load_signed(
            (directory / INDEX_FILENAME).read_bytes(),
            signature_path.read_bytes() if signature_path.is_file() else None,
            keys,
            publisher="",
            now=datetime.now(UTC),
        )
        bundles_of(catalog, _bundles(directory), CatalogLimits())
    except CatalogError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    print(
        f"ok: {catalog.id} serial {catalog.serial}, {len(catalog.apps)} apps, key {verified.key_id}"
    )
    return 0


def pack(args: argparse.Namespace) -> int:
    """Pack index, signature and the named bundles into one catalog file."""
    directory = Path(args.directory)
    data = (directory / INDEX_FILENAME).read_bytes()
    signature_path = directory / SIGNATURE_FILENAME
    if not signature_path.is_file():
        print("sign the catalog first", file=sys.stderr)
        return 1
    try:
        catalog = parse_index(data)
        bundles = _bundles(directory)
        bundles_of(catalog, bundles)
    except CatalogError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    named = {e.bundle: bundles[e.bundle] for e in catalog.apps}
    out = Path(args.out)
    out.write_bytes(pack_catalog_file(data, signature_path.read_bytes(), named))
    print(f"{out}: {len(named)} bundles")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Command line entry point."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("keygen", help="create a key pair")
    p.add_argument("--private-key", required=True)
    p.add_argument("--force", action="store_true")
    p.set_defaults(run=keygen)
    p = commands.add_parser("index", help="write hashes and sizes of the bundles")
    p.add_argument("directory")
    p.add_argument("--bump-serial", action="store_true")
    p.set_defaults(run=index)
    p = commands.add_parser("sign", help="sign index.json")
    p.add_argument("directory")
    p.add_argument("--private-key", required=True)
    p.set_defaults(run=sign)
    p = commands.add_parser("verify", help="verify like an installation")
    p.add_argument("directory")
    p.add_argument("--public-key", action="append", required=True)
    p.set_defaults(run=verify)
    p = commands.add_parser("pack", help="pack a catalog file for offline import")
    p.add_argument("directory")
    p.add_argument("--out", required=True)
    p.set_defaults(run=pack)
    args = parser.parse_args(argv)
    result: int = args.run(args)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
