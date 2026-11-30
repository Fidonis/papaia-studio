"""Unit tests of the STS token verifier and JWKS cache."""

from __future__ import annotations

import json
import time
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from papaia_studio_demo_connector.auth import MAX_TOKEN_BYTES, JwksCache, StsTokenVerifier

ISSUER = "https://tools.example.com/gw"


def _verifier(client: httpx.AsyncClient, **kwargs: Any) -> StsTokenVerifier:
    return StsTokenVerifier(JwksCache(client, "https://gw/jwks", **kwargs), ISSUER, "demo")


async def test_valid_token(jwks_client: httpx.AsyncClient, mint: Any) -> None:
    token = await _verifier(jwks_client).verify_token(mint(scopes=["a", "b"]))
    assert token is not None
    assert token.scopes == ["a", "b"]
    assert token.subject == "user-123"
    assert token.client_id == "app:purchase-requests"
    assert token.resource == "demo"


async def test_single_element_audience_list(jwks_client: httpx.AsyncClient, mint: Any) -> None:
    assert await _verifier(jwks_client).verify_token(mint(aud=["demo"])) is not None


async def test_unbound_token_uses_gateway_client_id(
    jwks_client: httpx.AsyncClient, mint: Any
) -> None:
    token = await _verifier(jwks_client).verify_token(mint(drop=("ty_app",)))
    assert token is not None
    assert token.client_id == "gateway"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"aud": "other"},
        {"aud": ["demo", "other"]},
        {"aud": []},
        {"iss": "https://other"},
        {"exp": int(time.time()) - 60},
        {"iat": int(time.time()), "exp": int(time.time()) + 301},
        {"iat": int(time.time()) + 3600, "exp": int(time.time()) + 3700},
        {"sub": ""},
        {"sub": 42},
        {"ty_scope": ["a"]},
        {"drop": ("exp",)},
        {"drop": ("iat",)},
        {"drop": ("sub",)},
        {"drop": ("aud",)},
        {"headers": {"kid": "unknown"}},
        {"headers": {"kid": None}},
    ],
)
async def test_rejected_tokens(
    jwks_client: httpx.AsyncClient, mint: Any, kwargs: dict[str, Any]
) -> None:
    assert await _verifier(jwks_client).verify_token(mint(**kwargs)) is None


async def test_wrong_signing_key(jwks_client: httpx.AsyncClient, mint: Any, key: Any) -> None:
    other = type(key)(key.kid)  # same kid, different private key
    assert await _verifier(jwks_client).verify_token(mint(signer=other)) is None


async def test_algorithm_confusion_is_rejected(jwks_client: httpx.AsyncClient, key: Any) -> None:
    now = int(time.time())
    claims = {"iss": ISSUER, "aud": "demo", "sub": "u", "iat": now, "exp": now + 60}
    hs = jwt.encode(
        claims, "secret-secret-secret-secret-1234", algorithm="HS256", headers={"kid": key.kid}
    )
    unsigned = jwt.encode(claims, "", algorithm="none", headers={"kid": key.kid})
    verifier = _verifier(jwks_client)
    assert await verifier.verify_token(hs) is None
    assert await verifier.verify_token(unsigned) is None
    assert await verifier.verify_token("not-a-jwt") is None
    assert await verifier.verify_token("x" * (MAX_TOKEN_BYTES + 1)) is None


async def test_jwks_ignores_unsuitable_keys(key: Any, mint: Any) -> None:
    rsa_key = json.loads(RSAAlgorithm.to_jwk(rsa.generate_private_key(65537, 2048).public_key()))
    rsa_key["kid"] = "rsa"
    private_jwk = dict(key.jwk, kid="with-private", d="AAAA")
    enc_jwk = dict(key.jwk, kid="enc", use="enc")
    doc = {"keys": [rsa_key, private_jwk, enc_jwk, "junk", {"kty": "EC"}]}
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json=doc))
    )
    verifier = _verifier(client)
    for kid in ("rsa", "with-private", "enc"):
        assert await verifier.verify_token(mint(headers={"kid": kid})) is None


async def test_unknown_kid_refresh_is_rate_limited(
    jwks_client: httpx.AsyncClient, jwks_requests: list[Any], mint: Any
) -> None:
    now = [100.0]
    verifier = _verifier(jwks_client, clock=lambda: now[0])
    assert await verifier.verify_token(mint()) is not None
    assert len(jwks_requests) == 1
    for _ in range(5):
        await verifier.verify_token(mint(headers={"kid": "random"}))
    assert len(jwks_requests) == 1
    now[0] += 11
    await verifier.verify_token(mint(headers={"kid": "random"}))
    assert len(jwks_requests) == 2
    now[0] += 301
    assert await verifier.verify_token(mint()) is not None
    assert len(jwks_requests) == 3


async def test_jwks_outage_keeps_known_keys(key: Any, mint: Any) -> None:
    state = {"up": True}

    def handler(request: httpx.Request) -> httpx.Response:
        if not state["up"]:
            return httpx.Response(503)
        return httpx.Response(200, json={"keys": [key.jwk]})

    now = [0.0]
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    verifier = _verifier(client, clock=lambda: now[0])
    assert await verifier.verify_token(mint()) is not None
    state["up"] = False
    now[0] += 1000
    assert await verifier.verify_token(mint()) is not None


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, content=b"{"),
        httpx.Response(200, json={"keys": "x"}),
        httpx.Response(200, json=[]),
        httpx.Response(200, content=b"{}" + b" " * 70000),
    ],
)
async def test_broken_jwks_documents(response: httpx.Response, mint: Any) -> None:
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: response))
    assert await _verifier(client).verify_token(mint()) is None


async def test_a_context_assertion_is_not_a_bearer_token(
    jwks_client: httpx.AsyncClient, mint: Any
) -> None:
    """RT-05: the gateway's context assertion carries every claim of a tool token.

    Same key, issuer, audience, subject, ``act`` and ``ty_scope``; only the
    header ``typ`` and the ``ty_tok`` binding differ. Whoever sees the header
    must not be able to use it as a bearer token for 60 seconds.
    """
    verifier = _verifier(jwks_client)
    assertion = mint(
        scopes=["tool:records/list_records:read"],
        headers={"typ": "papaia-studio-context+jwt"},
        ty_tok="x" * 43,
    )
    assert await verifier.verify_token(assertion) is None
    retyped = mint(scopes=["tool:records/list_records:read"], headers={"typ": "at+jwt"})
    assert await verifier.verify_token(retyped) is None
    bound = mint(scopes=["tool:records/list_records:read"], ty_tok="x" * 43)
    assert await verifier.verify_token(bound) is None
