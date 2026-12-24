"""Registered chat clients: who may change them, and what the gateway reads (ADR-0099)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import text

from papaia_studio_control_plane.api.config import BuilderClientSpec
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import ConfigChange
from papaia_studio_core.channels import BUILTIN_BUILDER_CLIENT, RESERVED_BUILDER_CLIENTS

INTERNAL = {"Authorization": "Bearer " + "i" * 40}
ADMIN: dict[str, Any] = {"roles": ("platform_admin",), "person": "p-admin"}
ADMIN2: dict[str, Any] = {"roles": ("platform_admin",), "person": "p-admin2"}
SHIPPED = (
    Path(__file__).parents[3] / "deploy/papaia-addon/integration/papaia-studio/builder-clients.yaml"
)


def spec(name: str = "Desk assistant", ceiling: str = "internal", *, on: bool = True) -> Any:
    return {"name": name, "class_ceiling": ceiling, "enabled": on}


async def put(flow: Any, client: str, document: Any, **params: str) -> Any:
    return await flow.api.request(
        "PUT",
        f"/api/v1/config/builder-clients/{client}",
        "u-admin",
        claims=ADMIN,
        json={"spec": document},
        params=params,
    )


async def approve(flow: Any, answer: Any) -> Any:
    change = answer.json()["change_id"]
    return await flow.api.request(
        "POST", f"/api/v1/config-changes/{change}:approve", "u-admin2", claims=ADMIN2
    )


async def register(flow: Any, client: str, document: Any) -> None:
    waiting = await put(flow, client, document)
    assert waiting.status_code == 202, waiting.text
    assert (await approve(flow, waiting)).status_code == 200


async def registry(flow: Any) -> dict[str, Any]:
    answer = await flow.api.client.get(
        "/internal/v1/tenants/acme/builder-clients", headers=INTERNAL
    )
    assert answer.status_code == 200, answer.text
    return {c.pop("client_id"): c for c in answer.json()["clients"]}


async def policy_version(flow: Any) -> int:
    answer = await flow.api.client.get("/internal/v1/killswitch/version", headers=INTERNAL)
    return int(answer.json()["policy_version"])


async def test_what_widens_waits_and_what_narrows_applies_at_once(flow: Any) -> None:
    waiting = await put(flow, "desk", spec(ceiling="public"))
    assert waiting.json()["status"] == "pending_confirmation"
    assert await registry(flow) == {}
    # The proposer alone cannot put it into force.
    change = waiting.json()["change_id"]
    own = await flow.api.request(
        "POST", f"/api/v1/config-changes/{change}:approve", "u-admin", claims=ADMIN
    )
    assert own.status_code == 403
    assert (await approve(flow, waiting)).status_code == 200
    assert await registry(flow) == {"desk": spec(ceiling="public")}

    for document, status in (
        (spec(ceiling="internal"), 202),  # raising
        (spec("Renamed", "public"), 200),  # renaming
        (spec("Renamed", "public", on=False), 200),  # switching off
        (spec("Renamed", "public"), 202),  # switching on
        (spec("Renamed", "internal", on=False), 202),  # raising while off
    ):
        answer = await put(flow, "desk", document)
        assert answer.status_code == status, document
    assert await registry(flow) == {"desk": spec("Renamed", "public", on=False)}

    # A registration that starts switched off lets nobody in.
    assert (await put(flow, "later", spec(on=False))).status_code == 200
    # Lowering.
    await register(flow, "other", spec())
    before = await policy_version(flow)
    assert (await put(flow, "other", spec(ceiling="public"))).status_code == 200
    # The gateway drops what it knows at its next poll.
    assert await policy_version(flow) > before


async def test_the_change_is_on_record(flow: Any, ctx: AppContext) -> None:
    await register(flow, "desk", spec())
    assert (await put(flow, "desk", spec(on=False))).json()["status"] == "applied"
    async with ctx.db.session() as session:
        rows = await session.execute(
            text(
                "SELECT event_type FROM trail_events "
                "WHERE body->'subject'->>'name' = 'desk' ORDER BY seq"
            )
        )
        events = [r[0] for r in rows]
    assert events == ["config.proposed", "config.approved", "config.applied"]


async def test_switching_off_withdraws_a_change_that_waits(flow: Any) -> None:
    await register(flow, "desk", spec(ceiling="public"))
    raising = await put(flow, "desk", spec())
    assert raising.status_code == 202
    assert (await put(flow, "desk", spec(ceiling="public", on=False))).status_code == 200
    # Approved now, the older proposal would switch the program on again.
    assert (await approve(flow, raising)).status_code == 409
    assert await registry(flow) == {"desk": spec(ceiling="public", on=False)}


async def test_the_built_in_client_counts_as_on_with_internal(flow: Any) -> None:
    for document in (spec("Chat"), spec("Chat", "public"), spec("Chat", "public", on=False)):
        answer = await put(flow, BUILTIN_BUILDER_CLIENT, document)
        assert answer.json()["status"] == "applied", document
    for document in (spec("Chat", "public"), spec("Chat", on=False)):
        answer = await put(flow, BUILTIN_BUILDER_CLIENT, document)
        assert answer.json()["status"] == "pending_confirmation", document


@pytest.mark.parametrize("name", sorted(RESERVED_BUILDER_CLIENTS))
async def test_names_of_the_platform_are_refused(flow: Any, name: str) -> None:
    for params in ({}, {"dry_run": "true"}):
        answer = await put(flow, name, spec(on=False), **params)
        assert answer.status_code == 422
        assert answer.json()["code"] == "builder_client_reserved"


async def test_a_proposal_of_an_older_release_under_such_a_name_is_refused(
    flow: Any, ctx: AppContext
) -> None:
    """0.2.0 took the proposal; approved after the upgrade it would show without any effect."""
    change = ConfigChange(
        tenant_id="acme",
        collection="builder-clients",
        name="papaia-work",
        spec=spec(),
        content_hash="h",
        diff="",
        status="pending",
        proposed_by="u-admin",
    )
    async with ctx.db.session() as session:
        session.add(change)
    path = f"/api/v1/config-changes/{change.id}"
    refused = await flow.api.request("POST", f"{path}:approve", "u-admin2", claims=ADMIN2)
    assert (refused.status_code, refused.json()["code"]) == (422, "builder_client_reserved")
    assert await registry(flow) == {}
    rejected = await flow.api.request("POST", f"{path}:reject", "u-admin2", claims=ADMIN2)
    assert rejected.status_code == 200, rejected.text


async def test_only_platform_administrators_change_them(flow: Any) -> None:
    answer = await flow.api.request(
        "PUT",
        "/api/v1/config/builder-clients/desk",
        "u-rev",
        claims={"roles": ("team_reviewer",), "person": "p-rev"},
        json={"spec": spec(on=False)},
    )
    assert answer.status_code == 403


def test_the_shipped_registration_fits_the_schema() -> None:
    documents = [d for d in yaml.safe_load_all(SHIPPED.read_text(encoding="utf-8")) if d]
    assert documents
    for document in documents:
        assert document["kind"] == "BuilderClient"
        assert document["metadata"]["name"] not in RESERVED_BUILDER_CLIENTS
        assert set(document["spec"]) == {"name", "class_ceiling", "enabled"}
        BuilderClientSpec.model_validate(document["spec"])
