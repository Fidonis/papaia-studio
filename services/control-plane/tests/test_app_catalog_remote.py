"""Signed remote app catalogs: sources, import, fetch by the gateway, install, upgrade (ADR-0120).

Keys are generated per test run; the bundles are the built-in catalog's, so
taking an app over runs the real check pipeline.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import zipfile
from datetime import timedelta
from typing import Any

import pytest

from papaia_studio_core.app_catalog import CATALOG_FORMAT, builtin_bundle, builtin_index
from papaia_studio_core.app_catalog.signing import (
    generate_key_pair,
    pack_catalog_file,
    sign_index,
)

ADMIN = "u-admin"
ADMIN_CLAIMS: dict[str, Any] = {"roles": ("platform_admin",), "person": "p-admin"}
ADMIN2 = "u-admin2"
ADMIN2_CLAIMS: dict[str, Any] = {"roles": ("platform_admin",), "person": "p-admin2"}
INTERNAL = {"Authorization": "Bearer " + "i" * 40}
TEAM = "controlling"
SOURCE = "vendor"
URL = "https://apps.vendor.example/catalog/index.json"
PRIVATE, PUBLIC = generate_key_pair()


def _bundle(version: str) -> bytes:
    """The built-in defect report, with a file that differs per version."""
    entry = builtin_index().app("defect-report")
    assert entry is not None
    source = zipfile.ZipFile(io.BytesIO(builtin_bundle(entry)))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            target.writestr(info, source.read(info))
        target.writestr("CHANGES.md", f"# Version {version}\n")
    return out.getvalue()


def _catalog(version: str = "1.0.0", serial: int = 1) -> tuple[bytes, dict[str, bytes]]:
    entry = builtin_index().app("defect-report")
    assert entry is not None
    bundle = _bundle(version)
    path = f"bundles/defect-report-{version}.zip"
    app = {
        **entry.model_dump(mode="json", exclude_none=True),
        "vendor": "Vendor GmbH",
        "version": version,
        "bundle": path,
        "sha256": hashlib.sha256(bundle).hexdigest(),
        "size": len(bundle),
        "license": "commercial",
        "vendor_contact": "sales@vendor.example",
    }
    index = {
        "format": CATALOG_FORMAT,
        "id": "vendor-apps",
        "name": "Vendor Apps",
        "publisher": "Vendor GmbH",
        "serial": serial,
        "apps": [app],
    }
    return json.dumps(index).encode(), {path: bundle}


def _file(version: str = "1.0.0", serial: int = 1, private: bytes = PRIVATE) -> bytes:
    index, bundles = _catalog(version, serial)
    return pack_catalog_file(index, sign_index(index, private), bundles)


def _spec(**extra: Any) -> dict[str, Any]:
    return {
        "url": URL,
        "title": "Vendor Apps",
        "publisher": "Vendor GmbH",
        "keys": [{"public_key": PUBLIC}],
        **extra,
    }


async def _configure(flow: Any, spec: dict[str, Any] | None = None) -> None:
    await flow.touch(ADMIN, **ADMIN_CLAIMS)
    await flow.touch(ADMIN2, **ADMIN2_CLAIMS)
    path = f"/api/v1/config/app-catalogs/{SOURCE}"
    put = await flow.api.request(
        "PUT", path, ADMIN, claims=ADMIN_CLAIMS, json={"spec": spec or _spec()}
    )
    assert put.status_code == 202, put.text
    approved = await flow.api.request(
        "POST",
        f"/api/v1/config-changes/{put.json()['change_id']}:approve",
        ADMIN2,
        claims=ADMIN2_CLAIMS,
    )
    assert approved.status_code == 200, approved.text


async def _import(flow: Any, data: bytes) -> Any:
    return await flow.api.request(
        "POST",
        f"/api/v1/app-catalog/sources/{SOURCE}:import",
        ADMIN,
        claims=ADMIN_CLAIMS,
        files={"file": ("vendor.zip", data, "application/zip")},
    )


async def _listing(flow: Any) -> dict[str, Any]:
    response = await flow.api.request(
        "GET", "/api/v1/app-catalog", flow.AUTHOR, claims=flow.author_claims()
    )
    assert response.status_code == 200, response.text
    return {c["key"]: c for c in response.json()["catalogs"]}


@pytest.mark.parametrize(
    "spec",
    [
        _spec(keys=[]),
        {k: v for k, v in _spec().items() if k != "publisher"},
        _spec(keys=[{"public_key": "short"}]),
        _spec(url="https://10.0.0.5/index.json"),
        _spec(url="https://169.254.169.254/index.json", private_network=True),
        _spec(url="https://apps.vendor.example/index.json?x=1"),
        _spec(license_key_ref="plain-secret"),
    ],
)
async def test_a_source_needs_keys_a_publisher_and_a_public_address(
    flow: Any, spec: dict[str, Any]
) -> None:
    await flow.touch(ADMIN, **ADMIN_CLAIMS)
    response = await flow.api.request(
        "PUT",
        f"/api/v1/config/app-catalogs/{SOURCE}",
        ADMIN,
        claims=ADMIN_CLAIMS,
        json={"spec": spec},
    )
    assert response.status_code == 422, response.text


async def test_a_configured_source_is_not_shown_before_it_is_fetched(flow: Any) -> None:
    await _configure(flow, _spec(url="https://10.0.0.5/catalog/index.json", private_network=True))
    catalog = (await _listing(flow))[SOURCE]
    assert catalog["available"] is False and catalog["problem"] == "catalog_not_fetched"


async def test_an_imported_catalog_is_shown_signed_and_taken_over_and_upgraded(flow: Any) -> None:
    await _configure(flow, _spec(url=None))
    imported = await _import(flow, _file())
    assert imported.status_code == 200, imported.text
    assert imported.json()["available"] is True and imported.json()["received_via"] == "import"

    catalog = (await _listing(flow))[SOURCE]
    assert catalog["available"] is True and catalog["trust"] == "signature"
    assert catalog["signed_by"] == "Vendor GmbH" and catalog["serial"] == 1
    (app,) = catalog["apps"]
    assert app["license"] == "commercial" and app["vendor_contact"] == "sales@vendor.example"

    install = await flow.api.request(
        "POST",
        f"/api/v1/app-catalog/{SOURCE}/apps/defect-report:install",
        flow.AUTHOR,
        claims=flow.author_claims(),
        json={"team": TEAM},
    )
    assert install.status_code == 201, install.text
    body = install.json()
    assert body["app"]["reach"] == "private"
    assert body["report"]["blocked"] is False, body["report"]["findings"]
    assert body["origin"]["catalog_id"] == SOURCE and body["origin"]["version"] == "1.0.0"
    app_id = body["app"]["id"]

    # A newer version arrives: the upgrade notice appears, then the owner applies it.
    assert (await _import(flow, _file("1.1.0", serial=2))).status_code == 200
    origin = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/catalog-origin", flow.AUTHOR, claims=flow.author_claims()
    )
    assert origin.json()["update_available"] is True
    assert origin.json()["latest_version"] == "1.1.0"
    upgraded = await flow.api.request(
        "POST",
        f"/api/v1/apps/{app_id}/catalog-origin:update",
        flow.AUTHOR,
        claims=flow.author_claims(),
    )
    assert upgraded.status_code == 201, upgraded.text
    assert upgraded.json()["origin"]["version"] == "1.1.0"


def _tampered_bundle() -> bytes:
    index, bundles = _catalog()
    tampered = {k: v + b"x" for k, v in bundles.items()}
    return pack_catalog_file(index, sign_index(index, PRIVATE), tampered)


def _tampered_index() -> bytes:
    index, bundles = _catalog()
    signature = sign_index(index, PRIVATE)
    return pack_catalog_file(index.replace(b"Vendor Apps", b"Vendor Appz"), signature, bundles)


@pytest.mark.parametrize(
    ("data_of", "code"),
    [
        (lambda: _file(private=generate_key_pair()[0]), "catalog_signature_unknown_key"),
        (_tampered_bundle, "catalog_hash_mismatch"),
        (_tampered_index, "catalog_signature_invalid"),
        (lambda: b"no zip", "catalog_file_invalid"),
    ],
)
async def test_an_import_that_does_not_verify_changes_nothing(
    flow: Any, data_of: Any, code: str
) -> None:
    await _configure(flow, _spec(url=None))
    refused = await _import(flow, data_of())
    assert refused.status_code in {413, 422}, refused.text
    assert refused.json()["code"] == code
    assert (await _listing(flow))[SOURCE]["available"] is False


async def test_an_older_serial_is_refused_and_the_copy_in_force_stays(flow: Any) -> None:
    await _configure(flow, _spec(url=None))
    assert (await _import(flow, _file("1.1.0", serial=5))).status_code == 200
    older = await _import(flow, _file("1.0.0", serial=4))
    assert older.status_code == 422 and older.json()["code"] == "catalog_rollback"
    assert (await _listing(flow))[SOURCE]["serial"] == 5


async def test_an_expired_key_withdraws_the_copy(flow: Any, clock: Any) -> None:
    await _configure(
        flow, _spec(url=None, keys=[{"public_key": PUBLIC, "not_after": "2099-12-31"}])
    )
    assert (await _import(flow, _file())).status_code == 200
    clock.now = clock.now.replace(year=2100)
    catalog = (await _listing(flow))[SOURCE]
    assert catalog["available"] is False and catalog["problem"] == "catalog_signature_key_expired"


async def _claim(flow: Any) -> list[dict[str, Any]]:
    response = await flow.api.request(
        "POST", "/internal/v1/app-catalog-fetch:claim", headers=INTERNAL, json={"limit": 5}
    )
    assert response.status_code == 200, response.text
    return list(response.json()["items"])


async def _result(flow: Any, job: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    response = await flow.api.request(
        "POST",
        f"/internal/v1/app-catalog-fetch/{job['tenant']}/{job['source']}:result",
        headers=INTERNAL,
        json=body,
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


async def test_the_gateway_fetches_through_the_internal_api(flow: Any, clock: Any) -> None:
    await _configure(flow)
    unauthenticated = await flow.api.request(
        "POST", "/internal/v1/app-catalog-fetch:claim", json={"limit": 5}
    )
    assert unauthenticated.status_code == 401
    (job,) = await _claim(flow)
    assert job["url"] == URL and job["keys"] == [{"public_key": PUBLIC}] and job["known"] == []
    assert await _claim(flow) == []  # leased to the first caller

    index, bundles = _catalog()
    (bundle,) = bundles.values()
    sha = hashlib.sha256(bundle).hexdigest()
    base = f"/internal/v1/app-catalog-fetch/{job['tenant']}/{SOURCE}/bundles"
    wrong = await flow.api.request("PUT", f"{base}/{'0' * 64}", headers=INTERNAL, content=bundle)
    assert wrong.json() == {"stored": False}
    put = await flow.api.request("PUT", f"{base}/{sha}", headers=INTERNAL, content=bundle)
    assert put.json() == {"stored": True}
    good = {
        "outcome": "fetched",
        "index": base64.b64encode(index).decode(),
        "signature": base64.b64encode(sign_index(index, PRIVATE)).decode(),
        "etag": '"v1"',
    }
    assert await _result(flow, job, good) == {"recorded": True, "problem": None}
    assert (await _listing(flow))[SOURCE]["received_via"] == "fetch"

    # "Fetch now" makes it due again; a failed fetch keeps the last good copy.
    refreshed = await flow.api.request(
        "POST", f"/api/v1/app-catalog/sources/{SOURCE}:refresh", ADMIN, claims=ADMIN_CLAIMS
    )
    assert refreshed.status_code == 200, refreshed.text
    (again,) = await _claim(flow)
    assert again["etag"] == '"v1"' and again["known"] == [sha]
    bad = {
        **good,
        "signature": base64.b64encode(sign_index(index, generate_key_pair()[0])).decode(),
    }
    bad["index"] = base64.b64encode(_catalog(serial=2)[0]).decode()
    stored = await _result(flow, again, bad)
    assert stored == {"recorded": True, "problem": "catalog_signature_unknown_key"}
    catalog = (await _listing(flow))[SOURCE]
    assert catalog["available"] is True and catalog["serial"] == 1
    assert catalog["fetch_problem"] == "catalog_signature_unknown_key"

    statuses = await flow.api.request(
        "GET", "/api/v1/app-catalog/sources", ADMIN, claims=ADMIN_CLAIMS
    )
    (status,) = statuses.json()
    assert (
        status["available"] is True and status["fetch_problem"] == "catalog_signature_unknown_key"
    )
    assert status["next_fetch_at"] is not None
    # Not due before the retry time; due afterwards, and an unchanged answer clears the problem.
    assert await _claim(flow) == []
    clock.now += timedelta(hours=1)
    (third,) = await _claim(flow)
    assert await _result(flow, third, {"outcome": "not_modified"}) == {
        "recorded": True,
        "problem": None,
    }
    assert (await _listing(flow))[SOURCE]["fetch_problem"] is None


async def test_an_index_whose_bundles_did_not_arrive_is_refused(flow: Any) -> None:
    await _configure(flow)
    (job,) = await _claim(flow)
    index, _ = _catalog()
    stored = await _result(
        flow,
        job,
        {
            "outcome": "fetched",
            "index": base64.b64encode(index).decode(),
            "signature": base64.b64encode(sign_index(index, PRIVATE)).decode(),
        },
    )
    assert stored["problem"] == "catalog_bundle_missing"
    assert (await _listing(flow))[SOURCE]["available"] is False


async def test_only_platform_administrators_manage_sources(flow: Any) -> None:
    await _configure(flow)
    for method, path in (
        ("GET", "/api/v1/app-catalog/sources"),
        ("POST", f"/api/v1/app-catalog/sources/{SOURCE}:refresh"),
    ):
        response = await flow.api.request(method, path, flow.AUTHOR, claims=flow.author_claims())
        assert response.status_code == 403, (path, response.text)
