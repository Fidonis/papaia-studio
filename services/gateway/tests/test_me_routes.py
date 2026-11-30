"""``/api/v1/me/section``: the module API for the personal area (S-23, D-08, PLT-57-A3).

The gateway accepts only person tokens of the personal area for Studio's own
audience ``papaia-studio-me`` and forwards them to the control plane with a
principal assertion of the channel ``me``; every answer is ``no-store`` and
every error is a contract error.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from assistant_keys import ISSUER, AssistKeys
from gateway_testkit import FakeControlPlane, Harness, build_harness

from papaia_studio_gateway.assistant_auth import JwksSource
from papaia_studio_gateway.claims import ClaimMapping
from papaia_studio_gateway.me_auth import MeAuth
from papaia_studio_gateway.routes_me import MeSettings, MeSurface

BASE = "/api/v1/me/section"
AUDIENCE = "papaia-studio-me"


@dataclass
class MeControlPlane(FakeControlPlane):
    """Answers the section with a configurable reply and records what arrived."""

    me_requests: list[httpx.Request] = field(default_factory=list)
    me_reply: httpx.Response | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith(BASE):
            self.me_requests.append(request)
            if self.me_reply is not None:
                return self.me_reply
            return httpx.Response(
                200,
                json={"contract": 2, "module": "papaia-studio", "groups": {}},
                headers={"ETag": '"apps-1"', "Set-Cookie": "evil=1", "X-Internal": "x"},
            )
        return super().handler(request)


@pytest.fixture(scope="module")
def keys() -> AssistKeys:
    return AssistKeys()


@pytest.fixture
def control_plane() -> MeControlPlane:
    return MeControlPlane()


def surface(keys: AssistKeys, rate: int = 60) -> MeSurface:
    return MeSurface(
        MeAuth(
            issuer=ISSUER,
            audience=AUDIENCE,
            parties=frozenset({"papaia-me"}),
            token_keys=JwksSource(None, document=keys.idp_jwks()),
            claims=ClaimMapping(),
        ),
        MeSettings(rate_per_minute=rate),
    )


@pytest.fixture
async def harness(control_plane: MeControlPlane, keys: AssistKeys) -> AsyncIterator[Harness]:
    h = build_harness(control_plane)
    h.gateway.me = surface(keys)
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


def bearer(keys: AssistKeys, **overrides: Any) -> dict[str, str]:
    claims: dict[str, Any] = {
        "aud": AUDIENCE,
        "azp": "papaia-me",
        "auth_time": int(time.time()) - 30,
        "groups": None,
        "department": None,
        **overrides,
    }
    return {"Authorization": f"Bearer {keys.token(**claims)}"}


def contract_error(response: httpx.Response, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.headers["cache-control"] == "no-store"
    body: dict[str, Any] = response.json()
    assert body["status"] == status and body["code"] == code
    assert set(body) <= {"status", "code", "detail", "etag", "max_age", "errors", "correlation_id"}
    return body


async def test_the_section_is_absent_while_switched_off(control_plane: MeControlPlane) -> None:
    h = build_harness(control_plane)
    try:
        response = await h.client.get(BASE)
        assert response.status_code == 404  # noqa: PLR2004
        assert control_plane.me_requests == []
    finally:
        await h.client.aclose()


async def test_a_read_without_a_token_is_unauthorized(
    harness: Harness, control_plane: MeControlPlane
) -> None:
    response = await harness.client.get(BASE)
    contract_error(response, 401, "unauthorized")
    assert response.headers["www-authenticate"].startswith("Bearer")
    assert control_plane.me_requests == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"aud": "papaia-studio-assist"},
        {"aud": ["papaia-studio-me", "papaia-studio"]},
        {"aud": "papaia-studio"},
        {"iss": "https://idp.example.com/realms/other"},
        {"exp": int(time.time()) + 3600},
        {"exp": int(time.time()) - 60, "iat": int(time.time()) - 200},
        {"sub": None},
    ],
    ids=[
        "other-audience",
        "two-audiences",
        "studio-audience",
        "issuer",
        "lifetime",
        "expired",
        "no-sub",
    ],
)
async def test_tokens_not_for_the_section_are_unauthorized(
    harness: Harness, control_plane: MeControlPlane, keys: AssistKeys, overrides: dict[str, Any]
) -> None:
    """PLT-57-A3: a person token of a wrong audience is refused."""
    response = await harness.client.get(BASE, headers=bearer(keys, **overrides))
    contract_error(response, 401, "unauthorized")
    assert control_plane.me_requests == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"client_id": "papaia-me"},
        {"preferred_username": "service-account-papaia-me"},
        {"azp": "papaia-studio-gateway"},
        {"azp": None},
        {"azp": ["papaia-me"]},
        {"azp": {"client": "papaia-me"}},
    ],
    ids=[
        "client-id",
        "service-account-name",
        "other-party",
        "no-party",
        "list-party",
        "object-party",
    ],
)
async def test_service_accounts_and_other_clients_are_forbidden(
    harness: Harness, control_plane: MeControlPlane, keys: AssistKeys, overrides: dict[str, Any]
) -> None:
    """PLT-57-A3: a service account's token is refused; only the personal area may call."""
    response = await harness.client.get(BASE, headers=bearer(keys, **overrides))
    contract_error(response, 403, "forbidden")
    assert control_plane.me_requests == []


async def test_a_signature_of_another_key_is_unauthorized(
    harness: Harness, keys: AssistKeys
) -> None:
    other = AssistKeys()
    token = other.token(aud=AUDIENCE, azp="papaia-me")
    response = await harness.client.get(BASE, headers={"Authorization": f"Bearer {token}"})
    contract_error(response, 401, "unauthorized")


async def test_a_write_is_forwarded_with_the_channel_me(
    harness: Harness, control_plane: MeControlPlane, keys: AssistKeys
) -> None:
    signed_in = int(time.time()) - 42
    response = await harness.client.put(
        f"{BASE}/apps",
        headers={
            **bearer(keys, auth_time=signed_in),
            "If-Match": '"apps-0"',
            "Idempotency-Key": "5b0c2f3e-8a41-4c7e-9a8f-0d6e1b2c3a4f",
            "X-Papaia-Correlation-Id": "c0a8-4e2f-91",
            "Content-Type": "application/json",
            "Cookie": "papaia_studio_session=x",
        },
        content=b'{"remember_recent": false}',
    )
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["etag"] == '"apps-1"'
    assert "set-cookie" not in response.headers and "x-internal" not in response.headers
    (sent,) = control_plane.me_requests
    assert sent.method == "PUT" and sent.url.path == f"{BASE}/apps"
    assert sent.content == b'{"remember_recent": false}'
    assert sent.headers["if-match"] == '"apps-0"'
    assert sent.headers["idempotency-key"] == "5b0c2f3e-8a41-4c7e-9a8f-0d6e1b2c3a4f"
    assert sent.headers["x-papaia-correlation-id"] == "c0a8-4e2f-91"
    assert "authorization" not in sent.headers and "cookie" not in sent.headers
    assertion = harness.tokens.verify(
        sent.headers["x-papaia-studio-principal"], audience="control-plane"
    )
    assert assertion["sub"] == "u-alice" and assertion["ty_channel"] == "me"
    assert assertion["auth_time"] == signed_in


async def test_a_token_without_sign_in_time_is_forwarded_without_one(
    harness: Harness, control_plane: MeControlPlane, keys: AssistKeys
) -> None:
    """The control plane then answers step_up_required wherever a fresh sign-in is needed."""
    response = await harness.client.get(BASE, headers=bearer(keys, auth_time=None))
    assert response.status_code == 200, response.text
    (sent,) = control_plane.me_requests
    assertion = harness.tokens.verify(
        sent.headers["x-papaia-studio-principal"], audience="control-plane"
    )
    assert "auth_time" not in assertion


async def test_a_correlation_id_is_made_when_none_or_an_invalid_one_arrives(
    harness: Harness, control_plane: MeControlPlane, keys: AssistKeys
) -> None:
    await harness.client.get(BASE, headers=bearer(keys))
    await harness.client.get(
        BASE, headers={**bearer(keys), "X-Papaia-Correlation-Id": "bad id\twith tab"}
    )
    made = [r.headers["x-papaia-correlation-id"] for r in control_plane.me_requests]
    assert len(made) == 2 and all(made) and made[0] != made[1]  # noqa: PLR2004
    assert "bad id" not in made[1]


async def test_errors_of_the_control_plane_become_contract_errors(
    harness: Harness, control_plane: MeControlPlane, keys: AssistKeys
) -> None:
    control_plane.me_reply = httpx.Response(
        403,
        json={
            "type": "urn:papaia-studio:problem:principal_deactivated",
            "title": "Forbidden",
            "status": 403,
            "code": "principal_deactivated",
            "message": "This account is deactivated.",
        },
        headers={"Content-Type": "application/problem+json"},
    )
    contract_error(await harness.client.get(BASE, headers=bearer(keys)), 403, "forbidden")
    control_plane.me_reply = httpx.Response(
        412,
        json={"status": 412, "code": "stale", "etag": '"apps-3"', "debug": "x"},
        headers={"Content-Type": "application/problem+json"},
    )
    stale = contract_error(await harness.client.get(BASE, headers=bearer(keys)), 412, "stale")
    assert stale == {"status": 412, "code": "stale", "etag": '"apps-3"'}
    control_plane.me_reply = httpx.Response(500, text="boom")
    failed = await harness.client.get(BASE, headers=bearer(keys))
    assert failed.status_code == 502  # noqa: PLR2004
    assert failed.headers["cache-control"] == "no-store"
    assert "boom" not in failed.text


@pytest.mark.parametrize(
    "path",
    [f"{BASE}/%2e%2e/admin", f"{BASE}/apps%2Fx", f"{BASE}/a/b/c/d/e/f"],
    ids=["dot-segment", "encoded-slash", "too-deep"],
)
async def test_paths_outside_the_section_never_leave_the_gateway(
    harness: Harness, control_plane: MeControlPlane, keys: AssistKeys, path: str
) -> None:
    response = await harness.client.get(path, headers=bearer(keys))
    contract_error(response, 404, "unknown_group")
    assert control_plane.me_requests == []


async def test_a_large_body_is_refused(
    harness: Harness, control_plane: MeControlPlane, keys: AssistKeys
) -> None:
    response = await harness.client.put(
        f"{BASE}/apps",
        headers={**bearer(keys), "Content-Type": "application/json"},
        content=json.dumps({"x": "y" * 70_000}).encode(),
    )
    contract_error(response, 400, "malformed_request")
    assert control_plane.me_requests == []


async def test_a_person_beyond_the_rate_is_slowed_down(
    control_plane: MeControlPlane, keys: AssistKeys
) -> None:
    h = build_harness(control_plane)
    h.gateway.me = surface(keys, rate=2)
    try:
        answers = [(await h.client.get(BASE, headers=bearer(keys))) for _ in range(3)]
        assert [a.status_code for a in answers[:2]] == [200, 200]
        contract_error(answers[2], 429, "rate_limited")
        assert int(answers[2].headers["retry-after"]) >= 1
    finally:
        await h.client.aclose()


async def test_the_person_is_always_the_tokens_subject(
    harness: Harness, control_plane: MeControlPlane, keys: AssistKeys
) -> None:
    """No other person can be named: the query never leaves the gateway."""
    response = await harness.client.get(f"{BASE}?sub=u-bob", headers=bearer(keys, sub="u-alice"))
    assert response.status_code == 200, response.text
    (sent,) = control_plane.me_requests
    assert sent.url.query == b""
    assertion = harness.tokens.verify(
        sent.headers["x-papaia-studio-principal"], audience="control-plane"
    )
    assert assertion["sub"] == "u-alice"
