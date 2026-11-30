"""Build right for handovers and ``POST /api/v1/build-requests`` (S-15 Nr. 2, RE-77, UXA-S04).

A person without build right is refused with ``403 STUDIO-BUILD-001`` before
anything is created, at the handover and at its landing page. "Baurecht
anfragen" is accepted only with a person token of Data's interface client
(``papaia-data-ui``) for Studio's audience, or from the console's own session.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from assistant_keys import ISSUER, AssistKeys
from gateway_testkit import PUBLIC_URL, Harness, build_harness
from issuer_double import GATEWAY_CLIENT, claims_of
from test_data_handover import (
    AUDIENCE,
    DATA,
    HANDOVER,
    TOKEN_ENDPOINT,
    HandoverControlPlane,
    bearer,
    handover_object,
    received,
)

from papaia_studio_gateway.assistant_auth import JwksSource
from papaia_studio_gateway.claims import ClaimMapping
from papaia_studio_gateway.controlplane import TokenExchangeConfig
from papaia_studio_gateway.routes_handover import DataHandover, HandoverAuth, way_back
from papaia_studio_gateway.web import CSRF_HEADER

BUILD_REQUESTS = "/api/v1/build-requests"
DATA_CONSOLE = "https://data.example.com"


@dataclass
class BuildRightControlPlane(HandoverControlPlane):
    """The handover fake plus the build right and build requests of the real control plane."""

    #: Persons without build right: handover routes answer ``403 STUDIO-BUILD-001``.
    without_right: set[str] = field(default_factory=set)
    requests: dict[str, int] = field(default_factory=dict)
    request_calls: list[dict[str, Any] | None] = field(default_factory=list)
    #: Answer build requests with 500 (a failing control plane).
    fail_requests: bool = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        principal = request.headers.get("x-papaia-studio-principal", "")
        sub = claims_of(principal)["sub"] if principal else ""
        if path == "/internal/v1/build-requests":
            if self.fail_requests:
                return httpx.Response(500, json={"title": "failed"})
            body = json.loads(request.content) if request.content else None
            self.request_calls.append(body)
            if sub not in self.without_right:
                return httpx.Response(202, json={"state": "not_needed"})
            self.requests[sub] = 1
            return httpx.Response(202, json={"state": "requested"})
        if path.startswith("/internal/v1/handovers") and sub in self.without_right:
            self.handover_calls.append((request.method, path, None))
            return httpx.Response(
                403,
                json={
                    "status": 403,
                    "code": "STUDIO-BUILD-001",
                    "error": "forbidden_or_not_found",
                },
            )
        return super().handler(request)


@pytest.fixture
def control_plane() -> BuildRightControlPlane:
    return BuildRightControlPlane()


@pytest.fixture(scope="module")
def keys() -> AssistKeys:
    return AssistKeys()


@pytest.fixture
async def harness(
    control_plane: BuildRightControlPlane, keys: AssistKeys
) -> AsyncIterator[Harness]:
    h = build_harness(control_plane)
    h.gateway.rpc._secrets = type(h.gateway.rpc._secrets)(  # noqa: SLF001
        {"PAPAIA_STUDIO_SECRET_DATA": "s"}
    )
    h.gateway.data_handover = DataHandover(
        auth=HandoverAuth(
            issuer=ISSUER,
            audience=AUDIENCE,
            parties=frozenset({"papaia-data-ui"}),
            token_keys=JwksSource(None, document=keys.idp_jwks()),
            claims=ClaimMapping(),
        ),
        data_url=DATA,
        exchange=TokenExchangeConfig.model_validate(
            {
                "kind": "rfc8693",
                "token_endpoint": TOKEN_ENDPOINT,
                "client_id": GATEWAY_CLIENT,
                "client_secret_ref": "env:PAPAIA_STUDIO_SECRET_DATA",
                "audience": "papaia-data",
            }
        ),
        console_url=DATA_CONSOLE,
    )
    await h.gateway.state.poll_once()
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


async def ask(h: Harness, keys: AssistKeys, body: Any = None, **claims: Any) -> httpx.Response:
    if body is None:
        return await h.client.post(BUILD_REQUESTS, headers=bearer(keys, **claims))
    return await h.client.post(BUILD_REQUESTS, json=body, headers=bearer(keys, **claims))


# -- handover without build right ------------------------------------------------------------


async def test_a_handover_without_build_right_is_refused_before_anything_exists(
    harness: Harness, keys: AssistKeys, control_plane: BuildRightControlPlane
) -> None:
    control_plane.without_right.add("u-anna")
    response = await harness.client.post(
        HANDOVER, json=handover_object(), headers=bearer(keys, sub="u-anna")
    )
    assert response.status_code == 403
    body = response.json()
    assert (body["code"], body["error"]) == ("STUDIO-BUILD-001", "forbidden_or_not_found")
    assert "draft_url" not in body
    assert control_plane.handovers == {}
    assert harness.sink.events("data_handover_refused")


async def test_the_landing_page_shows_the_refusal_with_the_way_back(
    harness: Harness, keys: AssistKeys, control_plane: BuildRightControlPlane
) -> None:
    handover_id = await received(harness, keys, sub="u-alice")
    control_plane.without_right.add("u-alice")
    await harness.login()
    response = await harness.client.post(
        f"/gw/v1/handovers/{handover_id}:open",
        params={"from": "data:analysis:nach-region~3"},
        headers={"Origin": PUBLIC_URL, CSRF_HEADER: harness.csrf},
    )
    assert response.status_code == 403
    body = response.json()
    assert body["code"] == "STUDIO-BUILD-001"
    assert body["return_url"] == f"{DATA_CONSOLE}/analyses/nach-region/versions/3"
    assert "screens" not in body
    assert control_plane.handovers[handover_id]["state"] == "received"


@pytest.mark.parametrize(
    "reference",
    ["", "data:analysis:nach-region", "data:dataset:x~1", "data:analysis:a/b~1", "javascript:1"],
)
async def test_a_foreign_from_gives_no_way_back(
    harness: Harness,
    keys: AssistKeys,
    control_plane: BuildRightControlPlane,
    reference: str,
) -> None:
    handover_id = await received(harness, keys, sub="u-alice")
    control_plane.without_right.add("u-alice")
    await harness.login()
    response = await harness.client.post(
        f"/gw/v1/handovers/{handover_id}:open",
        params={"from": reference},
        headers={"Origin": PUBLIC_URL, CSRF_HEADER: harness.csrf},
    )
    assert response.status_code == 403
    assert response.json()["code"] == "STUDIO-BUILD-001"
    assert "return_url" not in response.json()


# -- POST /api/v1/build-requests ------------------------------------------------------------


async def test_a_build_request_is_filed_for_the_person(
    harness: Harness, keys: AssistKeys, control_plane: BuildRightControlPlane
) -> None:
    control_plane.without_right.add("u-anna")
    first = await ask(harness, keys, sub="u-anna")
    assert first.status_code == 202, first.text
    assert first.json() == {"state": "requested"}
    again = await ask(harness, keys, {}, sub="u-anna")
    assert again.status_code == 202
    assert control_plane.requests == {"u-anna": 1}
    assert control_plane.request_calls == [{}, {}]
    assert first.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    ("claims", "status", "code"),
    [
        ({"azp": "papaia-data"}, 403, "token_party"),
        ({"azp": "flow-console"}, 403, "token_party"),
        ({"client_id": "papaia-data"}, 403, "service_token"),
        ({"aud": "papaia-data"}, 401, "token_audience"),
    ],
    ids=["data-backend", "other-client", "service-identity", "foreign-audience"],
)
async def test_only_data_interface_may_request(
    harness: Harness,
    keys: AssistKeys,
    control_plane: BuildRightControlPlane,
    *,
    claims: dict[str, Any],
    status: int,
    code: str,
) -> None:
    response = await ask(harness, keys, sub="u-anna", **claims)
    assert response.status_code == status
    assert response.json()["code"] == code
    assert control_plane.request_calls == []


async def test_a_build_request_needs_a_token_and_an_empty_body(
    harness: Harness, keys: AssistKeys, control_plane: BuildRightControlPlane
) -> None:
    missing = await harness.client.post(BUILD_REQUESTS)
    assert missing.status_code == 401
    extra = await ask(harness, keys, {"sub": "u-other"}, sub="u-anna")
    assert extra.status_code == 422
    assert extra.json()["code"] == "invalid_input"
    broken = await harness.client.post(
        BUILD_REQUESTS,
        content=b"{",
        headers={**bearer(keys, sub="u-anna"), "Content-Type": "application/json"},
    )
    assert broken.status_code == 422
    assert control_plane.request_calls == []


async def test_build_requests_are_off_without_the_handover(
    harness: Harness, keys: AssistKeys, control_plane: BuildRightControlPlane
) -> None:
    harness.gateway.data_handover = None
    response = await ask(harness, keys, sub="u-anna")
    assert response.status_code == 404
    assert control_plane.request_calls == []


async def test_the_console_requests_with_its_session(
    harness: Harness, control_plane: BuildRightControlPlane
) -> None:
    await harness.login()
    sub = "u-alice"
    control_plane.without_right.add(sub)
    no_csrf = await harness.client.post("/gw/v1/build-requests", headers={"Origin": PUBLIC_URL})
    assert no_csrf.status_code == 403
    response = await harness.client.post(
        "/gw/v1/build-requests", headers={"Origin": PUBLIC_URL, CSRF_HEADER: harness.csrf}
    )
    assert response.status_code == 202, response.text
    assert response.json() == {"state": "requested"}
    assert control_plane.requests == {sub: 1}


async def test_the_console_request_needs_an_empty_body(
    harness: Harness, control_plane: BuildRightControlPlane
) -> None:
    await harness.login()
    headers = {"Origin": PUBLIC_URL, CSRF_HEADER: harness.csrf}
    extra = await harness.client.post(
        "/gw/v1/build-requests", json={"sub": "u-other"}, headers=headers
    )
    assert extra.status_code == 422
    assert extra.json()["code"] == "invalid_input"
    broken = await harness.client.post(
        "/gw/v1/build-requests",
        content=b"{",
        headers={**headers, "Content-Type": "application/json"},
    )
    assert broken.status_code == 422
    large = await harness.client.post("/gw/v1/build-requests", content=b" " * 2048, headers=headers)
    assert large.status_code == 413
    assert control_plane.request_calls == []


async def test_build_requests_are_limited_per_person(
    harness: Harness, keys: AssistKeys, control_plane: BuildRightControlPlane
) -> None:
    for _ in range(30):
        assert (await ask(harness, keys, sub="u-anna")).status_code == 202
    limited = await ask(harness, keys, sub="u-anna")
    assert limited.status_code == 429
    assert limited.json()["code"] == "rate_limited"
    assert int(limited.headers["Retry-After"]) >= 1
    assert (await ask(harness, keys, sub="u-bert")).status_code == 202


async def test_the_console_request_shares_the_per_person_limit(
    harness: Harness, keys: AssistKeys, control_plane: BuildRightControlPlane
) -> None:
    await harness.login()
    headers = {"Origin": PUBLIC_URL, CSRF_HEADER: harness.csrf}
    for _ in range(30):
        response = await harness.client.post("/gw/v1/build-requests", headers=headers)
        assert response.status_code == 202, response.text
    limited = await harness.client.post("/gw/v1/build-requests", headers=headers)
    assert limited.status_code == 429
    assert limited.json()["code"] == "rate_limited"
    assert (await ask(harness, keys, sub="u-alice")).status_code == 429
    assert (await ask(harness, keys, sub="u-anna")).status_code == 202


async def test_control_plane_failure_is_unavailable(
    harness: Harness, keys: AssistKeys, control_plane: BuildRightControlPlane
) -> None:
    control_plane.fail_requests = True
    response = await ask(harness, keys, sub="u-anna")
    assert response.status_code == 503


def test_settings_name_only_data_interface_and_its_console() -> None:
    from test_components import _env  # noqa: PLC0415

    from papaia_studio_gateway.bootstrap import data_handover  # noqa: PLC0415
    from papaia_studio_gateway.config import ConfigError, load_settings  # noqa: PLC0415

    full = {
        "PAPAIA_STUDIO_DATA_HANDOVER_ENABLED": "true",
        "PAPAIA_STUDIO_DATA_URL": "https://data.internal.example",
        "PAPAIA_STUDIO_DATA_TOKEN_ENDPOINT": "https://idp.example.com/token",
        "PAPAIA_STUDIO_DATA_CLIENT_ID": "papaia-studio-gateway",
        "PAPAIA_STUDIO_DATA_CLIENT_SECRET_REF": "env:PAPAIA_STUDIO_SECRET_DATA",
    }
    with pytest.raises(ConfigError, match="Data's backend client"):
        load_settings(
            _env(**full, PAPAIA_STUDIO_DATA_HANDOVER_PARTIES="papaia-data-ui,papaia-data")
        )
    with pytest.raises(ConfigError):
        load_settings(_env(**full, PAPAIA_STUDIO_DATA_CONSOLE_URL="http://data.example.com"))
    settings = load_settings(_env(**full, PAPAIA_STUDIO_DATA_CONSOLE_URL=f"{DATA_CONSOLE}/"))
    built = data_handover(settings, httpx.AsyncClient(), ClaimMapping())
    assert built is not None
    assert built.console_url == DATA_CONSOLE
    assert way_back(built.console_url, "data:analysis:nach-region~3") == (
        f"{DATA_CONSOLE}/analyses/nach-region/versions/3"
    )
