"""App catalog format: index limits, hash pinning, requirement comparison (ADR-0116)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest
import yaml

from papaia_studio_core.app_catalog import (
    CATALOG_FORMAT,
    AppEntry,
    CatalogError,
    CatalogLimits,
    check_requirements,
    parse_index,
    parse_version,
    requirements_of,
    rewrite_manifest,
    verify_bundle,
)

BUNDLE = b"PK-bundle-bytes"


def _entry(**extra: Any) -> dict[str, Any]:
    return {
        "id": "defect-report",
        "name": "Mängelmeldung",
        "summary": "Schäden melden.",
        "vendor": "Fidonis",
        "version": "1.2.0",
        "bundle": "bundles/defect-report-1.2.0.zip",
        "sha256": hashlib.sha256(BUNDLE).hexdigest(),
        "size": len(BUNDLE),
        **extra,
    }


def _index(apps: list[dict[str, Any]], **extra: Any) -> bytes:
    doc = {
        "format": CATALOG_FORMAT,
        "id": "acme",
        "name": "Acme",
        "publisher": "Acme",
        "apps": apps,
    }
    return json.dumps({**doc, **extra}).encode()


def _code(data: bytes, limits: CatalogLimits | None = None) -> str:
    with pytest.raises(CatalogError) as exc:
        parse_index(data, limits)
    return exc.value.code


def test_a_valid_index_is_read() -> None:
    index = parse_index(_index([_entry()]))
    entry = index.app("defect-report")
    assert entry is not None and entry.version == "1.2.0"
    assert index.app("other") is None


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"not json", "catalog_invalid"),
        (_index([_entry()], format="other/v9"), "catalog_invalid"),
        (_index([_entry(), _entry()]), "catalog_invalid"),
        (_index([_entry(version="1.2")]), "catalog_invalid"),
        (_index([_entry(bundle="../evil.zip")]), "catalog_invalid"),
        (_index([_entry(icon="https://evil.example/x.png")]), "catalog_invalid"),
        (_index([_entry(sha256="abc")]), "catalog_invalid"),
        (_index([_entry(extra="field")]), "catalog_invalid"),
    ],
)
def test_an_index_that_does_not_match_is_refused(data: bytes, code: str) -> None:
    assert _code(data) == code


def test_limits_of_the_index() -> None:
    assert _code(b" " * 2_000_000) == "catalog_too_large"
    assert _code(_index([_entry()]), CatalogLimits(max_apps=0)) == "catalog_too_large"
    assert _code(_index([_entry(size=11 * 1024 * 1024)])) == "catalog_too_large"


def test_the_bundle_is_pinned_by_its_hash() -> None:
    entry = AppEntry.model_validate(_entry())
    verify_bundle(BUNDLE, entry)
    with pytest.raises(CatalogError) as exc:
        verify_bundle(BUNDLE + b"x", entry)
    assert exc.value.code == "catalog_hash_mismatch"
    with pytest.raises(CatalogError) as big:
        verify_bundle(BUNDLE, entry, CatalogLimits(max_bundle_bytes=3))
    assert big.value.code == "catalog_too_large"


MANIFEST = {
    "apiVersion": "papaia-studio/v1",
    "kind": "App",
    "metadata": {"slug": "defect-report", "name": "Mängelmeldung", "team": "example-team"},
    "spec": {
        "entry": "index.html",
        "visibility": {"reach": "org", "groups": ["all"]},
        "permissions": [
            {"kind": "tool", "connector": "demo", "tools": ["list_invoices"]},
            {"kind": "egress", "channel": "flow", "targets": ["leave-request"]},
            {"kind": "llm", "models": ["default"]},
            {"kind": "media", "capture": ["photo"], "class": "internal"},
            {"kind": "store", "tables": ["reports"]},
        ],
        "store": {"tables": [{"name": "reports", "class": "employee", "columns": []}]},
    },
}


def _files(manifest: dict[str, Any]) -> dict[str, bytes]:
    return {"papaia-studio.yaml": yaml.safe_dump(manifest).encode(), "index.html": b"<p>hi</p>"}


def test_requirements_are_read_from_the_manifest() -> None:
    r = requirements_of(MANIFEST)
    assert r.connectors == {"demo": ("list_invoices",)}
    assert r.flow == ("leave-request",)
    assert r.models == ("default",)
    assert r.media == ("photo",)
    assert r.personal_data is True


def test_a_bundle_that_asks_for_more_than_its_card_is_refused() -> None:
    honest = AppEntry.model_validate(
        _entry(requires=requirements_of(MANIFEST).model_dump(mode="json"))
    )
    assert check_requirements(_files(MANIFEST), honest).flow == ("leave-request",)
    silent = AppEntry.model_validate(_entry())
    with pytest.raises(CatalogError) as exc:
        check_requirements(_files(MANIFEST), silent)
    assert exc.value.code == "catalog_requirements_mismatch"
    with pytest.raises(CatalogError) as missing:
        check_requirements({"index.html": b""}, honest)
    assert missing.value.code == "catalog_bundle_invalid"


def test_the_manifest_gets_the_new_identity_and_private_reach() -> None:
    files = rewrite_manifest(
        _files(MANIFEST), slug="maengel-abc123", name="Mängel", team="controlling", origin="Acme"
    )
    text = files["papaia-studio.yaml"].decode()
    assert text.startswith("# Taken over from the app catalog: Acme.")
    doc = yaml.safe_load(text)
    assert doc["metadata"] == {"slug": "maengel-abc123", "name": "Mängel", "team": "controlling"}
    assert doc["spec"]["visibility"] == {"reach": "private"}
    with pytest.raises(ValueError, match="slug"):
        rewrite_manifest(_files(MANIFEST), slug="X", name="n", team="t", origin="o")


def test_versions_sort_semantically() -> None:
    assert parse_version("1.10.0") > parse_version("1.9.9")
    assert parse_version("2.0.0-rc.1") < parse_version("2.0.0")
    with pytest.raises(ValueError, match="semantic"):
        parse_version("v1")
