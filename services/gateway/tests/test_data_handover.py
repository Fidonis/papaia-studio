"""Data handover ``POST /api/v1/handover`` and the landing check (S-15, STU-15, STU-16).

Data sends one analysis version as a reference without data; only a person's
token exchanged for Studio's audience by Data's interface client is accepted.
The landing page asks Data, as the person, for exactly that analysis version
before a draft may be made.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest
import respx
from assistant_keys import ISSUER, AssistKeys
from gateway_testkit import (
    PUBLIC_URL,
    TENANT,
    FakeControlPlane,
    Harness,
    build_harness,
    default_identity,
)
from issuer_double import GATEWAY_CLIENT, IssuerDouble, claims_of

from papaia_studio_core.handover import CONTRACT_VERSION
from papaia_studio_gateway.assistant_auth import JwksSource
from papaia_studio_gateway.claims import ClaimMapping
from papaia_studio_gateway.controlplane import TokenExchangeConfig
from papaia_studio_gateway.routes_handover import DataHandover, HandoverAuth
from papaia_studio_gateway.web import CSRF_HEADER

HANDOVER = "/api/v1/handover"
AUDIENCE = "papaia-studio"
DATA = "https://data.internal.example"
TOKEN_ENDPOINT = "https://idp.example.com/token"
KEY = "6f1c2a8e-2b0d-4c51-9a63-3c1b7d2f4e10"


def handover_object(**changes: Any) -> dict[str, Any]:
    document: dict[str, Any] = {
        "contract_version": CONTRACT_VERSION,
        "idempotency_key": KEY,
        "title": "Auftragswert nach Region",
        "analysis": {"id": "nach-region", "version": 3},
        "dataset": {"id": "auftraege", "version": 2},
        "metrics": [{"id": "auftragswert", "version": 1}],
        "charts": [
            {
                "kind": "balken",
                "metric": {"id": "auftragswert", "version": 1},
                "dimensions": ["region"],
            },
            {"kind": "kachel", "metric": {"id": "auftragswert", "version": 1}},
        ],
        "data_class": "internal",
        "review_status": "geprueft",
        "return_url": "https://data.example.com/analyses/nach-region/versions/3",
    }
    document.update(changes)
    return document


@dataclass
class HandoverControlPlane(FakeControlPlane):
    """The fake control plane plus its handover routes (idempotent per person and key)."""

    handovers: dict[str, dict[str, Any]] = field(default_factory=dict)
    handover_calls: list[tuple[str, str, dict[str, Any] | None]] = field(default_factory=list)
    #: Answer every handover call with this status (a failing control plane).
    fail_status: int | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if not path.startswith("/internal/v1/handovers"):
            return super().handler(request)
        if self.fail_status is not None:
            return httpx.Response(self.fail_status, json={"title": "failed"})
        principal = request.headers.get("x-papaia-studio-principal", "")
        sub = claims_of(principal)["sub"] if principal else ""
        body = json.loads(request.content) if request.content else None
        self.handover_calls.append((request.method, path, body))
        assert request.url.params["tenant"] == TENANT
        if path == "/internal/v1/handovers" and request.method == "POST":
            assert body is not None
            obj = body["object"]
            for known in self.handovers.values():
                if (
                    known["sub"] == sub
                    and known["object"]["idempotency_key"] == obj["idempotency_key"]
                ):
                    return httpx.Response(200, json={**known, "created": False})
            handover_id = str(uuid.uuid4())
            doc: dict[str, Any] = {
                "id": handover_id,
                "sub": sub,
                "state": "received",
                "draft_id": str(uuid.uuid4()),
                "object": obj,
                "refusal_code": None,
            }
            self.handovers[handover_id] = doc
            return httpx.Response(201, json={**doc, "created": True})
        handover_id = path.split("/")[4].split(":")[0]
        found = self.handovers.get(handover_id)
        if found is None or found["sub"] != sub:
            return httpx.Response(404, json={"title": "Not found"})
        if path.endswith(":checked"):
            found["state"] = "checked"
        elif path.endswith(":refused"):
            assert body is not None
            found["state"], found["refusal_code"] = "refused", body["code"]
        return httpx.Response(200, json=found)


@pytest.fixture(scope="module")
def keys() -> AssistKeys:
    return AssistKeys()


@pytest.fixture
def control_plane() -> HandoverControlPlane:
    return HandoverControlPlane()


@pytest.fixture
async def harness(control_plane: HandoverControlPlane, keys: AssistKeys) -> AsyncIterator[Harness]:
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
    )
    await h.gateway.state.poll_once()
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


def bearer(keys: AssistKeys, sub: str = "u-alice", **claims: Any) -> dict[str, str]:
    claims.setdefault("aud", AUDIENCE)
    claims.setdefault("azp", "papaia-data-ui")
    return {"Authorization": f"Bearer {keys.token(sub=sub, **claims)}"}


async def send(h: Harness, keys: AssistKeys, document: Any = None, **claims: Any) -> httpx.Response:
    body = handover_object() if document is None else document
    return await h.client.post(HANDOVER, json=body, headers=bearer(keys, **claims))


def created(control_plane: HandoverControlPlane) -> list[Any]:
    return [c for c in control_plane.handover_calls if c[1] == "/internal/v1/handovers"]


# -- POST /api/v1/handover ------------------------------------------------------------------


async def test_a_handover_becomes_a_private_draft_reference(
    harness: Harness, keys: AssistKeys, control_plane: HandoverControlPlane
) -> None:
    response = await send(harness, keys)
    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == {"draft_id", "draft_url"}
    (doc,) = control_plane.handovers.values()
    assert body["draft_id"] == doc["draft_id"]
    url = urlsplit(body["draft_url"])
    assert f"{url.scheme}://{url.netloc}" == PUBLIC_URL
    assert url.path == f"/handover/{doc['id']}"
    assert url.query == "from=data:analysis:nach-region~3"
    assert doc["sub"] == "u-alice"
    assert doc["object"] == handover_object()
    assert response.headers["cache-control"] == "no-store"
    # Nothing of the token reaches the logs.
    token = bearer(keys)["Authorization"].removeprefix("Bearer ")
    assert token not in json.dumps(harness.sink.events("data_handover_received"))


async def test_the_same_handover_twice_gives_one_draft(
    harness: Harness, keys: AssistKeys, control_plane: HandoverControlPlane
) -> None:
    first = await send(harness, keys)
    second = await send(harness, keys)
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json() == second.json()
    assert len(control_plane.handovers) == 1


@pytest.mark.parametrize(
    ("version", "reason"),
    [("papaia.data-handover/2", "unknown_version"), ("papaia.data-handover/0", "unknown_version")],
)
async def test_foreign_version_is_refused(
    harness: Harness,
    keys: AssistKeys,
    control_plane: HandoverControlPlane,
    version: str,
    reason: str,
) -> None:
    response = await send(harness, keys, handover_object(contract_version=version))
    assert response.status_code == 422
    body = response.json()
    assert (body["error"], body["code"], body["reason"]) == (
        "invalid_input",
        "STUDIO-HANDOVER-001",
        reason,
    )
    assert response.headers["content-type"].startswith("application/problem+json")
    assert created(control_plane) == []


@pytest.mark.parametrize("field", ["rows", "query", "credentials"])
async def test_data_in_a_handover_is_refused(
    harness: Harness, keys: AssistKeys, control_plane: HandoverControlPlane, field: str
) -> None:
    response = await send(harness, keys, handover_object(**{field: [["Nord", 12]]}))
    assert response.status_code == 422
    assert response.json()["reason"] == "forbidden_field"
    assert created(control_plane) == []


@pytest.mark.parametrize(
    "content",
    [b"{", b"[]", b'{"a": 1, "a": 2}', b"x" * (64 * 1024 + 1)],
    ids=["broken", "array", "duplicate-key", "too-large"],
)
async def test_malformed_bodies_are_refused(
    harness: Harness, keys: AssistKeys, control_plane: HandoverControlPlane, content: bytes
) -> None:
    response = await harness.client.post(
        HANDOVER,
        content=content,
        headers={**bearer(keys), "Content-Type": "application/json"},
    )
    assert response.status_code in {413, 422}
    assert created(control_plane) == []


async def test_without_a_token_nothing_is_accepted(
    harness: Harness, control_plane: HandoverControlPlane
) -> None:
    response = await harness.client.post(HANDOVER, json=handover_object())
    assert response.status_code == 401
    assert response.json()["code"] == "token_missing"
    assert created(control_plane) == []


@pytest.mark.parametrize(
    ("claims", "status", "code"),
    [
        ({"client_id": "papaia-data"}, 403, "service_token"),
        ({"aud": "papaia-studio-assist"}, 401, "token_audience"),
        ({"aud": ["papaia-studio", "papaia-data"]}, 401, "token_audience"),
        ({"azp": "papaia-data"}, 403, "token_party"),
        ({"azp": "assist-gate"}, 403, "token_party"),
        ({"iss": "https://other.example.com/realms/x"}, 401, "token_issuer"),
    ],
    ids=[
        "service-identity",
        "foreign-audience",
        "two-audiences",
        "data-backend",
        "other",
        "issuer",
    ],
)
async def test_only_a_person_token_of_data_interface_is_accepted(
    harness: Harness,
    keys: AssistKeys,
    control_plane: HandoverControlPlane,
    *,
    claims: dict[str, Any],
    status: int,
    code: str,
) -> None:
    response = await send(harness, keys, **claims)
    assert response.status_code == status
    assert response.json()["code"] == code
    assert created(control_plane) == []
    assert harness.sink.events("data_handover_refused")


async def test_a_session_does_not_replace_the_token(
    harness: Harness, control_plane: HandoverControlPlane
) -> None:
    await harness.login()
    response = await harness.client.post(
        HANDOVER,
        json=handover_object(),
        headers={CSRF_HEADER: harness.csrf, "Origin": PUBLIC_URL},
    )
    assert response.status_code == 401
    assert created(control_plane) == []


async def test_handover_is_off_without_configuration(
    harness: Harness, keys: AssistKeys, control_plane: HandoverControlPlane
) -> None:
    harness.gateway.data_handover = None
    response = await send(harness, keys)
    assert response.status_code == 404
    assert created(control_plane) == []
    assert all(r.url.path != HANDOVER for r in control_plane.proxied)


# -- landing check --------------------------------------------------------------------------


async def received(h: Harness, keys: AssistKeys, sub: str = "u-alice") -> str:
    response = await send(h, keys, sub=sub)
    assert response.status_code in {200, 201}, response.text
    return str(urlsplit(response.json()["draft_url"]).path.rsplit("/", 1)[1])


async def open_landing(h: Harness, handover_id: str, *, csrf: bool = True) -> httpx.Response:
    headers = {"Origin": PUBLIC_URL}
    if csrf:
        headers[CSRF_HEADER] = h.csrf
    return await h.client.post(f"/gw/v1/handovers/{handover_id}:open", headers=headers)


ANALYSIS_URL = f"{DATA}/api/v1/analyses/nach-region/versions/3"


async def test_landing_asks_data_as_the_person_and_offers_the_draft(
    harness: Harness, keys: AssistKeys, control_plane: HandoverControlPlane
) -> None:
    handover_id = await received(harness, keys)
    await harness.login()
    with respx.mock(assert_all_called=True) as router:
        issuer = IssuerDouble()
        router.post(TOKEN_ENDPOINT).mock(side_effect=issuer)
        data = router.get(ANALYSIS_URL).mock(
            return_value=httpx.Response(200, json={"id": "nach-region", "version": 3})
        )
        response = await open_landing(harness, handover_id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["state"] == "checked"
    assert body["draft_id"] == control_plane.handovers[handover_id]["draft_id"]
    assert body["banner"] == {
        "title": "Auftragswert nach Region",
        "dataset": {"id": "auftraege", "version": 2},
        "analysis": {"id": "nach-region", "version": 3},
        "metrics": 1,
        "return_url": "https://data.example.com/analyses/nach-region/versions/3",
        "from": "data:analysis:nach-region~3",
    }
    blocks = body["screens"]["screens"][0]["blocks"]
    assert [b["type"] for b in blocks] == ["chart", "kpi"]
    # Data saw the person's exchanged token for its own audience, nothing else.
    sent = data.calls[0].request.headers["authorization"].removeprefix("Bearer ")
    assert claims_of(sent)["aud"] == "papaia-data"
    assert claims_of(sent)["sub"] == "u-alice"
    assert issuer.forms[0]["subject_token"] == [harness.idp_token]
    assert control_plane.handovers[handover_id]["state"] == "checked"


@pytest.mark.parametrize("status", [403, 404])
async def test_landing_refuses_when_data_refuses_the_person(
    harness: Harness, keys: AssistKeys, control_plane: HandoverControlPlane, status: int
) -> None:
    handover_id = await received(harness, keys)
    await harness.login()
    with respx.mock(assert_all_called=True) as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        router.get(ANALYSIS_URL).mock(
            return_value=httpx.Response(status, json={"code": "PK-ACCESS-001"})
        )
        response = await open_landing(harness, handover_id)
    assert response.status_code == 403
    body = response.json()
    assert body["code"] == "STUDIO-DATA-003"
    assert body["return_url"] == "https://data.example.com/analyses/nach-region/versions/3"
    assert "screens" not in body
    doc = control_plane.handovers[handover_id]
    assert (doc["state"], doc["refusal_code"]) == ("refused", "STUDIO-DATA-003")


async def test_landing_reports_data_unavailable_without_refusing(
    harness: Harness, keys: AssistKeys, control_plane: HandoverControlPlane
) -> None:
    handover_id = await received(harness, keys)
    await harness.login()
    with respx.mock(assert_all_called=True) as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        router.get(ANALYSIS_URL).mock(return_value=httpx.Response(502))
        response = await open_landing(harness, handover_id)
    assert response.status_code == 503
    assert response.json()["code"] == "STUDIO-DATA-001"
    assert control_plane.handovers[handover_id]["state"] == "received"


async def test_landing_is_for_the_same_person_only(
    harness: Harness, keys: AssistKeys, control_plane: HandoverControlPlane
) -> None:
    handover_id = await received(harness, keys)
    await harness.login(default_identity(sub="u-mallory"))
    with respx.mock(assert_all_called=False) as router:
        data = router.get(ANALYSIS_URL)
        response = await open_landing(harness, handover_id)
    assert response.status_code == 404
    assert not data.called
    assert control_plane.handovers[handover_id]["state"] == "received"


async def test_landing_needs_session_and_csrf(
    harness: Harness, keys: AssistKeys, control_plane: HandoverControlPlane
) -> None:
    handover_id = await received(harness, keys)
    assert (await open_landing(harness, handover_id)).status_code == 401
    await harness.login()
    assert (await open_landing(harness, handover_id, csrf=False)).status_code == 403
    assert (await open_landing(harness, "not-a-uuid")).status_code == 404


@pytest.mark.parametrize(
    ("authorization", "code"),
    [
        ("Bearer ", "token_missing"),
        ("Basic dTpw", "token_missing"),
        ("Bearer not-a-token", "token_invalid"),
    ],
    ids=["empty", "basic", "garbage"],
)
async def test_malformed_authorization_is_refused(
    harness: Harness, control_plane: HandoverControlPlane, authorization: str, code: str
) -> None:
    response = await harness.client.post(
        HANDOVER, json=handover_object(), headers={"Authorization": authorization}
    )
    assert response.status_code == 401
    assert response.json()["code"] == code
    assert response.headers["www-authenticate"].startswith("Bearer")
    assert created(control_plane) == []


async def test_token_rules_on_lifetime_subject_and_key(
    harness: Harness, keys: AssistKeys, control_plane: HandoverControlPlane
) -> None:
    import time  # noqa: PLC0415

    import jwt  # noqa: PLC0415

    now = int(time.time())
    long_lived = await send(harness, keys, iat=now, exp=now + 3600)
    assert long_lived.json()["code"] == "token_lifetime"
    expired = await send(harness, keys, iat=now - 600, exp=now - 300)
    assert expired.json()["code"] == "token_expired"
    no_subject = await harness.client.post(
        HANDOVER,
        json=handover_object(),
        headers={"Authorization": "Bearer " + keys.token(sub=None, aud=AUDIENCE)},  # type: ignore[arg-type]
    )
    assert no_subject.json()["code"] == "token_invalid"
    symmetric = jwt.encode(
        {
            "iss": ISSUER,
            "sub": "u-alice",
            "aud": AUDIENCE,
            "azp": "papaia-data-ui",
            "iat": now,
            "exp": now + 60,
        },
        "s" * 32,
        algorithm="HS256",
        headers={"kid": "idp-1"},
    )
    hs = await harness.client.post(
        HANDOVER, json=handover_object(), headers={"Authorization": f"Bearer {symmetric}"}
    )
    assert hs.json()["code"] == "token_invalid"
    unknown_key = jwt.encode(
        {
            "iss": ISSUER,
            "sub": "u-alice",
            "aud": AUDIENCE,
            "azp": "papaia-data-ui",
            "iat": now,
            "exp": now + 60,
        },
        keys.idp,
        algorithm="RS256",
        headers={"kid": "elsewhere"},
    )
    foreign = await harness.client.post(
        HANDOVER, json=handover_object(), headers={"Authorization": f"Bearer {unknown_key}"}
    )
    assert foreign.status_code == 401
    assert foreign.json()["code"] == "token_invalid"
    for response in (long_lived, expired, no_subject, hs):
        assert response.status_code == 401
    assert created(control_plane) == []


async def test_a_loop_of_handovers_is_slowed_down(harness: Harness, keys: AssistKeys) -> None:
    from papaia_studio_gateway.ratelimit import TakeResult  # noqa: PLC0415

    class Denying:
        async def take(self, key: str, spec: Any) -> TakeResult:
            assert key.startswith("handover:") and "u-alice" not in key
            return TakeResult(allowed=False, retry_after=7)

    harness.gateway.limiter = Denying()
    response = await send(harness, keys)
    assert response.status_code == 429
    assert response.headers["retry-after"] == "7"


@pytest.mark.parametrize(("cp_status", "status"), [(403, 403), (500, 503)])
async def test_control_plane_refusal_or_failure_is_passed_on(
    harness: Harness,
    keys: AssistKeys,
    control_plane: HandoverControlPlane,
    cp_status: int,
    status: int,
) -> None:
    control_plane.fail_status = cp_status
    response = await send(harness, keys)
    assert response.status_code == status
    assert "draft_url" not in response.json()


async def test_landing_of_a_made_draft_does_not_ask_data_again(
    harness: Harness, keys: AssistKeys, control_plane: HandoverControlPlane
) -> None:
    handover_id = await received(harness, keys)
    control_plane.handovers[handover_id]["state"] = "drafted"
    await harness.login()
    with respx.mock(assert_all_called=False) as router:
        data = router.get(ANALYSIS_URL).mock(return_value=httpx.Response(200, json={}))
        response = await open_landing(harness, handover_id)
    assert response.status_code == 200
    assert response.json()["state"] == "drafted"
    assert "screens" not in response.json()
    assert not data.called


async def test_landing_when_data_cannot_be_reached(
    harness: Harness, keys: AssistKeys, control_plane: HandoverControlPlane
) -> None:
    handover_id = await received(harness, keys)
    await harness.login()
    with respx.mock(assert_all_called=True) as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        router.get(ANALYSIS_URL).mock(side_effect=httpx.ConnectError("down"))
        response = await open_landing(harness, handover_id)
    assert response.status_code == 503
    assert response.json()["code"] == "STUDIO-DATA-001"
    assert control_plane.handovers[handover_id]["state"] == "received"


async def test_landing_when_the_token_exchange_fails(
    harness: Harness, keys: AssistKeys, control_plane: HandoverControlPlane
) -> None:
    handover_id = await received(harness, keys)
    await harness.login()
    with respx.mock(assert_all_called=True) as router:
        router.post(TOKEN_ENDPOINT).mock(return_value=httpx.Response(500))
        response = await open_landing(harness, handover_id)
    assert response.status_code == 503
    assert response.json()["code"] == "STUDIO-DATA-001"
    assert control_plane.handovers[handover_id]["state"] == "received"


async def test_landing_when_the_control_plane_fails(
    harness: Harness, keys: AssistKeys, control_plane: HandoverControlPlane
) -> None:
    handover_id = await received(harness, keys)
    await harness.login()
    control_plane.fail_status = 500
    response = await open_landing(harness, handover_id)
    assert response.status_code == 503
    assert response.json()["code"] == "STUDIO-DATA-001"


def test_settings_need_every_value_when_enabled() -> None:
    from test_components import _env  # noqa: PLC0415

    from papaia_studio_gateway.bootstrap import data_handover  # noqa: PLC0415
    from papaia_studio_gateway.config import ConfigError, load_settings  # noqa: PLC0415

    with pytest.raises(ConfigError, match="data_handover_enabled needs"):
        load_settings(_env(PAPAIA_STUDIO_DATA_HANDOVER_ENABLED="true"))
    full = {
        "PAPAIA_STUDIO_DATA_HANDOVER_ENABLED": "true",
        "PAPAIA_STUDIO_DATA_URL": "https://data.internal.example",
        "PAPAIA_STUDIO_DATA_TOKEN_ENDPOINT": "https://idp.example.com/token",
        "PAPAIA_STUDIO_DATA_CLIENT_ID": "papaia-studio-gateway",
        "PAPAIA_STUDIO_DATA_CLIENT_SECRET_REF": "env:PAPAIA_STUDIO_SECRET_DATA",
    }
    settings = load_settings(_env(**full))
    assert settings.data_handover_audience == "papaia-studio"
    assert settings.data_handover_party_set == frozenset({"papaia-data-ui"})
    built = data_handover(settings, httpx.AsyncClient(), ClaimMapping())
    assert built is not None
    assert built.exchange.audience == "papaia-data"
    with pytest.raises(ConfigError):
        load_settings(_env(**full | {"PAPAIA_STUDIO_DATA_CLIENT_SECRET_REF": "plain-secret"}))
    assert data_handover(load_settings(_env()), httpx.AsyncClient(), ClaimMapping()) is None
