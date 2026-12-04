"""Kill list for released bundles (spec section 6.5).

A kill switch stops an app in the gateway, but a browser that already has the
bundle URL could still load the code from the app-host. The app-host
therefore keeps its own copy of the killed releases and answers them with 404
plus ``Clear-Site-Data``.

The control plane resolves every kill level that affects bundles (tenant, app,
release, owner) into tenant ids and release digests, so the app-host needs no
knowledge of apps or owners. Two sources are supported (ADR-0012):

- :class:`HttpKillListSource` polls ``GET /internal/v1/killswitch/version``
  and refetches ``GET /internal/v1/killswitch/releases`` when the version
  changes, exactly like the gateway's kill-switch poll.
- :class:`FileKillListSource` reads the same JSON document from a file that
  the control plane writes into a shared volume, for deployments where the
  app-host must have no network egress at all.

Fail closed: until the first list has been loaded, and whenever the last
successful refresh is older than the configured staleness bound, bundle
requests are answered with 503 instead of being served from a possibly
outdated list.
"""

from __future__ import annotations

import json
import logging
import os
import re
import ssl
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Protocol

import anyio
import httpx

__all__ = [
    "MAX_DOCUMENT_BYTES",
    "FileKillListSource",
    "HttpKillListSource",
    "KillList",
    "KillListError",
    "KillListMonitor",
    "KillListSource",
    "parse_kill_list",
]

logger = logging.getLogger(__name__)

MAX_DOCUMENT_BYTES: Final = 8 * 1024 * 1024
VERSION_PATH: Final = "/internal/v1/killswitch/version"
RELEASES_PATH: Final = "/internal/v1/killswitch/releases"

_TENANT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_DIGEST = re.compile(r"^[0-9a-f]{64}$")


class KillListError(ValueError):
    """The kill list could not be loaded or is malformed."""


@dataclass(frozen=True, slots=True)
class KillList:
    """Killed tenants and releases at one control-plane version."""

    version: int = 0
    tenants: frozenset[str] = frozenset()
    releases: frozenset[tuple[str, str]] = frozenset()

    def is_killed(self, tenant: str, digest: str) -> bool:
        """Whether ``digest`` of ``tenant`` must not be served."""
        return tenant in self.tenants or (tenant, digest) in self.releases


def _require_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise KillListError(f"{name} must be a non-negative integer")
    return value


def parse_kill_list(document: object) -> KillList:
    """Validate the JSON document shared by both sources.

    Shape: ``{"version": int, "tenants": [str], "releases": [{"tenant": str,
    "digest": str}]}``. Unknown keys are rejected so that a future format
    change cannot be misread as an empty list.
    """
    if not isinstance(document, Mapping):
        raise KillListError("kill list must be a JSON object")
    unknown = set(document) - {"version", "tenants", "releases"}
    if unknown:
        raise KillListError("kill list has unknown keys")
    version = _require_int(document.get("version"), "version")
    raw_tenants = document.get("tenants", [])
    raw_releases = document.get("releases", [])
    if not isinstance(raw_tenants, list) or not isinstance(raw_releases, list):
        raise KillListError("tenants and releases must be lists")
    tenants: set[str] = set()
    for tenant in raw_tenants:
        if not isinstance(tenant, str) or not _TENANT.match(tenant):
            raise KillListError("invalid tenant id in kill list")
        tenants.add(tenant)
    releases: set[tuple[str, str]] = set()
    for item in raw_releases:
        if not isinstance(item, Mapping) or set(item) != {"tenant", "digest"}:
            raise KillListError("release entries need exactly tenant and digest")
        tenant, digest = item["tenant"], item["digest"]
        if not isinstance(tenant, str) or not _TENANT.match(tenant):
            raise KillListError("invalid tenant id in kill list")
        if not isinstance(digest, str) or not _DIGEST.match(digest):
            raise KillListError("invalid digest in kill list")
        releases.add((tenant, digest))
    return KillList(version, frozenset(tenants), frozenset(releases))


def _decode(data: bytes) -> Any:
    if len(data) > MAX_DOCUMENT_BYTES:
        raise KillListError("kill list document too large")
    try:
        return json.loads(data)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise KillListError("kill list is not valid JSON") from exc


def _tls_context(mtls_cert: tuple[str, str] | None, mtls_ca: str | None) -> ssl.SSLContext | bool:
    """TLS towards the control plane: its CA and the client certificate in one context.

    httpx builds its own context from a CA path and then leaves ``cert=`` out,
    so the client certificate, by which the control plane tells the app-host
    under mTLS, is loaded into the context here, as in the gateway. Without
    either file the client keeps the default verification.
    """
    if mtls_cert is None and mtls_ca is None:
        return True
    context = ssl.create_default_context(cafile=mtls_ca)
    if mtls_cert is not None:
        context.load_cert_chain(*mtls_cert)
    return context


class KillListSource(Protocol):
    """Something that can produce the current kill list."""

    async def fetch(self, current: KillList | None) -> KillList:
        """Return the current list; may return ``current`` when nothing changed."""

    async def aclose(self) -> None:
        """Release resources."""


class HttpKillListSource:
    """Polls the control plane's internal kill-switch endpoints."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        """``client`` carries base URL, authentication (secret or mTLS) and timeouts."""
        self._client = client

    @classmethod
    def create(
        cls,
        base_url: str,
        *,
        secret: str | None,
        mtls_cert: tuple[str, str] | None,
        mtls_ca: str | None,
        timeout: float,
    ) -> HttpKillListSource:
        """Build a source with an owned HTTP client."""
        headers = {"Accept": "application/json"}
        if secret:
            headers["Authorization"] = f"Bearer {secret}"
        client = httpx.AsyncClient(
            base_url=base_url,
            headers=headers,
            verify=_tls_context(mtls_cert, mtls_ca),
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
        )
        return cls(client)

    async def _get_json(self, path: str) -> Any:
        response = await self._client.get(path)
        if response.status_code != httpx.codes.OK:
            raise KillListError(f"control plane answered {response.status_code} for {path}")
        return _decode(response.content)

    async def fetch(self, current: KillList | None) -> KillList:
        """Refetch the release list only when the version changed."""
        version_doc = await self._get_json(VERSION_PATH)
        if not isinstance(version_doc, Mapping):
            raise KillListError("version document must be a JSON object")
        version = _require_int(version_doc.get("version"), "version")
        if current is not None and version == current.version:
            return current
        return parse_kill_list(await self._get_json(RELEASES_PATH))

    async def aclose(self) -> None:
        """Close the HTTP client."""
        await self._client.aclose()


class FileKillListSource:
    """Reads the kill list from a JSON file written by the control plane."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self._path = Path(path)

    def _read(self) -> KillList:
        try:
            with self._path.open("rb") as handle:
                data = handle.read(MAX_DOCUMENT_BYTES + 1)
        except OSError as exc:
            raise KillListError("kill list file is not readable") from exc
        return parse_kill_list(_decode(data))

    async def fetch(self, current: KillList | None) -> KillList:
        """Read the file; a missing or broken file is an error, never an empty list."""
        del current  # the file is small; reading it is cheaper than tracking mtimes
        return await anyio.to_thread.run_sync(self._read)

    async def aclose(self) -> None:
        """Nothing to release."""


@dataclass
class KillListMonitor:
    """Keeps the kill list current and decides whether serving is safe.

    ``clock`` is injectable so freshness rules are testable without sleeping.
    """

    source: KillListSource
    poll_interval: float = 1.0
    max_staleness: float = 30.0
    clock: Callable[[], float] = time.monotonic
    _current: KillList | None = field(default=None, init=False)
    _last_success: float | None = field(default=None, init=False)
    _failing: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        if self.poll_interval <= 0 or self.max_staleness <= 0:
            raise ValueError("poll_interval and max_staleness must be positive")
        if self.max_staleness < self.poll_interval:
            raise ValueError("max_staleness must be at least the poll interval")

    @property
    def current(self) -> KillList | None:
        """The last successfully loaded list, if any."""
        return self._current

    def fresh(self) -> bool:
        """Whether the list is recent enough to serve bundles against."""
        if self._current is None or self._last_success is None:
            return False
        return self.clock() - self._last_success <= self.max_staleness

    async def refresh(self) -> bool:
        """Poll once. Returns whether the poll succeeded."""
        try:
            new = await self.source.fetch(self._current)
        except (KillListError, httpx.HTTPError, OSError) as exc:
            if not self._failing:
                logger.warning("kill list refresh failed: %s", type(exc).__name__)
            self._failing = True
            return False
        if self._current is not None and new.version < self._current.version:
            # A lower version means a stale replica answered; keep the newer list.
            logger.warning("kill list version went backwards; keeping the newer list")
        else:
            if self._current is None or new.version != self._current.version:
                logger.info("kill list loaded (version %d)", new.version)
            self._current = new
        if self._failing:
            logger.info("kill list refresh recovered")
        self._failing = False
        self._last_success = self.clock()
        return True

    async def run(self) -> None:
        """Poll forever; cancelled by the application lifespan."""
        while True:
            await self.refresh()
            await anyio.sleep(self.poll_interval)
