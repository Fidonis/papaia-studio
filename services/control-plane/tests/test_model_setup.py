"""Setting up a model from the console: keys, waiting changes and the test (ADR-0106)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from sqlalchemy import select, update

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import LlmModel, TrailEvent

PADMIN = {"roles": ("platform_admin",), "person": "p-1"}
PADMIN2 = {"roles": ("platform_admin",), "person": "p-2"}
INTERNAL = {"Authorization": "Bearer " + "i" * 40}
DOC = "/api/v1/config/llm-models/documents"
KEY = "sk-" + "Abcdefgh12345678" * 2  # made up


def spec(*, enabled: bool = True, **changes: Any) -> dict[str, Any]:
    backend = {
        "id": "main",
        "base_url": "https://models.example.test/v1",
        "model": "sees",
        "api_key_ref": "env:PAPAIA_STUDIO_SECRET_MODELS",
        "location": "local",
        "max_class": "internal",
        "images": True,
        **changes,
    }
    return {"spec": {"backends": [backend], "enabled": enabled}}


async def put(api: Any, body: dict[str, Any], *, status: int) -> dict[str, Any]:
    response = await api.request("PUT", DOC, "u-padm", claims=PADMIN, json=body)
    assert response.status_code == status, response.text
    return dict(response.json())


async def decide(api: Any, change: str, verb: str = "approve") -> int:
    path = f"/api/v1/config-changes/{change}:{verb}"
    response = await api.request("POST", path, "u-padm2", claims=PADMIN2, json={"reason": "seen"})
    return int(response.status_code)


async def set_up(api: Any) -> None:
    change = (await put(api, spec(), status=202))["change_id"]
    assert await decide(api, change) == 200


async def model(api: Any) -> dict[str, Any]:
    listed = await api.request("GET", "/api/v1/llm-models", "u-padm", claims=PADMIN)
    (entry,) = listed.json()
    return dict(entry)


async def ask(api: Any, sub: str, claims: Any, **body: str) -> int:
    response = await api.client.post(
        "/internal/v1/llm-model-tests",
        params={"tenant": "acme"},
        headers={**INTERNAL, **api.as_(sub, **claims)},
        json={"alias": "documents", "backend": "main", **body},
    )
    return int(response.status_code)


async def tests_on_record(ctx: AppContext) -> list[TrailEvent]:
    async with ctx.db.session() as session:
        found = select(TrailEvent).where(TrailEvent.event_type == "llm_model.tested")
        return list((await session.execute(found)).scalars())


@pytest.mark.parametrize(
    "changes",
    [
        {"api_key_ref": KEY},
        {"api_key_ref": f"env:{KEY}"},
        {"api_key_ref": "env:PAPAIA_STUDIO_SECRET_ABCDEFGH12345678ABCDEFGH"},
        {"api_key_ref": "file:/run/secrets/papaia-studio/Abcdefgh12345678Abcdefgh"},
        {"model": KEY},
        {"model": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl"},
        {"id": KEY},
        {"base_url": f"https://user:{KEY}@models.example.test/v1"},
        {"base_url": f"https://{KEY}@models.example.test/v1"},
        {"base_url": f"https://models.example.test/v1?api_key={KEY}"},
        {"base_url": f"https://models.example.test/v1#{KEY}"},
    ],
)
async def test_a_pasted_key_is_refused_and_not_repeated(
    api: Any, ctx: AppContext, changes: dict[str, Any]
) -> None:
    for path in (DOC, f"{DOC}?dry_run=true"):
        response = await api.request("PUT", path, "u-padm", claims=PADMIN, json=spec(**changes))
        assert response.status_code == 422
        assert "abcdefgh" not in response.text.lower() and "eyJhbGci" not in response.text
    typed = await api.request(
        "PUT",
        "/api/v1/llm-models/documents",
        "u-padm",
        claims=PADMIN,
        json={"alias": "documents", **spec(**changes)["spec"]},
    )
    assert typed.status_code == 422
    assert "abcdefgh" not in typed.text.lower()
    async with ctx.db.session() as session:
        assert (await session.execute(select(LlmModel))).first() is None


@pytest.mark.parametrize(
    "name", ["qwen3-vl-8b-instruct-q4_k_m", "org/some-model:latest", "hf-mirror-of-a-long-name"]
)
async def test_ordinary_model_names_are_no_keys(api: Any, name: str) -> None:
    await put(api, spec(model=name), status=202)


async def test_switching_off_applies_at_once_and_withdraws_what_waits(api: Any) -> None:
    await set_up(api)
    waiting = (await put(api, spec(model="other"), status=202))["change_id"]
    assert (await put(api, spec(enabled=False), status=200))["status"] == "applied"
    assert (await model(api))["enabled"] is False
    # Approving the older change would switch the model on again.
    assert await decide(api, waiting) == 409
    assert (await model(api))["enabled"] is False


async def test_an_entry_from_before_the_address_rule_can_be_corrected(
    api: Any, ctx: AppContext
) -> None:
    await set_up(api)
    old = spec(base_url="https://models.example.test/v1?x=1")["spec"]["backends"]
    async with ctx.db.session() as session:
        await session.execute(update(LlmModel).values(backends=old))
        await session.commit()
    exported = await api.request("GET", "/api/v1/config/llm-models", "u-padm", claims=PADMIN)
    assert exported.status_code == 200
    await put(api, spec(), status=202)


async def test_a_test_is_recorded_for_the_person(api: Any, ctx: AppContext) -> None:
    await set_up(api)
    assert await ask(api, "u-padm", PADMIN) == 204
    (event,) = await tests_on_record(ctx)
    body = json.dumps(event.body)
    assert event.actor is not None
    assert '{"alias": "documents"}' in body and '{"backend": "main"}' in body
    assert "models.example.test" not in body


async def test_only_an_administrator_and_only_a_model_in_force(api: Any, ctx: AppContext) -> None:
    change = (await put(api, spec(), status=202))["change_id"]
    # One administrator alone: proposed, not approved, so there is nothing to test.
    assert await ask(api, "u-padm", PADMIN) == 404
    assert await decide(api, change) == 200
    for role in ("connector_admin", "data_owner", "auditor", "iso"):
        assert await ask(api, "u-else", {"roles": (role,)}) == 403
    assert await ask(api, "u-padm", PADMIN, backend="other") == 404
    assert await ask(api, "u-padm", PADMIN, alias="other") == 404
    # A waiting change of the address does not open the new one.
    await put(api, spec(id="new", base_url="https://other.example.test/v1"), status=202)
    assert await ask(api, "u-padm", PADMIN, backend="new") == 404
    await put(api, spec(enabled=False), status=200)
    assert await ask(api, "u-padm", PADMIN) == 404
    assert await tests_on_record(ctx) == []


async def test_the_record_route_is_for_the_gateway_only(api: Any) -> None:
    response = await api.client.post(
        "/internal/v1/llm-model-tests",
        params={"tenant": "acme"},
        headers=api.as_("u-padm", **PADMIN),
        json={"alias": "documents", "backend": "main"},
    )
    assert response.status_code in {401, 403}
