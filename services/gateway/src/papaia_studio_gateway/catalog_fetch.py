"""Fetching signed app catalogs for the control plane (ADR-0119).

The control plane has no route out; the gateway has one. A replica claims due
catalog sources over the internal API, fetches each one and hands the result
back, where it is verified again before anything is shown. Per source:

1. The address must be ``https``, pass the operator's outbound host list
   (``PAPAIA_STUDIO_OUTBOUND_ALLOW_HOSTS``) and resolve only to public
   addresses. A private or loopback address is accepted only when the
   source document allows it (``private_network``, approved with four eyes);
   link-local, multicast, unspecified and cloud metadata addresses never.
   The address of the connection actually made is checked again before any
   answer is read, so a name that resolves differently a moment later gains
   nothing.
2. ``index.json`` is fetched with ``If-None-Match`` (the ETag of the copy in
   force), then ``index.json.sig`` next to it; no redirect is followed and
   every answer is capped (index 1 MiB, signature 4 KiB, a bundle at its
   declared size and at most 10 MiB, all bundles together at the control
   plane's budget). A licence key of the source, a secret reference resolved
   here, goes as a bearer token to this address only.
3. The signature is checked here already, so the bundles of a refused index
   are never downloaded; then every bundle not stored yet is fetched, checked
   against its pinned hash and handed over one by one.

Logs name the source and the problem code, never the licence key or answers.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import ipaddress
import logging
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final
from urllib.parse import urljoin, urlsplit

import httpx

from papaia_studio_core.app_catalog import CatalogError, CatalogIndex, CatalogLimits
from papaia_studio_core.app_catalog.signing import (
    MAX_SIGNATURE_BYTES,
    SIGNATURE_FILENAME,
    load_signed,
    parse_keys,
)
from papaia_studio_gateway.allowlist import OutboundHostPolicy, OutboundRefusedError
from papaia_studio_gateway.controlplane import (
    CatalogFetchJob,
    ControlPlaneClient,
    ControlPlaneError,
)
from papaia_studio_gateway.secrets import SecretResolutionError, SecretResolver

__all__ = ["CatalogFetcher", "FetchProblem", "FetchRun"]

_LOG = logging.getLogger("papaia_studio.gateway.catalog_fetch")
_LIMITS: Final = CatalogLimits()
_METADATA_HOSTS: Final = frozenset({"metadata.google.internal", "metadata", "instance-data"})
_USER_AGENT: Final = "papaia-studio-catalog-fetch/1"

Resolver = Callable[[str, int], Awaitable[list[str]]]
Clock = Callable[[], datetime]


class FetchProblem(Exception):  # noqa: N818 - a problem code, not a program error
    """A source could not be fetched; ``code`` is stored as the source's problem."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class FetchRun:
    """Outcome of one run (for tests and the log)."""

    claimed: int = 0
    fetched: int = 0
    unchanged: int = 0
    failed: int = 0


async def _system_resolve(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(
        host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP
    )
    return [str(info[4][0]) for info in infos]


def _address_allowed(raw: str, *, private: bool) -> bool:
    try:
        address = ipaddress.ip_address(raw.split("%", 1)[0])
    except ValueError:
        return False
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    if address.is_link_local or address.is_multicast or address.is_unspecified:
        return False
    if address.is_reserved:
        return False
    return address.is_global or private


class CatalogFetcher:
    """Claims due catalog sources from the control plane and fetches them."""

    def __init__(  # noqa: PLR0913 - collaborators and limits
        self,
        control_plane: ControlPlaneClient,
        secrets: SecretResolver,
        *,
        outbound: OutboundHostPolicy | None = None,
        http: httpx.AsyncClient | None = None,
        resolve: Resolver = _system_resolve,
        clock: Clock = lambda: datetime.now(UTC),
        batch: int = 5,
        timeout: float = 15.0,
    ) -> None:
        self._control_plane = control_plane
        self._secrets = secrets
        self._outbound = outbound or OutboundHostPolicy()
        self._http = http
        self._resolve = resolve
        self._clock = clock
        self._batch = batch
        self._timeout = httpx.Timeout(timeout, connect=min(timeout, 5.0))

    async def run_once(self) -> FetchRun:
        """Claim one batch, fetch every source and report each outcome."""
        try:
            jobs = await self._control_plane.claim_catalog_fetches(self._batch)
        except ControlPlaneError:
            _LOG.warning("catalog sources could not be claimed")
            return FetchRun()
        if not jobs:
            return FetchRun()
        own = self._http is None
        http = self._http or httpx.AsyncClient(
            follow_redirects=False, trust_env=False, timeout=self._timeout
        )
        fetched = unchanged = failed = 0
        try:
            for job in jobs:
                body = await self._fetch(http, job)
                outcome = body["outcome"]
                if outcome == "fetched":
                    fetched += 1
                elif outcome == "not_modified":
                    unchanged += 1
                else:
                    failed += 1
                    _LOG.warning(
                        "catalog not fetched",
                        extra={"catalog_source": job.source, "problem": body.get("problem")},
                    )
                try:
                    await self._control_plane.report_catalog_fetch(job, body)
                except ControlPlaneError:
                    # The lease runs out and the source is handed out again.
                    _LOG.warning("catalog fetch outcome could not be reported")
        finally:
            if own:
                await http.aclose()
        return FetchRun(claimed=len(jobs), fetched=fetched, unchanged=unchanged, failed=failed)

    async def _fetch(self, http: httpx.AsyncClient, job: CatalogFetchJob) -> dict[str, Any]:
        try:
            return await self._fetch_or_raise(http, job)
        except FetchProblem as exc:
            return {"outcome": "failed", "problem": exc.code}
        except CatalogError as exc:
            return {"outcome": "failed", "problem": exc.code}

    def _headers(self, job: CatalogFetchJob) -> dict[str, str]:
        headers = {"User-Agent": _USER_AGENT, "Accept": "application/json, application/zip"}
        if job.license_key_ref:
            try:
                key = self._secrets.resolve(job.license_key_ref)
            except SecretResolutionError as exc:
                raise FetchProblem("catalog_license_key_missing") from exc
            headers["Authorization"] = f"Bearer {key}"
        return headers

    async def _check_address(self, url: str, job: CatalogFetchJob) -> None:
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            raise FetchProblem("catalog_address_refused")
        host = parts.hostname.rstrip(".").casefold()
        if host in _METADATA_HOSTS:
            raise FetchProblem("catalog_address_refused")
        try:
            self._outbound.check_host(host)
        except OutboundRefusedError as exc:
            raise FetchProblem("catalog_address_refused") from exc
        try:
            addresses = await self._resolve(host, parts.port or 443)
        except (OSError, UnicodeError) as exc:
            raise FetchProblem("catalog_unreachable") from exc
        if not addresses or not all(
            _address_allowed(a, private=job.private_network) for a in addresses
        ):
            raise FetchProblem("catalog_address_refused")

    async def _get(  # noqa: PLR0913 - the request and its limits
        self,
        http: httpx.AsyncClient,
        job: CatalogFetchJob,
        url: str,
        headers: dict[str, str],
        cap: int,
        *,
        missing_ok: bool = False,
    ) -> httpx.Response | None:
        await self._check_address(url, job)
        try:
            async with http.stream("GET", url, headers=headers) as response:
                self._check_peer(response, job)
                if response.status_code == 304:  # noqa: PLR2004
                    return response
                if 300 <= response.status_code < 400:  # noqa: PLR2004
                    raise FetchProblem("catalog_fetch_redirect")
                if response.status_code in {401, 403}:
                    raise FetchProblem("catalog_license_refused")
                if response.status_code == 404 and missing_ok:  # noqa: PLR2004
                    return None
                if response.status_code != 200:  # noqa: PLR2004
                    raise FetchProblem("catalog_fetch_status")
                declared = response.headers.get("content-length")
                if declared is not None and declared.isdigit() and int(declared) > cap:
                    raise FetchProblem("catalog_too_large")
                body = bytearray()
                # Decoded bytes: a small compressed answer that inflates is capped too.
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > cap:
                        raise FetchProblem("catalog_too_large")
                return httpx.Response(
                    200, headers={"etag": response.headers.get("etag", "")}, content=bytes(body)
                )
        except httpx.TimeoutException as exc:
            raise FetchProblem("catalog_fetch_timeout") from exc
        except httpx.HTTPError as exc:
            raise FetchProblem("catalog_unreachable") from exc

    @staticmethod
    def _check_peer(response: httpx.Response, job: CatalogFetchJob) -> None:
        """The address actually connected to, where the transport tells it."""
        stream = response.extensions.get("network_stream")
        if stream is None:
            return
        peer = stream.get_extra_info("server_addr")
        if (
            isinstance(peer, tuple)
            and peer
            and not _address_allowed(str(peer[0]), private=job.private_network)
        ):
            raise FetchProblem("catalog_address_refused")

    async def _fetch_or_raise(
        self, http: httpx.AsyncClient, job: CatalogFetchJob
    ) -> dict[str, Any]:
        headers = self._headers(job)
        index_headers = dict(headers)
        if job.etag:
            index_headers["If-None-Match"] = job.etag
        answer = await self._get(http, job, job.url, index_headers, _LIMITS.max_index_bytes)
        assert answer is not None  # noqa: S101 - missing_ok is false
        if answer.status_code == 304:  # noqa: PLR2004
            return {"outcome": "not_modified"}
        index_bytes = answer.content
        etag = answer.headers.get("etag") or None
        sig_url = urljoin(job.url, SIGNATURE_FILENAME)
        sig = await self._get(http, job, sig_url, headers, MAX_SIGNATURE_BYTES, missing_ok=True)
        signature = None if sig is None else sig.content
        # Checked here too, so the bundles of a refused index are never downloaded.
        index, _ = load_signed(
            index_bytes,
            signature,
            parse_keys(job.keys),
            publisher=job.publisher,
            now=self._clock(),
        )
        await self._bundles(http, job, index, headers)
        body: dict[str, Any] = {
            "outcome": "fetched",
            "index": base64.b64encode(index_bytes).decode("ascii"),
            "etag": etag[:256] if etag else None,
        }
        if signature is not None:
            body["signature"] = base64.b64encode(signature).decode("ascii")
        return body

    async def _bundles(
        self,
        http: httpx.AsyncClient,
        job: CatalogFetchJob,
        index: CatalogIndex,
        headers: dict[str, str],
    ) -> None:
        known = set(job.known)
        total = 0
        for entry in index.apps:
            if entry.sha256 in known:
                continue
            # ``bundle`` is ``bundles/<file>.zip`` (checked by the index format):
            # it always resolves below the index's own directory on the same host.
            url = urljoin(job.url, entry.bundle)
            cap = min(entry.size, _LIMITS.max_bundle_bytes)
            answer = await self._get(http, job, url, headers, cap)
            assert answer is not None  # noqa: S101 - missing_ok is false
            data = answer.content
            if hashlib.sha256(data).hexdigest() != entry.sha256:
                raise FetchProblem("catalog_hash_mismatch")
            total += len(data)
            if total > job.max_bytes:
                raise FetchProblem("catalog_too_large")
            try:
                stored = await self._control_plane.put_catalog_bundle(job, entry.sha256, data)
            except ControlPlaneError as exc:
                raise FetchProblem("catalog_bundle_refused") from exc
            if not stored:
                raise FetchProblem("catalog_bundle_refused")
            known.add(entry.sha256)
