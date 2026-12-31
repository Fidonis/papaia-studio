"""Signed app catalogs: signature, keys, catalog files (ADR-0119). Keys are made per test."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import warnings
import zipfile
from datetime import UTC, date, datetime
from typing import Any

import pytest

from papaia_studio_core.app_catalog import CATALOG_FORMAT, CatalogError, CatalogLimits, parse_index
from papaia_studio_core.app_catalog.signing import (
    MAX_SIGNATURE_BYTES,
    PublisherKey,
    bundles_of,
    check_builtin,
    generate_key_pair,
    key_id_of,
    load_signed,
    pack_catalog_file,
    parse_keys,
    public_key_of,
    read_catalog_file,
    sign_index,
    verify_index,
)

NOW = datetime(2027, 1, 15, 12, 0, tzinfo=UTC)
BUNDLE = b"PK\x03\x04 bundle bytes of the app"


def _index(*, serial: int = 1, bundle: bytes = BUNDLE, **extra: Any) -> bytes:
    doc = {
        "format": CATALOG_FORMAT,
        "id": "acme-apps",
        "name": "Acme Apps",
        "publisher": "Acme GmbH",
        "serial": serial,
        "apps": [
            {
                "id": "defect-report",
                "name": "Defect report",
                "summary": "Report defects.",
                "vendor": "Acme GmbH",
                "version": "1.0.0",
                "bundle": "bundles/defect-report-1.0.0.zip",
                "sha256": hashlib.sha256(bundle).hexdigest(),
                "size": len(bundle),
                "license": "commercial",
                "vendor_contact": "sales@acme.example",
                **extra,
            }
        ],
    }
    return json.dumps(doc).encode()


@pytest.fixture(scope="module")
def pair() -> tuple[bytes, str]:
    return generate_key_pair()


def _key(public: str, **extra: Any) -> PublisherKey:
    return PublisherKey(public_key=public, **extra)


def _code(fn: Any, *args: Any, **kwargs: Any) -> str:
    with pytest.raises(CatalogError) as exc:
        fn(*args, **kwargs)
    return exc.value.code


def test_a_signed_index_verifies_and_parses(pair: tuple[bytes, str]) -> None:
    private, public = pair
    index = _index()
    index_model, verified = load_signed(
        index, sign_index(index, private), [_key(public)], publisher="Acme GmbH", now=NOW
    )
    assert verified.key_id == key_id_of(public) and verified.publisher == "Acme GmbH"
    assert index_model.serial == 1
    entry = index_model.apps[0]
    assert entry.license == "commercial" and entry.vendor_contact == "sales@acme.example"


def test_the_public_key_follows_from_the_private_key(pair: tuple[bytes, str]) -> None:
    private, public = pair
    assert public_key_of(private) == public
    assert len(key_id_of(public)) == 16


def test_a_tampered_index_is_refused(pair: tuple[bytes, str]) -> None:
    private, public = pair
    signature = sign_index(_index(), private)
    tampered = _index().replace(b"Report defects.", b"Report defects!")
    assert (
        _code(verify_index, tampered, signature, [_key(public)], publisher="x", now=NOW)
        == "catalog_signature_invalid"
    )


def test_a_tampered_bundle_is_refused_by_its_pinned_hash(pair: tuple[bytes, str]) -> None:
    private, public = pair
    index = _index()
    model, _ = load_signed(
        index, sign_index(index, private), [_key(public)], publisher="x", now=NOW
    )
    bundles = {"bundles/defect-report-1.0.0.zip": BUNDLE + b"tampered"}
    assert _code(bundles_of, model, bundles) == "catalog_hash_mismatch"
    assert _code(bundles_of, model, {}) == "catalog_bundle_missing"
    assert bundles_of(model, {"bundles/defect-report-1.0.0.zip": BUNDLE}) == {
        hashlib.sha256(BUNDLE).hexdigest(): BUNDLE
    }


def test_a_signature_of_another_key_is_unknown(pair: tuple[bytes, str]) -> None:
    _, public = pair
    other_private, _ = generate_key_pair()
    index = _index()
    signature = sign_index(index, other_private)
    assert (
        _code(verify_index, index, signature, [_key(public)], publisher="x", now=NOW)
        == "catalog_signature_unknown_key"
    )


def test_a_forged_key_id_does_not_help(pair: tuple[bytes, str]) -> None:
    """Signed with a foreign key but naming the trusted key's id: the signature fails."""
    _, public = pair
    other_private, _ = generate_key_pair()
    index = _index()
    doc = json.loads(sign_index(index, other_private))
    doc["key_id"] = key_id_of(public)
    assert (
        _code(verify_index, index, json.dumps(doc).encode(), [_key(public)], publisher="x", now=NOW)
        == "catalog_signature_invalid"
    )


def test_an_expired_key_is_refused_from_the_day_after(pair: tuple[bytes, str]) -> None:
    private, public = pair
    index = _index()
    signature = sign_index(index, private)
    last_day = _key(public, not_after=date(2027, 1, 15))
    assert verify_index(index, signature, [last_day], publisher="x", now=NOW).key_id
    expired = _key(public, not_after=date(2027, 1, 14))
    assert (
        _code(verify_index, index, signature, [expired], publisher="x", now=NOW)
        == "catalog_signature_key_expired"
    )


def test_a_source_without_keys_fails_closed(pair: tuple[bytes, str]) -> None:
    private, _ = pair
    index = _index()
    assert (
        _code(verify_index, index, sign_index(index, private), [], publisher="x", now=NOW)
        == "catalog_no_publisher_key"
    )


def test_an_unsigned_index_is_refused(pair: tuple[bytes, str]) -> None:
    _, public = pair
    assert (
        _code(verify_index, _index(), None, [_key(public)], publisher="x", now=NOW)
        == "catalog_signature_missing"
    )


@pytest.mark.parametrize(
    "signature",
    [
        b"not json",
        b"[]",
        json.dumps({"format": "other", "key_id": "0" * 16, "signature": "AA=="}).encode(),
        json.dumps(
            {"format": "papaia-studio/app-catalog-signature/v1", "key_id": "x", "signature": ""}
        ).encode(),
        json.dumps(
            {
                "format": "papaia-studio/app-catalog-signature/v1",
                "key_id": "0" * 16,
                "signature": base64.b64encode(b"short").decode(),
            }
        ).encode(),
        b"{" * 100_000,
        b" " * (MAX_SIGNATURE_BYTES + 1),
    ],
)
def test_a_malformed_signature_is_refused(pair: tuple[bytes, str], signature: bytes) -> None:
    _, public = pair
    assert (
        _code(verify_index, _index(), signature, [_key(public)], publisher="x", now=NOW)
        == "catalog_signature_invalid"
    )


def test_the_signature_is_checked_before_the_index_is_parsed(pair: tuple[bytes, str]) -> None:
    """A deeply nested document is refused as unsigned, never handed to the JSON parser."""
    _, public = pair
    bomb = b"[" * 200_000
    assert (
        _code(load_signed, bomb, None, [_key(public)], publisher="x", now=NOW)
        == "catalog_signature_missing"
    )


def test_a_deeply_nested_index_is_invalid_not_a_crash() -> None:
    assert _code(parse_index, b"[" * 200_000) == "catalog_invalid"


def test_invalid_keys_in_a_stored_document_are_dropped(pair: tuple[bytes, str]) -> None:
    _, public = pair
    keys = parse_keys([{"public_key": public}, {"public_key": "nope"}, "text"])
    assert [k.public_key for k in keys] == [public]


def _zip(members: list[tuple[str, bytes]], *, symlink: str | None = None) -> bytes:
    buffer = io.BytesIO()
    with warnings.catch_warnings(), zipfile.ZipFile(buffer, "w") as archive:
        warnings.simplefilter("ignore")  # a duplicate member is what one case tests
        for name, data in members:
            info = zipfile.ZipInfo(name)
            if name == symlink:
                info.external_attr = 0o120777 << 16
            archive.writestr(info, data)
    return buffer.getvalue()


def test_a_packed_catalog_file_reads_back(pair: tuple[bytes, str]) -> None:
    private, _ = pair
    index = _index()
    bundles = {"bundles/defect-report-1.0.0.zip": BUNDLE}
    packed = pack_catalog_file(index, sign_index(index, private), bundles)
    assert pack_catalog_file(index, sign_index(index, private), bundles) == packed
    read = read_catalog_file(packed)
    assert read.index == index and read.bundles == bundles and read.signature is not None


@pytest.mark.parametrize(
    ("members", "symlink", "code"),
    [
        ([("index.json", b"{}"), ("../evil.zip", b"x")], None, "catalog_file_invalid"),
        ([("index.json", b"{}"), ("/etc/passwd", b"x")], None, "catalog_file_invalid"),
        ([("index.json", b"{}"), ("bundles/a.zip", b"x")], "bundles/a.zip", "catalog_file_invalid"),
        ([("index.json", b"{}"), ("index.json", b"{}")], None, "catalog_file_invalid"),
        ([("bundles/a.zip", b"x")], None, "catalog_file_invalid"),
        ([("index.json", b"{}"), ("bundles/sub/a.zip", b"x")], None, "catalog_file_invalid"),
    ],
)
def test_a_catalog_file_with_foreign_members_is_refused(
    members: list[tuple[str, bytes]], symlink: str | None, code: str
) -> None:
    assert _code(read_catalog_file, _zip(members, symlink=symlink)) == code


def test_a_catalog_file_that_unpacks_too_large_is_refused() -> None:
    """A compression bomb: a few KiB that inflate beyond the bundle limit."""
    limits = CatalogLimits(max_bundle_bytes=64 * 1024)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("index.json", b"{}")
        archive.writestr("bundles/bomb.zip", b"\0" * (4 * 1024 * 1024))
    assert len(buffer.getvalue()) < 64 * 1024
    assert _code(read_catalog_file, buffer.getvalue(), limits) == "catalog_too_large"


def test_something_that_is_no_zip_is_refused() -> None:
    assert _code(read_catalog_file, b"plain text") == "catalog_file_invalid"


def test_the_built_in_catalog_needs_no_signature_but_checks_one_that_ships(
    pair: tuple[bytes, str],
) -> None:
    private, public = pair
    index = _index()
    assert check_builtin(index, None, None, now=NOW) is None
    keys = json.dumps({"publisher": "Fidonis GmbH", "keys": [{"public_key": public}]}).encode()
    verified = check_builtin(index, sign_index(index, private), keys, now=NOW)
    assert verified is not None and verified.publisher == "Fidonis GmbH"
    assert (
        _code(check_builtin, index, sign_index(index, private), None, now=NOW)
        == "catalog_no_publisher_key"
    )
    other, _ = generate_key_pair()
    assert (
        _code(check_builtin, index, sign_index(index, other), keys, now=NOW)
        == "catalog_signature_unknown_key"
    )


def test_an_unknown_licence_is_refused() -> None:
    assert _code(parse_index, _index(license="free")) == "catalog_invalid"
    assert _code(parse_index, _index(vendor_contact="javascript:alert(1)")) == "catalog_invalid"
    assert _code(parse_index, _index(serial=-1)) == "catalog_invalid"
