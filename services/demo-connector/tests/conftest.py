"""Fixtures: an ES256 key pair, a JWKS served by a mock transport, token minting
and MCP clients talking to the HTTP app in-process."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

import httpx
import httpx2
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from jwt.algorithms import ECAlgorithm
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from starlette.applications import Starlette

from papaia_studio_demo_connector.config import Settings
from papaia_studio_demo_connector.server import build_app, build_server

ISSUER = "https://tools.example.com/gw"
JWKS_URL = "https://gateway.internal/.well-known/jwks.json"
KID = "sts-2026-11"


class KeyPair:
    """Signing key plus its public JWK."""

    def __init__(self, kid: str) -> None:
        self.kid = kid
        self.private = ec.generate_private_key(ec.SECP256R1())
        jwk = json.loads(ECAlgorithm.to_jwk(self.private.public_key()))
        jwk.update({"kid": kid, "use": "sig", "alg": "ES256"})
        self.jwk: dict[str, Any] = jwk


@pytest.fixture(scope="session")
def key() -> KeyPair:
    return KeyPair(KID)


@pytest.fixture
def jwks_doc(key: KeyPair) -> dict[str, Any]:
    return {"keys": [key.jwk]}


@pytest.fixture
def jwks_requests() -> list[httpx.Request]:
    return []


@pytest.fixture
def jwks_client(jwks_doc: dict[str, Any], jwks_requests: list[httpx.Request]) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        jwks_requests.append(request)
        return httpx.Response(200, json=jwks_doc)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


Mint = Callable[..., str]


@pytest.fixture
def mint(key: KeyPair) -> Mint:
    """Mint a gateway-style STS token; keyword arguments override claims."""

    def _mint(
        *,
        scopes: list[str] | None = None,
        signer: KeyPair | None = None,
        headers: dict[str, Any] | None = None,
        drop: tuple[str, ...] = (),
        **overrides: Any,
    ) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": ISSUER,
            "aud": "demo",
            "sub": "user-123",
            "act": {"sub": "app:purchase-requests@7"},
            "ty_app": "purchase-requests",
            "ty_ver": "7",
            "ty_scope": " ".join(scopes or []),
            "iat": now,
            "exp": now + 120,
        }
        claims.update(overrides)
        for name in drop:
            claims.pop(name, None)
        used = signer or key
        header = {"kid": used.kid}
        header.update(headers or {})
        if header.get("kid") is None:
            header.pop("kid")  # ``{"kid": None}`` means "no key id"
        return jwt.encode(claims, used.private, algorithm="ES256", headers=header)

    return _mint


@pytest.fixture
def sts_settings() -> Settings:
    return Settings.from_env(
        {
            "PAPAIA_STUDIO_GATEWAY_ISSUER": ISSUER,
            "PAPAIA_STUDIO_GATEWAY_JWKS_URL": JWKS_URL,
            "PAPAIA_STUDIO_DEMO_PUBLIC_URL": "https://demo.internal/mcp",
        }
    )


@pytest.fixture
def make_app(sts_settings: Settings, jwks_client: httpx.AsyncClient) -> Callable[[], Starlette]:
    """A fresh app per use: the SDK's session manager can only be started once."""

    def _make() -> Starlette:
        return build_app(sts_settings, build_server(sts_settings, http_client=jwks_client))

    return _make


Connect = Callable[[str | None], Any]


@pytest.fixture
def open_http(make_app: Callable[[], Starlette]) -> Callable[[], Any]:
    """``async with open_http() as client`` gives a raw HTTP client on a running app.

    Lifespan and client are entered inside the test's own task, which anyio's
    cancel scopes require.
    """

    @asynccontextmanager
    async def _open() -> AsyncIterator[httpx2.AsyncClient]:
        app = make_app()
        async with (
            app.router.lifespan_context(app),
            httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app), base_url="http://demo.internal"
            ) as client,
        ):
            yield client

    return _open


@pytest.fixture
def connect(open_http: Callable[[], Any]) -> Connect:
    """``async with connect(token) as session`` opens an initialised MCP session."""

    @asynccontextmanager
    async def _connect(token: str | None) -> AsyncIterator[ClientSession]:
        async with open_http() as http:
            if token:
                http.headers["Authorization"] = f"Bearer {token}"
            async with (
                streamable_http_client("http://demo.internal/mcp", http_client=http) as streams,
                ClientSession(streams[0], streams[1]) as session,
            ):
                await session.initialize()
                yield session

    return _connect
