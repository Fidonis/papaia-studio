"""TLS on the internal listeners of the services (ADR-0073).

The certificates come from the suite PKI (``docs/contracts/platform-pki.md``):
a server certificate and key per service and the CA bundle that verifies
client certificates. A listener started with :func:`server_tls_options`
speaks TLS 1.3 only.

With a CA bundle the listener asks every client for a certificate but does
not insist (``CERT_OPTIONAL``): a client without one is served as an
anonymous caller, a client with one that does not chain to the bundle fails
the handshake. The verified certificate's subject common name reaches the
application as the request header :data:`CLIENT_IDENTITY_HEADER`. Any header
of that name sent by the client is removed first, on every request, so the
application can trust it exactly when the listener runs with a CA bundle.
"""

from __future__ import annotations

import asyncio
import ssl
from collections.abc import Awaitable, Callable, MutableMapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import uvicorn

__all__ = [
    "CLIENT_IDENTITY_HEADER",
    "client_identity_protocol",
    "peer_common_name",
    "server_tls_options",
    "with_client_identity",
]

#: Header that carries the subject CN of the verified client certificate.
CLIENT_IDENTITY_HEADER = "x-papaia-studio-client-identity"
_HEADER = CLIENT_IDENTITY_HEADER.encode("ascii")

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]
Asgi = Callable[[Scope, Receive, Send], Awaitable[None]]


def server_context(
    cert_file: str | Path, key_file: str | Path, ca_file: str | Path | None = None
) -> ssl.SSLContext:
    """Server context: TLS 1.3, the service certificate, optional client verification."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(str(cert_file), str(key_file))
    if ca_file is not None:
        context.load_verify_locations(cafile=str(ca_file))
        context.verify_mode = ssl.CERT_OPTIONAL
    return context


def server_tls_options(
    cert_file: str | Path, key_file: str | Path, ca_file: str | Path | None = None
) -> dict[str, Any]:
    """uvicorn options for a TLS listener; with ``ca_file`` it verifies client certificates.

    The files are read once when the listener starts: a renewed certificate
    takes effect with the next start of the service (the PKI contract's
    rotation signal is a restart).
    """
    context = server_context(cert_file, key_file, ca_file)

    def factory(config: uvicorn.Config, default: Callable[[], ssl.SSLContext]) -> ssl.SSLContext:  # noqa: ARG001
        return context

    options: dict[str, Any] = {"ssl_context_factory": factory}
    if ca_file is not None:
        options["http"] = client_identity_protocol()
    return options


def peer_common_name(transport: asyncio.BaseTransport) -> str | None:
    """Subject CN of the client certificate verified on ``transport``, if any."""
    ssl_object = transport.get_extra_info("ssl_object")
    if ssl_object is None:
        return None
    certificate = ssl_object.getpeercert()
    if not certificate:
        return None
    for rdn in certificate.get("subject", ()):
        for key, value in rdn:
            if key == "commonName" and value:
                return str(value)
    return None


def with_client_identity(app: Asgi, identity: str | None) -> Asgi:
    """``app`` with the identity header replaced by ``identity`` (removed when ``None``)."""

    async def wrapped(scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") in {"http", "websocket"}:
            headers = [(k, v) for k, v in scope.get("headers", []) if k.lower() != _HEADER]
            if identity:
                headers.append((_HEADER, identity.encode("utf-8")))
            scope = {**scope, "headers": headers}
        await app(scope, receive, send)

    return wrapped


def client_identity_protocol() -> type[asyncio.Protocol]:
    """HTTP/1.1 protocol that hands each request the connection's client identity."""
    from uvicorn.protocols.http.h11_impl import H11Protocol  # noqa: PLC0415 - lazy, see serving

    class ClientIdentityProtocol(H11Protocol):
        """Sets :data:`CLIENT_IDENTITY_HEADER` from the TLS session of the connection."""

        def connection_made(self, transport: asyncio.Transport) -> None:  # type: ignore[override]
            super().connection_made(transport)
            self.app = with_client_identity(self.app, peer_common_name(transport))

    return ClientIdentityProtocol
