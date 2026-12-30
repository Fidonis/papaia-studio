"""Rights per app table and role, enforced by the gateway (STU-08, spec S-10).

These tests need no database: the gateway decides about the table right
before it touches the storage, so a refused call never reaches it. The row
rule ``rows: own`` is covered against PostgreSQL in
``test_store_grants_postgres.py``.
"""

from __future__ import annotations

import copy
import dataclasses
from collections.abc import AsyncIterator
from typing import Any

import pytest
from gateway_testkit import (
    FakeControlPlane,
    Harness,
    build_harness,
    default_identity,
    manifest_dict,
    release_doc,
)

from papaia_studio_core.principal import AccountType
from papaia_studio_gateway.errors import ErrorCode, RpcError, store_grant_error
from papaia_studio_gateway.sessions import KioskInfo


def grants_manifest(grants: list[dict[str, Any]] | None) -> dict[str, Any]:
    """The test manifest with ``grants`` on its ``requests`` table (``None``: no grants)."""
    manifest = copy.deepcopy(manifest_dict())
    table = manifest["spec"]["store"]["tables"][0]
    if grants is None:
        table.pop("grants", None)
    else:
        table["grants"] = grants
    return manifest


SALES_READS = [
    {"who": {"kind": "owner"}, "read": True, "insert": True, "update": True, "delete": True},
    {"who": {"kind": "group", "id": "vertrieb", "label": "Vertrieb"}, "read": True},
]


async def _harness(grants: list[dict[str, Any]] | None) -> Harness:
    cp = FakeControlPlane()
    cp.add_release(release_doc(manifest=grants_manifest(grants)))
    h = build_harness(cp)
    await h.gateway.state.poll_once()
    return h


@pytest.fixture
async def sales() -> AsyncIterator[Harness]:
    h = await _harness(SALES_READS)
    await h.login(default_identity(sub="u-ben", groups=frozenset({"vertrieb"})))
    yield h
    await h.client.aclose()


def _refused(body: dict[str, Any]) -> None:
    assert body["ok"] is False, body
    error = body["error"]
    assert error["code"] == "forbidden_or_not_found"
    assert error["module_code"] == "STUDIO-STORE-001"
    assert "store_no_grant" in error["reason_codes"]


@pytest.mark.parametrize(
    ("method", "params"),
    [
        ("store.insert", {"table": "requests", "rows": [{"title": "x"}]}),
        ("store.update", {"table": "requests", "where": {"title": "x"}, "set": {"title": "y"}}),
        ("store.delete", {"table": "requests", "where": {"title": "x"}}),
    ],
)
async def test_role_without_right_gets_forbidden_or_not_found(
    sales: Harness, method: str, params: dict[str, Any]
) -> None:
    """A group that may only read is refused every write, before the storage is used."""
    _refused((await sales.rpc(method, params)).json())


async def test_reading_is_allowed_to_the_reading_group(sales: Harness) -> None:
    # The right is granted; without a configured storage the call gets as far
    # as the storage and reports it unavailable, not forbidden.
    body = (await sales.rpc("store.query", {"table": "requests"})).json()
    assert body["error"]["code"] == "unavailable"
    body = (await sales.rpc("store.aggregate", {"table": "requests", "queries": [{}]})).json()
    assert body["error"]["code"] == "unavailable"


async def test_people_outside_every_grant_may_not_read_or_export() -> None:
    h = await _harness(SALES_READS)
    try:
        await h.login(default_identity(sub="u-carla", groups=frozenset({"einkauf"})))
        query = (await h.rpc("store.query", {"table": "requests"})).json()
        _refused(query)
        # The same refusal, also for a column that does not exist: the right comes first.
        for column in ("amount", "nope"):
            params = {"table": "requests", "queries": [{"column": column}]}
            figures = (await h.rpc("store.aggregate", params)).json()
            assert {k: v for k, v in figures["error"].items() if k != "decision_id"} == {
                k: v for k, v in query["error"].items() if k != "decision_id"
            }
        _refused((await h.rpc("export.create", {"format": "csv", "table": "requests"})).json())
    finally:
        await h.client.aclose()


async def test_without_grants_only_the_owner_may_use_the_table() -> None:
    h = await _harness(None)
    try:
        await h.login(default_identity())  # u-alice is no owner of the app
        _refused((await h.rpc("store.query", {"table": "requests"})).json())
        await h.login(default_identity(sub="u-author"))
        body = (await h.rpc("store.query", {"table": "requests"})).json()
        assert body["error"]["code"] == "unavailable"
    finally:
        await h.client.aclose()


async def test_a_refusal_is_recorded_in_the_decision_log(sales: Harness) -> None:
    await sales.rpc("store.insert", {"table": "requests", "rows": [{"title": "x"}]})
    denies = [r for r in sales.sink.access() if r.get("decision") == "deny"]
    assert denies, sales.sink.records
    assert denies[-1]["reason_code"] == "store_no_grant"
    assert denies[-1]["method"] == "store.insert"
    assert "u-ben" not in str(denies[-1])


def test_the_error_carries_class_and_module_code() -> None:
    error = store_grant_error()
    assert isinstance(error, RpcError)
    assert error.code is ErrorCode.FORBIDDEN_OR_NOT_FOUND
    envelope = error.envelope()["error"]
    assert isinstance(envelope, dict)
    assert envelope["module_code"] == "STUDIO-STORE-001"
    # The message never names the table or the person.
    assert error.message_key == "gateway.store_no_grant"


# -- everybody the app is shared with (ADR-0093) ----------------------------------------------

EVERYBODY_ADDS = [
    {"who": {"kind": "owner"}, "read": True, "insert": True, "update": True, "delete": True},
    {"who": {"kind": "audience"}, "insert": True},
]


@pytest.mark.parametrize(
    ("account", "kiosk", "admitted"),
    [("personal", False, True), ("shared", False, False), ("personal", True, False)],
)
async def test_a_grant_to_everybody_is_for_people_only(
    account: str, kiosk: bool, admitted: bool
) -> None:
    """Not for a shared account and not for a shared terminal."""
    h = await _harness(EVERYBODY_ADDS)
    session = await h.login(
        default_identity(sub="u-ben", groups=frozenset({"werk"}), account_type=AccountType(account))
    )
    if kiosk:
        device = KioskInfo("6f1c2b9e-1111-4c4c-8888-0123456789ab", "T", 60, 30, False, frozenset())
        await h.sessions.create(dataclasses.replace(session, kind="kiosk", kiosk=device))
    body = (await h.rpc("store.insert", {"table": "requests", "rows": [{"title": "x"}]})).json()
    if admitted:
        # Past the rights check: this harness has no storage.
        assert body["error"]["code"] == "unavailable"
    else:
        assert body["ok"] is False
        assert body["error"]["code"] != "unavailable"
    await h.client.aclose()


async def test_at_a_terminal_a_group_grant_lets_people_leave_a_question() -> None:
    """Help at the terminal (ADR-0115): a question is an insert under a group grant, the
    assignment happens on a person's own device; a terminal reaches neither."""
    h = await _harness(
        [
            {"who": {"kind": "owner"}, "read": True, "insert": True, "update": True},
            {"who": {"kind": "group", "id": "werk", "label": "Werk"}, "insert": True},
        ]
    )
    session = await h.login(default_identity(sub="u-ben", groups=frozenset({"werk"})))
    device = KioskInfo("6f1c2b9e-1111-4c4c-8888-0123456789ab", "T", 60, 30, False, frozenset())
    await h.sessions.create(dataclasses.replace(session, kind="kiosk", kiosk=device))
    body = (await h.rpc("store.insert", {"table": "requests", "rows": [{"title": "x"}]})).json()
    # Past the rights check: this harness has no storage.
    assert body["error"]["code"] == "unavailable"
    for method, params in (
        ("store.assign", {"table": "requests", "id": "6f1c2b9e-1111-4c4c-8888-0123456789ab"}),
        ("store.assignments", {"table": "requests", "ids": []}),
    ):
        refused = (await h.rpc(method, params)).json()
        assert refused["ok"] is False
        assert "kiosk_not_allowed" in str(refused["error"]), (method, refused)
    await h.client.aclose()


async def test_a_terminal_is_not_told_it_may_assign() -> None:
    """``app.info`` leaves out ``assign`` at a terminal, where every assignment is refused, so
    that an app does not offer a screen of no use there (ADR-0115)."""
    manifest = grants_manifest(
        [
            {"who": {"kind": "owner"}, "read": True, "insert": True, "assign": True},
            {"who": {"kind": "group", "id": "werk", "label": "Werk"}, "read": True, "assign": True},
        ]
    )
    manifest["spec"]["store"]["tables"][0]["assignment"] = {"confirm": ["due"]}
    cp = FakeControlPlane()
    cp.add_release(release_doc(manifest=manifest))
    h = build_harness(cp)
    await h.gateway.state.poll_once()
    session = await h.login(default_identity(sub="u-ben", groups=frozenset({"werk"})))
    info = (await h.rpc("app.info", {})).json()["result"]
    assert info["tables"]["requests"] == ["read", "assign"]
    assert info["assignments"] is True
    device = KioskInfo("6f1c2b9e-1111-4c4c-8888-0123456789ab", "T", 60, 30, False, frozenset())
    await h.sessions.create(dataclasses.replace(session, kind="kiosk", kiosk=device))
    info = (await h.rpc("app.info", {})).json()["result"]
    # Reading stays a right of the group; the screens of assigned entries are left out by
    # ``assignments`` instead, which a terminal refuses whatever the grants say.
    assert info["tables"]["requests"] == ["read"]
    assert info["assignments"] is False
    await h.client.aclose()
