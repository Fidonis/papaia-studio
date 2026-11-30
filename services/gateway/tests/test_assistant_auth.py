"""Token and context checks of the channel ``assistant`` (ADR-0072)."""

from __future__ import annotations

import time
from typing import Any

import httpx
import jwt
import pytest
from assistant_keys import AUDIENCE, CONTEXT_ISSUER, ISSUER, AssistKeys
from cryptography.hazmat.primitives.asymmetric import ec

from papaia_studio_gateway.assistant_auth import (
    AssistantAuth,
    AssistantAuthError,
    JwksSource,
    MemoryJtiStore,
    token_hash,
)
from papaia_studio_gateway.claims import ClaimMapping


@pytest.fixture(scope="module")
def keys() -> AssistKeys:
    return AssistKeys()


def _auth(keys: AssistKeys, **overrides: Any) -> AssistantAuth:
    values: dict[str, Any] = {
        "issuer": ISSUER,
        "audience": AUDIENCE,
        "parties": frozenset({"assist-gate"}),
        "token_keys": JwksSource(None, document=keys.idp_jwks()),
        "context_issuer": CONTEXT_ISSUER,
        "context_keys": JwksSource(None, document=keys.ctx_jwks()),
        "claims": ClaimMapping(department="department", person_id="person_id"),
        "jti_store": MemoryJtiStore(),
    }
    values.update(overrides)
    return AssistantAuth(**values)


async def _refused(auth: AssistantAuth, bearer: str | None, context: str | None) -> str:
    with pytest.raises(AssistantAuthError) as caught:
        await auth.authenticate(None if bearer is None else f"Bearer {bearer}", context)
    return caught.value.code


async def test_a_valid_call_names_person_assistant_and_room(keys: AssistKeys) -> None:
    bearer = keys.token(person_id="p-17")
    caller = await _auth(keys).authenticate(f"Bearer {bearer}", keys.context(bearer))
    assert caller.identity.sub == "u-alice"
    assert caller.identity.person_id == "p-17"
    assert caller.identity.attributes["department"] == "north"
    assert caller.assistant == "assist:team-helper"
    assert caller.room == "direct"


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"aud": "papaia-studio-api"}, "token_audience"),
        ({"aud": [AUDIENCE, "account"]}, "token_audience"),
        ({"azp": "other-client"}, "token_party"),
        ({"iss": "https://evil.example.com"}, "token_issuer"),
        ({"client_id": "assist-gate"}, "service_token"),
        ({"client_id": "assist-gate", "person_id": "p-1"}, "service_token"),
        ({"exp": int(time.time()) + 3600}, "token_lifetime"),
        ({"iat": int(time.time()) - 900, "exp": int(time.time()) - 600}, "token_expired"),
    ],
)
async def test_tokens_outside_the_contract_are_refused(
    keys: AssistKeys, overrides: dict[str, Any], code: str
) -> None:
    bearer = keys.token(**overrides)
    assert await _refused(_auth(keys), bearer, keys.context(bearer)) == code


async def test_a_token_signed_by_another_key_is_refused(keys: AssistKeys) -> None:
    other = AssistKeys()
    bearer = other.token()
    assert await _refused(_auth(keys), bearer, keys.context(bearer)) == "token_invalid"


async def test_a_symmetric_token_is_refused(keys: AssistKeys) -> None:
    bearer = jwt.encode(
        {"iss": ISSUER, "sub": "u-alice", "aud": AUDIENCE, "azp": "assist-gate"},
        "s" * 32,
        algorithm="HS256",
    )
    assert await _refused(_auth(keys), bearer, keys.context(bearer)) == "token_invalid"


async def test_a_missing_token_is_refused(keys: AssistKeys) -> None:
    assert await _refused(_auth(keys), None, None) == "token_missing"


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"aud": "papaia-studio-api"}, "context_audience"),
        ({"iss": "https://evil.example.com"}, "context_issuer"),
        ({"ty_tok": token_hash("another token")}, "context_binding"),
        ({"sub": "u-mallory"}, "context_subject"),
        ({"act": {"sub": "service:x"}}, "context_actor"),
        ({"act": None}, "context_actor"),
        ({"ty_room": "channel"}, "context_invalid"),
        ({"exp": int(time.time()) + 600}, "context_lifetime"),
        ({"iat": int(time.time()) - 200, "exp": int(time.time()) - 150}, "context_expired"),
        ({"jti": None}, "context_invalid"),
    ],
)
async def test_contexts_outside_the_contract_are_refused(
    keys: AssistKeys, overrides: dict[str, Any], code: str
) -> None:
    bearer = keys.token()
    assert await _refused(_auth(keys), bearer, keys.context(bearer, **overrides)) == code


async def test_a_missing_or_forged_context_is_refused(keys: AssistKeys) -> None:
    bearer = keys.token()
    auth = _auth(keys)
    assert await _refused(auth, bearer, None) == "context_missing"
    assert await _refused(auth, bearer, "a.b") == "context_invalid"
    forged = keys.context(bearer, key=ec.generate_private_key(ec.SECP256R1()))
    assert await _refused(auth, bearer, forged) == "context_signature"
    tampered = keys.context(bearer)
    head, _, sig = tampered.split(".")
    other = keys.context(bearer, ty_room="direct", sub="u-alice").split(".")[1]
    assert await _refused(auth, bearer, f"{head}.{other}.{sig}") == "context_signature"


async def test_a_context_with_another_algorithm_or_type_is_refused(keys: AssistKeys) -> None:
    bearer = keys.token()
    hs = jwt.encode(
        {"aud": AUDIENCE}, "s" * 32, algorithm="HS256", headers={"typ": "papaia-assist-context+jwt"}
    )
    assert await _refused(_auth(keys), bearer, hs) == "context_invalid"
    plain = jwt.encode({"aud": AUDIENCE}, keys.ctx, algorithm="ES256", headers={"kid": "ctx-1"})
    assert await _refused(_auth(keys), bearer, plain) == "context_invalid"


async def test_a_context_is_used_once(keys: AssistKeys) -> None:
    auth = _auth(keys)
    bearer = keys.token()
    context = keys.context(bearer)
    await auth.authenticate(f"Bearer {bearer}", context)
    assert await _refused(auth, bearer, context) == "context_replay"


async def test_a_missing_room_counts_as_a_group_room(keys: AssistKeys) -> None:
    bearer = keys.token()
    caller = await _auth(keys).authenticate(f"Bearer {bearer}", keys.context(bearer, ty_room=None))
    assert caller.room == "group"


async def test_keys_come_from_the_jwks_url(keys: AssistKeys) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json={"jwks_uri": "https://idp.example.com/certs"})
        return httpx.Response(200, json=keys.idp_jwks())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        auth = _auth(keys, token_keys=JwksSource(http, discovery=ISSUER))
        bearer = keys.token()
        await auth.authenticate(f"Bearer {bearer}", keys.context(bearer))
        bearer = keys.token()
        await auth.authenticate(f"Bearer {bearer}", keys.context(bearer))
    assert calls == ["/realms/acme/.well-known/openid-configuration", "/certs"]


async def test_unreachable_keys_fail_closed(keys: AssistKeys) -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(500))
    ) as http:
        auth = _auth(keys, token_keys=JwksSource(http, url="https://idp.example.com/certs"))
        bearer = keys.token()
        with pytest.raises(AssistantAuthError) as caught:
            await auth.authenticate(f"Bearer {bearer}", keys.context(bearer))
    assert caught.value.code == "keys_unavailable"
    assert caught.value.status == 503


_BASE = {
    "PAPAIA_STUDIO_PUBLIC_URL": "https://tools.example.com",
    "PAPAIA_STUDIO_OIDC_ISSUER": ISSUER,
    "PAPAIA_STUDIO_OIDC_CLIENT_ID": "papaia-studio",
    "PAPAIA_STUDIO_CONTROL_PLANE_URL": "http://cp.internal",
    "PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY": "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8=",
    "PAPAIA_STUDIO_PSEUDONYM_KEY": "cHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHA=",
}


def test_the_channel_is_off_by_default() -> None:
    from papaia_studio_gateway.config import load_settings  # noqa: PLC0415

    settings = load_settings(_BASE)
    assert settings.assistant_enabled is False
    assert settings.assistant_audience == AUDIENCE
    assert settings.assistant_parties == frozenset({"assist-gate"})


def test_switching_it_on_needs_the_context_issuer_and_keys() -> None:
    from papaia_studio_gateway.config import ConfigError, load_settings  # noqa: PLC0415

    on = {**_BASE, "PAPAIA_STUDIO_ASSISTANT_ENABLED": "true"}
    with pytest.raises(ConfigError, match="assistant_context_issuer"):
        load_settings(on)
    with pytest.raises(ConfigError, match="exactly one"):
        load_settings({**on, "PAPAIA_STUDIO_ASSISTANT_CONTEXT_ISSUER": CONTEXT_ISSUER})
    settings = load_settings(
        {
            **on,
            "PAPAIA_STUDIO_ASSISTANT_CONTEXT_ISSUER": CONTEXT_ISSUER,
            "PAPAIA_STUDIO_ASSISTANT_CONTEXT_JWKS_URL": "https://assist.example.com/jwks",
        }
    )
    assert settings.assistant_enabled
