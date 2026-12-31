"""Signed app catalogs: Ed25519 signatures over the index, catalog files (ADR-0119).

A catalog a vendor publishes is the ``index.json`` of ADR-0116, a detached
signature ``index.json.sig`` and the bundles the index pins by SHA-256. The
signature covers the exact bytes of the index, so nothing has to be put into
a canonical form, and every bundle is covered through its hash in the index.

Verification order matters: the signature is checked over the raw bytes
*before* the index is parsed, and every bundle is checked against its hash
before anything of the catalog is shown or taken over.

Trust is configured per catalog source: the administrators name the
publisher and its public keys (``PublisherKey``), each with an optional last
day of validity. A key is identified by the first 16 hex digits of the
SHA-256 of its raw public key, so a source document only lists public keys
and the signature names the key it was made with.

The signed message is ``SIGNATURE_FORMAT + "\\n" + index bytes``: the prefix
keeps a signature of a catalog from ever being valid for anything else made
with the same key.

A *catalog file* (offline import) is a ZIP with exactly ``index.json``,
``index.json.sig`` and ``bundles/<file>.zip``; :func:`read_catalog_file` reads
it under fixed limits (members, sizes, no links, no paths outside).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import re
import zipfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from importlib import resources
from typing import Annotated, Final

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from papaia_studio_core.app_catalog import (
    CatalogError,
    CatalogIndex,
    CatalogLimits,
    parse_index,
    verify_bundle,
)

__all__ = [
    "INDEX_FILENAME",
    "MAX_CATALOG_FILE_BYTES",
    "MAX_SIGNATURE_BYTES",
    "SIGNATURE_FILENAME",
    "SIGNATURE_FORMAT",
    "CatalogFile",
    "PublisherKey",
    "Verified",
    "builtin_trust",
    "bundles_of",
    "check_builtin",
    "generate_key_pair",
    "key_id_of",
    "load_signed",
    "pack_catalog_file",
    "parse_keys",
    "public_key_of",
    "read_catalog_file",
    "sign_index",
    "verify_index",
]

INDEX_FILENAME: Final = "index.json"
SIGNATURE_FILENAME: Final = "index.json.sig"
#: Format of the detached signature and the prefix of the signed message.
SIGNATURE_FORMAT: Final = "papaia-studio/app-catalog-signature/v1"
#: A signature file is a few hundred bytes; anything larger is refused unread.
MAX_SIGNATURE_BYTES: Final = 4096
#: Largest catalog file (offline import); the gateway's body limit usually caps it lower.
MAX_CATALOG_FILE_BYTES: Final = 64 * 1024 * 1024

_PUBLIC_KEY: Final = r"^[A-Za-z0-9+/]{43}=$"
_KEY_ID: Final = re.compile(r"^[0-9a-f]{16}$")
_BUNDLE_MEMBER: Final = re.compile(r"^bundles/[a-z0-9][a-z0-9._-]{0,120}\.zip$")
_SYMLINK: Final = 0o120000
_FILE_TYPE: Final = 0o170000


class PublisherKey(BaseModel):
    """A public key the administrators trust for one catalog source."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    #: Raw 32-byte Ed25519 public key, base64 (as ``keygen`` prints it).
    public_key: Annotated[str, Field(pattern=_PUBLIC_KEY)]
    #: Last day (UTC) on which signatures of this key are accepted; none: no end.
    not_after: date | None = None

    @property
    def key_id(self) -> str:
        """First 16 hex digits of the SHA-256 of the raw public key."""
        return key_id_of(self.public_key)

    def expired(self, now: datetime) -> bool:
        """Whether ``now`` is after the key's last valid day."""
        if self.not_after is None:
            return False
        end = datetime.combine(self.not_after, time.min, tzinfo=UTC) + timedelta(days=1)
        return now >= end


@dataclass(frozen=True, slots=True)
class Verified:
    """Who signed an index: the key and the publisher the source names for it."""

    key_id: str
    publisher: str


def _raw_public(public_key: str) -> bytes:
    try:
        raw = base64.b64decode(public_key, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("not a base64 public key") from exc
    if len(raw) != 32:  # noqa: PLR2004 - Ed25519 public keys have 32 bytes
        raise ValueError("an Ed25519 public key has 32 bytes")
    return raw


def key_id_of(public_key: str) -> str:
    """The id of a base64 public key (16 hex digits)."""
    return hashlib.sha256(_raw_public(public_key)).hexdigest()[:16]


def generate_key_pair() -> tuple[bytes, str]:
    """A new key pair: the private key as unencrypted PKCS#8 PEM, the public key as base64."""
    private = Ed25519PrivateKey.generate()
    pem = private.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return pem, _public_b64(private.public_key())


def _public_b64(key: Ed25519PublicKey) -> str:
    raw = key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode("ascii")


def _private(private_pem: bytes) -> Ed25519PrivateKey:
    key = serialization.load_pem_private_key(private_pem, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("the private key is not an Ed25519 key")
    return key


def public_key_of(private_pem: bytes) -> str:
    """The base64 public key of a PEM private key."""
    return _public_b64(_private(private_pem).public_key())


def _message(index: bytes) -> bytes:
    return SIGNATURE_FORMAT.encode("ascii") + b"\n" + index


def sign_index(index: bytes, private_pem: bytes) -> bytes:
    """The detached signature file of ``index`` (JSON, one line and a newline)."""
    key = _private(private_pem)
    signature = key.sign(_message(index))
    doc = {
        "format": SIGNATURE_FORMAT,
        "key_id": key_id_of(_public_b64(key.public_key())),
        "signature": base64.b64encode(signature).decode("ascii"),
    }
    return (json.dumps(doc) + "\n").encode("ascii")


def _signature_doc(signature: bytes) -> tuple[str, bytes]:
    if len(signature) > MAX_SIGNATURE_BYTES:
        raise CatalogError("catalog_signature_invalid", "The signature file is too large.")
    try:
        doc = json.loads(signature.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise CatalogError("catalog_signature_invalid", "The signature is not valid JSON.") from exc
    if not isinstance(doc, dict) or doc.get("format") != SIGNATURE_FORMAT:
        raise CatalogError("catalog_signature_invalid", "The signature has an unknown format.")
    key_id = doc.get("key_id")
    value = doc.get("signature")
    if not isinstance(key_id, str) or not _KEY_ID.fullmatch(key_id) or not isinstance(value, str):
        raise CatalogError("catalog_signature_invalid", "The signature names no valid key.")
    try:
        raw = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise CatalogError("catalog_signature_invalid", "The signature is not base64.") from exc
    if len(raw) != 64:  # noqa: PLR2004 - Ed25519 signatures have 64 bytes
        raise CatalogError("catalog_signature_invalid", "The signature has the wrong length.")
    return key_id, raw


def verify_index(
    index: bytes,
    signature: bytes | None,
    keys: Sequence[PublisherKey],
    *,
    publisher: str,
    now: datetime,
) -> Verified:
    """Check the detached signature of ``index`` against the trusted keys.

    Problem codes: ``catalog_no_publisher_key`` (the source trusts no key),
    ``catalog_signature_missing``, ``catalog_signature_invalid`` (malformed or
    not made over these bytes), ``catalog_signature_unknown_key`` (made with a
    key the source does not trust) and ``catalog_signature_key_expired``.
    """
    if not keys:
        raise CatalogError("catalog_no_publisher_key", "The catalog source trusts no key.")
    if signature is None:
        raise CatalogError("catalog_signature_missing", "The catalog is not signed.")
    key_id, raw = _signature_doc(signature)
    key = next((k for k in keys if k.key_id == key_id), None)
    if key is None:
        raise CatalogError(
            "catalog_signature_unknown_key", "The catalog is signed with a key that is not trusted."
        )
    if key.expired(now):
        raise CatalogError(
            "catalog_signature_key_expired", "The key the catalog is signed with has expired."
        )
    try:
        Ed25519PublicKey.from_public_bytes(_raw_public(key.public_key)).verify(raw, _message(index))
    except (InvalidSignature, ValueError) as exc:
        raise CatalogError(
            "catalog_signature_invalid", "The signature does not match the catalog."
        ) from exc
    return Verified(key_id=key_id, publisher=publisher)


def load_signed(  # noqa: PLR0913 - the bytes, the trust and the clock
    index: bytes,
    signature: bytes | None,
    keys: Sequence[PublisherKey],
    *,
    publisher: str,
    now: datetime,
    limits: CatalogLimits | None = None,
) -> tuple[CatalogIndex, Verified]:
    """Verify, then parse: nothing of an index is read before its signature holds."""
    limits = limits or CatalogLimits()
    if len(index) > limits.max_index_bytes:
        raise CatalogError("catalog_too_large", "The catalog index is larger than 1 MiB.")
    verified = verify_index(index, signature, keys, publisher=publisher, now=now)
    return parse_index(index, limits), verified


def parse_keys(raw: Iterable[object]) -> tuple[PublisherKey, ...]:
    """Keys of a stored source document; entries that do not validate are dropped."""
    keys: list[PublisherKey] = []
    for item in raw:
        try:
            keys.append(PublisherKey.model_validate(item))
        except ValidationError:
            continue
    return tuple(keys)


# -- the built-in catalog ------------------------------------------------------

#: Public keys for a signature of the built-in catalog: ``{"publisher", "keys"}``.
BUILTIN_KEYS_FILENAME: Final = "publisher-keys.json"


def check_builtin(
    index: bytes, signature: bytes | None, keys_doc: bytes | None, *, now: datetime
) -> Verified | None:
    """Trust of the built-in catalog (ADR-0119).

    It is trusted because it is part of the image: its bytes are pinned by the
    image digest and its bundles by the hashes in its index. A signature is
    not required; when one ships next to the index it must verify against the
    keys shipped with it, or the built-in catalog is refused like any other.
    """
    if signature is None:
        return None
    if keys_doc is None:
        raise CatalogError("catalog_no_publisher_key", "The built-in catalog ships no keys.")
    try:
        doc = json.loads(keys_doc.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise CatalogError("catalog_no_publisher_key", "The built-in keys cannot be read.") from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("keys"), list):
        raise CatalogError("catalog_no_publisher_key", "The built-in keys cannot be read.")
    publisher = str(doc.get("publisher") or "")[:120]
    return verify_index(index, signature, parse_keys(doc["keys"]), publisher=publisher, now=now)


def builtin_trust(now: datetime) -> Verified | None:
    """:func:`check_builtin` for the catalog that ships with Studio."""
    base = resources.files("papaia_studio_core.app_catalog").joinpath("builtin")
    sig = base.joinpath(SIGNATURE_FILENAME)
    if not sig.is_file():
        return None
    keys = base.joinpath(BUILTIN_KEYS_FILENAME)
    return check_builtin(
        base.joinpath(INDEX_FILENAME).read_bytes(),
        sig.read_bytes(),
        keys.read_bytes() if keys.is_file() else None,
        now=now,
    )


# -- catalog files (offline import) ------------------------------------------


@dataclass(frozen=True, slots=True)
class CatalogFile:
    """The members of a catalog file: index, signature and bundles by path."""

    index: bytes
    signature: bytes | None
    bundles: Mapping[str, bytes]


def _read_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo, cap: int) -> bytes:
    if info.file_size > cap:
        raise CatalogError("catalog_too_large", f"{info.filename} is too large.")
    with archive.open(info) as handle:
        # The declared size can lie; read at most one byte beyond the cap.
        data = handle.read(cap + 1)
    if len(data) > cap:
        raise CatalogError("catalog_too_large", f"{info.filename} is too large.")
    return data


def read_catalog_file(data: bytes, limits: CatalogLimits | None = None) -> CatalogFile:  # noqa: PLR0912 - one refusal per rule
    """Read a catalog file under fixed limits; refuse every member that does not belong."""
    limits = limits or CatalogLimits()
    if len(data) > MAX_CATALOG_FILE_BYTES:
        raise CatalogError("catalog_too_large", "The catalog file is larger than 64 MiB.")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError) as exc:
        raise CatalogError("catalog_file_invalid", "The catalog file is not a ZIP file.") from exc
    infos = archive.infolist()
    if len(infos) > limits.max_apps + 4:
        raise CatalogError("catalog_too_large", "The catalog file has too many members.")
    index: bytes | None = None
    signature: bytes | None = None
    bundles: dict[str, bytes] = {}
    total = 0
    with archive:
        for info in infos:
            name = info.filename
            if info.is_dir() and name in {"bundles/"}:
                continue
            if info.flag_bits & 0x1:
                raise CatalogError("catalog_file_invalid", "The catalog file is encrypted.")
            if (info.external_attr >> 16) & _FILE_TYPE == _SYMLINK:
                raise CatalogError("catalog_file_invalid", f"{name} is a link.")
            if name in bundles or (name == INDEX_FILENAME and index is not None):
                raise CatalogError("catalog_file_invalid", f"{name} appears twice.")
            if name == SIGNATURE_FILENAME and signature is not None:
                raise CatalogError("catalog_file_invalid", f"{name} appears twice.")
            if name == INDEX_FILENAME:
                index = _read_member(archive, info, limits.max_index_bytes)
                member = index
            elif name == SIGNATURE_FILENAME:
                signature = _read_member(archive, info, MAX_SIGNATURE_BYTES)
                member = signature
            elif _BUNDLE_MEMBER.fullmatch(name):
                member = _read_member(archive, info, limits.max_bundle_bytes)
                bundles[name] = member
            else:
                raise CatalogError("catalog_file_invalid", f"{name[:120]} does not belong here.")
            total += len(member)
            if total > MAX_CATALOG_FILE_BYTES:
                raise CatalogError("catalog_too_large", "The catalog file unpacks too large.")
    if index is None:
        raise CatalogError("catalog_file_invalid", "The catalog file has no index.json.")
    return CatalogFile(index=index, signature=signature, bundles=bundles)


def bundles_of(
    index: CatalogIndex, bundles: Mapping[str, bytes], limits: CatalogLimits | None = None
) -> dict[str, bytes]:
    """Every bundle the index names, by SHA-256, each checked against its pinned hash.

    A missing bundle is refused (``catalog_bundle_missing``); bundles the index
    does not name are left out.
    """
    found: dict[str, bytes] = {}
    for entry in index.apps:
        data = bundles.get(entry.bundle)
        if data is None:
            raise CatalogError("catalog_bundle_missing", f"The bundle of {entry.id} is missing.")
        verify_bundle(data, entry, limits)
        found[entry.sha256] = data
    return found


_DATE: Final = (1980, 1, 1, 0, 0, 0)


def pack_catalog_file(index: bytes, signature: bytes, bundles: Mapping[str, bytes]) -> bytes:
    """A catalog file with fixed member dates, so the same input packs the same bytes."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        members = [(INDEX_FILENAME, index), (SIGNATURE_FILENAME, signature)]
        members += sorted(bundles.items())
        for name, data in members:
            info = zipfile.ZipInfo(name, date_time=_DATE)
            # Bundles are ZIP files already; storing them keeps the file reproducible.
            info.compress_type = zipfile.ZIP_DEFLATED if name == INDEX_FILENAME else 0
            info.external_attr = 0o644 << 16
            archive.writestr(info, data)
    return buffer.getvalue()
