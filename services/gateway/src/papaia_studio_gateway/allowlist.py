"""Operator allowlists for outbound addresses (B-4EYES, ADR-0035).

Two lists set by the host operator, who is the trust root (they control the
host and its secrets). Neither can be changed through the console or the
control-plane API, so one administrator cannot point the platform at an
address they control:

* **Token endpoints** (``PAPAIA_STUDIO_TOKEN_ENDPOINT_ALLOWLIST``). A token
  exchange sends a person's IdP token and a client secret. Before any exchange
  the endpoint must equal an entry exactly (scheme, host, port and path). Unset,
  the list is exactly the ``token_endpoint`` of the configured issuer's
  discovery document: the common case of one IdP needs no configuration, and a
  connector registered with a foreign token endpoint never receives anything.
* **Outbound hosts** (``PAPAIA_STUDIO_OUTBOUND_ALLOW_HOSTS``, optional). When
  set, connectors, data sources, REST and Power BI bases, LLM backends and
  egress targets outside the list are refused at call time. Entries are host
  names or ``*.domain`` patterns (a pattern matches sub-domains, not the domain
  itself). Unset keeps the address-range rules of release 0.1.

A refusal makes no network request at all; callers report ``unavailable``
and a security event.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Iterable
from urllib.parse import urlsplit

import httpx

__all__ = [
    "OutboundHostPolicy",
    "OutboundRefusedError",
    "TokenEndpointAllowlist",
    "dsn_host",
    "normalize_endpoint",
    "parse_list",
]

_LABEL = r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?"
_HOST_PATTERN = re.compile(rf"^(\*\.)?{_LABEL}(\.{_LABEL})*$")


class OutboundRefusedError(RuntimeError):
    """An address is outside an operator allowlist; nothing was sent."""


def parse_list(value: str | None) -> tuple[str, ...]:
    """Comma- or whitespace-separated entries, empty entries dropped."""
    if not value:
        return ()
    return tuple(item.strip() for item in re.split(r"[,\s]+", value) if item.strip())


def normalize_endpoint(url: str) -> tuple[str, str, int, str] | None:
    """``(scheme, host, port, path)`` of an absolute URL, or ``None`` when not comparable.

    Query strings and fragments make an endpoint incomparable (a token
    endpoint has neither); default ports are made explicit so that
    ``https://idp`` and ``https://idp:443`` are the same entry.
    """
    try:
        parsed = httpx.URL(url)
    except (httpx.InvalidURL, TypeError):
        return None
    if parsed.scheme not in {"https", "http"} or not parsed.host:
        return None
    if parsed.query or parsed.fragment or parsed.userinfo:
        return None
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return (parsed.scheme, parsed.host.lower().rstrip("."), port, parsed.path or "/")


class TokenEndpointAllowlist:
    """Exact-match allowlist of token endpoints.

    ``discovered`` returns the issuer's token endpoint; it is consulted only
    when no list is configured and is cached after the first success.
    """

    def __init__(
        self,
        configured: Iterable[str],
        *,
        discovered: Callable[[], Awaitable[str]] | None = None,
    ) -> None:
        entries = []
        for item in configured:
            normalized = normalize_endpoint(item)
            if normalized is None or normalized[0] != "https":
                raise ValueError("token endpoint allowlist entries must be absolute https URLs")
            entries.append(normalized)
        self._configured = frozenset(entries)
        self._discovered = discovered
        self._default: frozenset[tuple[str, str, int, str]] | None = None

    async def entries(self) -> frozenset[tuple[str, str, int, str]]:
        """The effective list (configured, else the discovered endpoint)."""
        if self._configured:
            return self._configured
        if self._default is None:
            if self._discovered is None:
                return frozenset()
            try:
                endpoint = await self._discovered()
            except Exception:  # noqa: BLE001 - discovery failure means "allow nothing"
                return frozenset()
            normalized = normalize_endpoint(endpoint)
            self._default = frozenset() if normalized is None else frozenset({normalized})
        return self._default

    async def allows(self, url: str) -> bool:
        """True when ``url`` equals an allowlisted endpoint."""
        normalized = normalize_endpoint(url)
        return normalized is not None and normalized in await self.entries()


class OutboundHostPolicy:
    """Optional host allowlist for every outbound data path."""

    def __init__(self, patterns: Iterable[str] = ()) -> None:
        exact: set[str] = set()
        suffixes: set[str] = set()
        for raw in patterns:
            item = raw.strip().lower().rstrip(".")
            if not _HOST_PATTERN.fullmatch(item):
                raise ValueError(f"invalid outbound host pattern: {raw!r}")
            if item.startswith("*."):
                suffixes.add(item[1:])
            else:
                exact.add(item)
        self._exact = frozenset(exact)
        self._suffixes = tuple(sorted(suffixes))
        self._enabled = bool(exact or suffixes)

    @property
    def enabled(self) -> bool:
        """Whether a list is configured (unset allows every host)."""
        return self._enabled

    def allows_host(self, host: str | None) -> bool:
        """True when ``host`` is listed or no list is configured."""
        if not self._enabled:
            return True
        if not host:
            return False
        name = host.lower().rstrip(".")
        return name in self._exact or any(name.endswith(suffix) for suffix in self._suffixes)

    def check_url(self, url: str) -> None:
        """Raise :class:`OutboundRefusedError` for a URL whose host is not listed."""
        if not self._enabled:
            return
        try:
            host = httpx.URL(url).host
        except (httpx.InvalidURL, TypeError) as exc:
            raise OutboundRefusedError("outbound address is not a valid URL") from exc
        if not self.allows_host(host):
            raise OutboundRefusedError("outbound host is not on the allowlist")

    def check_host(self, host: str | None) -> None:
        """Raise :class:`OutboundRefusedError` for a host that is not listed."""
        if not self.allows_host(host):
            raise OutboundRefusedError("outbound host is not on the allowlist")


def dsn_host(dsn: str) -> str | None:
    """Host of a URL-form or keyword-form database DSN (``None`` when absent).

    Used for the outbound host allowlist only: a DSN without a host (a local
    socket) has nothing to check and is refused when a list is configured.
    """
    if "://" in dsn:
        try:
            return urlsplit(dsn).hostname
        except ValueError:
            return None
    match = re.search(r"(?:^|\s)host\s*=\s*'?([^\s']+)'?", dsn)
    return match.group(1) if match else None
