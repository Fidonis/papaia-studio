"""Server-to-server calls to a public origin over the add-on's internal network.

In the papaia add-on no service has a route off the host (STU-13, S-07): every
network is ``internal: true``. Two services still have to talk to peers whose
*public* address is part of the protocol:

* the gateway to the identity provider: the issuer, and with it every URL the
  discovery document names, is the browser-facing address
  (``https://id.example.com/realms/papaia``), while the provider itself answers
  on the platform network as ``https://keycloak:8443``;
* the builder MCP server to the gateway: the authorization server it trusts is
  the Studio URL, and the gateway answers on the app network as
  ``http://papaia-studio-gateway:8080``.

A :class:`Backchannel` names one such pair of origins. :meth:`Backchannel.route`
turns a URL on the public origin into the same URL on the internal origin and
leaves every other URL alone; the caller keeps the public URL everywhere else
(issuer comparison, audience, redirect URIs, the ``Host`` header). Only the
origin is replaced, never the path, so the mapping cannot send a request to
another resource of the peer than the one the public URL names.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final
from urllib.parse import urlsplit, urlunsplit

__all__ = ["Backchannel", "BackchannelError", "parse_origin"]

_SCHEMES: Final = frozenset({"http", "https"})
_DEFAULT_PORTS: Final = {"http": 80, "https": 443}
_MAX_ORIGIN: Final = 255


class BackchannelError(ValueError):
    """An origin of the mapping is malformed."""


def parse_origin(value: str, *, name: str = "origin") -> str:
    """``scheme://host[:port]`` in canonical form; raises :class:`BackchannelError`.

    No path, query, fragment or credentials: the mapping replaces origins only.
    Default ports are dropped so that ``https://a:443`` and ``https://a`` are
    the same origin.
    """
    if not value or len(value) > _MAX_ORIGIN:
        raise BackchannelError(f"{name} must be an origin such as https://keycloak:8443")
    try:
        parts = urlsplit(value.strip())
        port = parts.port
    except ValueError as exc:
        raise BackchannelError(f"{name} has an invalid port") from exc
    host = (parts.hostname or "").lower()
    if parts.scheme not in _SCHEMES or not host:
        raise BackchannelError(f"{name} must be an http or https origin")
    if parts.username or parts.password:
        raise BackchannelError(f"{name} must not carry credentials")
    if parts.path not in {"", "/"} or parts.query or parts.fragment:
        raise BackchannelError(f"{name} must be an origin without path, query or fragment")
    if ":" in host:
        host = f"[{host}]"
    if port is not None and port != _DEFAULT_PORTS[parts.scheme]:
        host = f"{host}:{port}"
    return f"{parts.scheme}://{host}"


def _origin_of(url: str) -> str | None:
    try:
        parts = urlsplit(url)
        return parse_origin(urlunsplit((parts.scheme, parts.netloc, "", "", "")))
    except (BackchannelError, ValueError):
        return None


@dataclass(frozen=True, slots=True)
class Backchannel:
    """Calls to ``public`` go to ``internal`` (both canonical origins)."""

    public: str
    internal: str

    @classmethod
    def of(cls, public_url: str, internal_origin: str) -> Backchannel:
        """Mapping from the origin of ``public_url`` to ``internal_origin``."""
        public = _origin_of(public_url)
        if public is None:
            raise BackchannelError("the public URL has no valid origin")
        return cls(public, parse_origin(internal_origin, name="internal origin"))

    def route(self, url: str) -> str | None:
        """``url`` on the internal origin, or ``None`` when it is not on the public one."""
        if _origin_of(url) != self.public:
            return None
        parts = urlsplit(url)
        internal = urlsplit(self.internal)
        return urlunsplit(
            (internal.scheme, internal.netloc, parts.path, parts.query, parts.fragment)
        )
