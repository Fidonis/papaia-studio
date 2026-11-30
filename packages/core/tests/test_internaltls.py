"""Client identity on internal TLS listeners (ADR-0073).

The handshake itself (certificates, TLS 1.3, a foreign CA) is exercised in
``services/control-plane/tests/test_internal_tls.py``, where a certificate
library is available.
"""

from __future__ import annotations

from collections.abc import MutableMapping
from typing import Any

import pytest

from papaia_studio_core.internaltls import (
    CLIENT_IDENTITY_HEADER,
    client_identity_protocol,
    peer_common_name,
    server_tls_options,
    with_client_identity,
)

HEADER = CLIENT_IDENTITY_HEADER.encode()


class _SslObject:
    def __init__(self, cert: dict[str, Any] | None) -> None:
        self._cert = cert

    def getpeercert(self) -> dict[str, Any] | None:
        return self._cert


class _Transport:
    def __init__(self, ssl_object: _SslObject | None) -> None:
        self._ssl_object = ssl_object

    def get_extra_info(self, name: str) -> Any:
        return self._ssl_object if name == "ssl_object" else None


def test_peer_common_name() -> None:
    subject = {
        "subject": ((("organizationName", "x"),), (("commonName", "papaia-studio-gateway"),))
    }
    assert peer_common_name(_Transport(_SslObject(subject))) == "papaia-studio-gateway"  # type: ignore[arg-type]
    assert peer_common_name(_Transport(_SslObject({}))) is None  # type: ignore[arg-type]
    assert peer_common_name(_Transport(None)) is None  # type: ignore[arg-type]
    no_cn = {"subject": ((("organizationName", "x"),),)}
    assert peer_common_name(_Transport(_SslObject(no_cn))) is None  # type: ignore[arg-type]


@pytest.mark.parametrize("identity", [None, "papaia-studio-app-host"])
async def test_forged_identity_headers_are_replaced(identity: str | None) -> None:
    seen: list[list[tuple[bytes, bytes]]] = []

    async def app(scope: MutableMapping[str, Any], receive: Any, send: Any) -> None:
        del receive, send
        seen.append(list(scope.get("headers", [])))

    wrapped = with_client_identity(app, identity)
    forged = [(HEADER, b"papaia-studio-gateway"), (b"X-Papaia-Studio-Client-Identity", b"x")]
    await wrapped({"type": "http", "headers": [(b"accept", b"*/*"), *forged]}, None, None)  # type: ignore[arg-type]
    await wrapped({"type": "lifespan"}, None, None)  # type: ignore[arg-type]
    expected = [(b"accept", b"*/*")]
    if identity:
        expected.append((HEADER, identity.encode()))
    assert seen[0] == expected
    assert seen[1] == []


def test_listener_options_name_the_protocol_only_with_a_ca(tmp_path: Any) -> None:
    protocol = client_identity_protocol()
    assert protocol.__name__ == "ClientIdentityProtocol"
    with pytest.raises(FileNotFoundError):
        server_tls_options(tmp_path / "missing.crt", tmp_path / "missing.key")
