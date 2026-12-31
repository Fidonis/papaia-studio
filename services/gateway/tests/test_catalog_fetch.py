"""Fetching signed app catalogs against a mocked catalog server (ADR-0119)."""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, cast

import httpx
import pytest

from papaia_studio_core.app_catalog import CATALOG_FORMAT
from papaia_studio_core.app_catalog.signing import generate_key_pair, sign_index
from papaia_studio_gateway.allowlist import OutboundHostPolicy
from papaia_studio_gateway.catalog_fetch import CatalogFetcher
from papaia_studio_gateway.controlplane import CatalogFetchJob, ControlPlaneClient
from papaia_studio_gateway.secrets import SecretResolver

BASE = "https://apps.vendor.example/catalog"
BUNDLE = b"PK\x03\x04 the app's bundle"
NOW = datetime(2027, 1, 15, tzinfo=UTC)
PRIVATE, PUBLIC = generate_key_pair()


def _index(bundle: bytes = BUNDLE) -> bytes:
    return json.dumps(
        {
            "format": CATALOG_FORMAT,
            "id": "vendor-apps",
            "name": "Vendor Apps",
            "publisher": "Vendor GmbH",
            "serial": 3,
            "apps": [
                {
                    "id": "visitor",
                    "name": "Visitors",
                    "summary": "Register visitors.",
                    "vendor": "Vendor GmbH",
                    "version": "1.1.0",
                    "bundle": "bundles/visitor-1.1.0.zip",
                    "sha256": hashlib.sha256(bundle).hexdigest(),
                    "size": len(bundle),
                    "license": "commercial",
                }
            ],
        }
    ).encode()


class FakeControlPlane:
    def __init__(self, jobs: list[CatalogFetchJob], *, accept: bool = True) -> None:
        self.jobs = jobs
        self.accept = accept
        self.bundles: dict[str, bytes] = {}
        self.reports: list[dict[str, Any]] = []

    async def claim_catalog_fetches(self, limit: int) -> list[CatalogFetchJob]:
        jobs, self.jobs = self.jobs[:limit], self.jobs[limit:]
        return jobs

    async def put_catalog_bundle(self, job: CatalogFetchJob, sha256: str, data: bytes) -> bool:
        self.bundles[sha256] = data
        return self.accept

    async def report_catalog_fetch(self, job: CatalogFetchJob, body: dict[str, Any]) -> None:
        self.reports.append(body)


def _job(**extra: Any) -> CatalogFetchJob:
    data: dict[str, Any] = {
        "tenant": "default",
        "source": "vendor",
        "url": f"{BASE}/index.json",
        "publisher": "Vendor GmbH",
        "keys": [{"public_key": PUBLIC}],
        **extra,
    }
    return CatalogFetchJob.model_validate(data)


Handler = Callable[[httpx.Request], httpx.Response]


def _server(
    *, index: bytes | None = None, signature: bytes | None = None, bundle: bytes = BUNDLE
) -> tuple[Handler, list[httpx.Request]]:
    index = _index() if index is None else index
    signature = sign_index(index, PRIVATE) if signature is None else signature
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path
        if path.endswith("/index.json"):
            if request.headers.get("if-none-match") == '"v3"':
                return httpx.Response(304)
            return httpx.Response(200, content=index, headers={"etag": '"v3"'})
        if path.endswith("/index.json.sig"):
            return httpx.Response(200, content=signature)
        if path.endswith("/bundles/visitor-1.1.0.zip"):
            return httpx.Response(200, content=bundle)
        return httpx.Response(404)

    return handle, seen


async def _public(host: str, port: int) -> list[str]:
    return ["93.184.215.14"]


async def _run(
    control: FakeControlPlane,
    handler: Handler,
    *,
    resolve: Callable[[str, int], Any] = _public,
    secrets: SecretResolver | None = None,
    outbound: OutboundHostPolicy | None = None,
) -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), follow_redirects=False
    ) as http:
        fetcher = CatalogFetcher(
            cast(ControlPlaneClient, control),
            secrets or SecretResolver(environ={}),
            outbound=outbound,
            http=http,
            resolve=resolve,
            clock=lambda: NOW,
        )
        await fetcher.run_once()


async def test_a_signed_catalog_is_fetched_with_its_bundles() -> None:
    control = FakeControlPlane([_job()])
    handler, seen = _server()
    await _run(control, handler)
    (report,) = control.reports
    assert report["outcome"] == "fetched", report
    assert base64.b64decode(report["index"]) == _index()
    assert report["etag"] == '"v3"' and report["signature"]
    assert control.bundles == {hashlib.sha256(BUNDLE).hexdigest(): BUNDLE}
    assert all(r.url.host == "apps.vendor.example" for r in seen)
    assert all("authorization" not in r.headers for r in seen)


async def test_an_unchanged_catalog_answers_304() -> None:
    control = FakeControlPlane([_job(etag='"v3"')])
    handler, seen = _server()
    await _run(control, handler)
    assert control.reports == [{"outcome": "not_modified"}]
    assert len(seen) == 1


async def test_known_bundles_are_not_fetched_again() -> None:
    control = FakeControlPlane([_job(known=[hashlib.sha256(BUNDLE).hexdigest()])])
    handler, seen = _server()
    await _run(control, handler)
    assert control.reports[0]["outcome"] == "fetched"
    assert not any("bundles" in r.url.path for r in seen)


async def test_a_tampered_index_is_refused_before_any_bundle_is_fetched() -> None:
    signature = sign_index(_index(), PRIVATE)
    tampered = _index().replace(b"Register visitors.", b"Register visitors!")
    control = FakeControlPlane([_job()])
    handler, seen = _server(index=tampered, signature=signature)
    await _run(control, handler)
    assert control.reports == [{"outcome": "failed", "problem": "catalog_signature_invalid"}]
    assert not any("bundles" in r.url.path for r in seen)


async def test_a_wrong_key_is_refused() -> None:
    other, _ = generate_key_pair()
    control = FakeControlPlane([_job()])
    handler, _ = _server(signature=sign_index(_index(), other))
    await _run(control, handler)
    assert control.reports[0]["problem"] == "catalog_signature_unknown_key"


async def test_a_tampered_bundle_is_refused() -> None:
    control = FakeControlPlane([_job()])
    handler, _ = _server(bundle=BUNDLE + b"!")
    await _run(control, handler)
    # The bundle is longer than declared: the cap refuses it before the hash does.
    assert control.reports[0]["problem"] in {"catalog_too_large", "catalog_hash_mismatch"}
    assert control.bundles == {}
    same_size = BUNDLE[:-1] + b"?"
    control = FakeControlPlane([_job()])
    handler, _ = _server(bundle=same_size)
    await _run(control, handler)
    assert control.reports[0]["problem"] == "catalog_hash_mismatch"


async def test_redirects_are_not_followed() -> None:
    def redirect(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://evil.example/index.json"})

    control = FakeControlPlane([_job()])
    await _run(control, redirect)
    assert control.reports[0]["problem"] == "catalog_fetch_redirect"


@pytest.mark.parametrize(
    "address", ["127.0.0.1", "10.1.2.3", "192.168.110.30", "169.254.169.254", "::1", "fd00::1"]
)
async def test_private_addresses_are_refused_unless_allowed(address: str) -> None:
    async def resolve(host: str, port: int) -> list[str]:
        return [address]

    control = FakeControlPlane([_job()])
    handler, seen = _server()
    await _run(control, handler, resolve=resolve)
    assert control.reports[0]["problem"] == "catalog_address_refused"
    assert seen == []


async def test_a_private_address_works_when_the_source_allows_it() -> None:
    async def resolve(host: str, port: int) -> list[str]:
        return ["10.1.2.3"]

    control = FakeControlPlane([_job(private_network=True)])
    handler, _ = _server()
    await _run(control, handler, resolve=resolve)
    assert control.reports[0]["outcome"] == "fetched"


async def test_link_local_stays_refused_even_when_private_is_allowed() -> None:
    async def resolve(host: str, port: int) -> list[str]:
        return ["169.254.169.254"]

    control = FakeControlPlane([_job(private_network=True)])
    handler, _ = _server()
    await _run(control, handler, resolve=resolve)
    assert control.reports[0]["problem"] == "catalog_address_refused"


async def test_the_operator_host_list_applies() -> None:
    control = FakeControlPlane([_job()])
    handler, seen = _server()
    await _run(control, handler, outbound=OutboundHostPolicy(["*.fidonis.de"]))
    assert control.reports[0]["problem"] == "catalog_address_refused"
    assert seen == []


async def test_an_oversized_index_is_refused() -> None:
    def huge(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"[" * (2 * 1024 * 1024))

    control = FakeControlPlane([_job()])
    await _run(control, huge)
    assert control.reports[0]["problem"] == "catalog_too_large"


async def test_the_licence_key_goes_as_bearer_to_the_source_only() -> None:
    control = FakeControlPlane([_job(license_key_ref="env:PAPAIA_STUDIO_SECRET_VENDOR")])
    handler, seen = _server()
    secrets = SecretResolver(environ={"PAPAIA_STUDIO_SECRET_VENDOR": "lic-123"})
    await _run(control, handler, secrets=secrets)
    assert control.reports[0]["outcome"] == "fetched"
    assert {r.headers["authorization"] for r in seen} == {"Bearer lic-123"}


async def test_a_missing_licence_key_fails_without_a_request() -> None:
    control = FakeControlPlane([_job(license_key_ref="env:PAPAIA_STUDIO_SECRET_VENDOR")])
    handler, seen = _server()
    await _run(control, handler)
    assert control.reports[0]["problem"] == "catalog_license_key_missing"
    assert seen == []


async def test_a_refused_licence_is_reported() -> None:
    control = FakeControlPlane([_job()])
    await _run(control, lambda request: httpx.Response(403))
    assert control.reports[0]["problem"] == "catalog_license_refused"


async def test_a_bundle_the_control_plane_refuses_fails_the_fetch() -> None:
    control = FakeControlPlane([_job()], accept=False)
    handler, _ = _server()
    await _run(control, handler)
    assert control.reports[0]["problem"] == "catalog_bundle_refused"
