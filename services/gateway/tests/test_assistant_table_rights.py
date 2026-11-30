"""Rights per app table and role in assistant answers (STU-08, spec S-10, ADR-0072/0076).

An assistant query over an app table is decided like ``store.query``: the
caller needs a read grant on the table. In a group room every other member is
checked against the table's grants too. A member without a read grant, or a
read grant limited to their own rows (``rows: own``, for the caller or for a
member), means the rows are not the same for everybody: the room gets the
abstracted answer, never the full rows.

The storage is replaced by a small in-memory stand-in that applies the row
rule the way the database does (``requester`` equals the reader with
``rows: own``); the row rule itself is covered against PostgreSQL in
``test_store_grants_postgres.py``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from assistant_keys import AUDIENCE, CONTEXT_ISSUER, ISSUER, AssistKeys
from gateway_testkit import (
    APP_ID,
    RELEASE_ID,
    SLUG,
    FakeControlPlane,
    Harness,
    all_scopes,
    build_harness,
    manifest_dict,
    release_doc,
)
from test_assistant_group_rooms import MCP, _headers, _member

from papaia_studio_core.manifest import Manifest, StoreTable
from papaia_studio_gateway.assistant_auth import AssistantAuth, JwksSource, MemoryJtiStore
from papaia_studio_gateway.claims import ClaimMapping
from papaia_studio_gateway.errors import RpcError
from papaia_studio_gateway.ifc import Label
from papaia_studio_gateway.routes_assistant import AssistantSettings, AssistantSurface, tool_name
from papaia_studio_gateway.store import AppStore, LabelledRows, RowAccess

REQUESTS = tool_name(SLUG, "requests")
ROWS = [
    {"title": "toner", "amount": "12.50", "requester": "u-alice", "urgent": True},
    {"title": "paper", "amount": "4.00", "requester": "u-bob", "urgent": True},
    {"title": "pens", "amount": "2.00", "requester": "u-carol", "urgent": True},
]
FULL = [{"title": r["title"], "amount": r["amount"]} for r in ROWS]

#: The caller (u-alice) is in ``purchasing`` and ``hr``; members default to ``purchasing``.
TEAM_READS = [
    {"who": {"kind": "owner"}, "read": True, "insert": True, "update": True, "delete": True},
    {"who": {"kind": "group", "id": "purchasing", "label": "Purchasing"}, "read": True},
]


class _RowsStore(AppStore):
    """In-memory stand-in for the app storage: fixed rows, the row rule applied."""

    def __init__(self, rows: list[dict[str, Any]]) -> None:  # no pool: nothing is stored
        self.rows = rows
        self.queries = 0

    async def ensure_release(
        self, *, tenant: str, app_id: str, release_id: str, manifest: Manifest
    ) -> None:
        return None

    async def query(  # noqa: PLR0913 - the signature of AppStore.query
        self,
        *,
        tenant: str,
        app_id: str,
        table: StoreTable,
        where: Any,
        order_by: Any,
        limit: int,
        page_token: str | None,
        access: RowAccess,
    ) -> LabelledRows:
        self.queries += 1
        visible = [
            dict(r)
            for r in self.rows
            if access.owner_sub is None or r["requester"] == access.owner_sub
        ]
        label = Label.from_json({"class": "internal", "readers": []})
        return LabelledRows(visible[:limit], label)

    async def observe_class(self, **_: Any) -> None:
        return None


def _manifest(grants: list[dict[str, Any]]) -> dict[str, Any]:
    manifest = manifest_dict()
    manifest["spec"]["store"]["tables"][0]["grants"] = grants
    manifest["spec"]["assistant"] = {
        "queries": [
            {
                "name": "requests",
                "title": {"de": "Offene Anfragen", "en": "Open requests"},
                "examples": {"de": ["Welche Anfragen sind dringend?"]},
                "source": {"table": "requests"},
                "params": {"urgent": {"value": True}},
                "columns": ["title", "amount"],
                "max_rows": 10,
                "group_summary": {"columns": ["title"], "count": True},
            }
        ]
    }
    return manifest


async def _harness(keys: AssistKeys, grants: list[dict[str, Any]]) -> Harness:
    cp = FakeControlPlane()
    manifest = _manifest(grants)
    cp.add_release(release_doc(manifest=manifest, approved_scopes=all_scopes(manifest)))
    cp.assistant_apps = [
        {
            "app_id": APP_ID,
            "slug": SLUG,
            "name": "Purchase requests",
            "team": "purchasing",
            "release_id": RELEASE_ID,
            "queries": ["requests"],
        }
    ]
    cp.assistant_members = [_member("u-bob"), _member("u-carol")]
    h = build_harness(cp, store=_RowsStore(ROWS))
    h.gateway.assistant = AssistantSurface(
        AssistantAuth(
            issuer=ISSUER,
            audience=AUDIENCE,
            parties=frozenset({"assist-gate"}),
            token_keys=JwksSource(None, document=keys.idp_jwks()),
            context_issuer=CONTEXT_ISSUER,
            context_keys=JwksSource(None, document=keys.ctx_jwks()),
            claims=ClaimMapping(department="department", person_id="person_id"),
            jti_store=MemoryJtiStore(),
        ),
        AssistantSettings(rate_per_minute=60, group_rate_per_minute=30),
    )
    await h.gateway.state.poll_once()
    return h


@pytest.fixture(scope="module")
def keys() -> AssistKeys:
    return AssistKeys()


@pytest.fixture
async def team(keys: AssistKeys) -> AsyncIterator[Harness]:
    h = await _harness(keys, TEAM_READS)
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


def _members(h: Harness) -> list[dict[str, Any]]:
    cp = h.control_plane
    assert isinstance(cp, FakeControlPlane)
    members: list[dict[str, Any]] = cp.assistant_members
    return members


async def _ask(h: Harness, headers: dict[str, str]) -> httpx.Response:
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": REQUESTS, "arguments": {}},
    }
    return await h.client.post(MCP, json=body, headers=headers)


async def _content(h: Harness, headers: dict[str, str]) -> dict[str, Any]:
    response = await _ask(h, headers)
    assert response.status_code == 200, response.text
    data = response.json()
    assert "result" in data, data
    return dict(data["result"])


def _direct(keys: AssistKeys, **token: Any) -> dict[str, str]:
    bearer = keys.token(person_id="p-alice", **token)
    return {"Authorization": f"Bearer {bearer}", "X-Papaia-Assist-Context": keys.context(bearer)}


def _abstracted(content: dict[str, Any]) -> None:
    """The room got the summary only: the harmless column and the count."""
    assert content["abstracted"] is True, content
    assert content["columns"] == ["title"]
    assert "amount" not in str(content["rows"])
    for row in content["rows"]:
        assert set(row) == {"title"}


async def test_a_room_where_every_member_has_a_read_grant_gets_the_rows(
    team: Harness, keys: AssistKeys
) -> None:
    content = (await _content(team, _headers(keys, "u-bob", "u-carol")))["structuredContent"]
    assert content["abstracted"] is False
    assert content["rows"] == FULL


async def test_a_member_without_a_read_grant_never_sees_the_rows(
    team: Harness, keys: AssistKeys
) -> None:
    # Carol may open the app, passes reach, policy and clearance, but no grant
    # of the table names her group: store.query would refuse her.
    _members(team)[1]["groups"] = ["einkauf"]
    result = await _content(team, _headers(keys, "u-bob", "u-carol"))
    content = result["structuredContent"]
    _abstracted(content)
    assert content["count"] == len(ROWS)
    assert "carol" not in str(result)
    assert team.decisions()[-1].details["room_abstracted"] == 1


async def test_rows_own_for_a_member_means_the_room_gets_no_rows(keys: AssistKeys) -> None:
    grants = [
        *TEAM_READS[:1],
        {"who": {"kind": "group", "id": "hr", "label": "HR"}, "read": True},
        {
            "who": {"kind": "group", "id": "purchasing", "label": "Purchasing"},
            "read": True,
            "rows": "own",
        },
    ]
    h = await _harness(keys, grants)
    try:
        # Alice reads all rows (hr); Bob and Carol only their own (purchasing).
        content = (await _content(h, _headers(keys, "u-bob", "u-carol")))["structuredContent"]
        _abstracted(content)
        assert "12.50" not in str(content)
    finally:
        await h.client.aclose()


async def test_rows_own_for_the_caller_means_the_room_gets_no_rows(keys: AssistKeys) -> None:
    grants = [
        *TEAM_READS[:1],
        {
            "who": {"kind": "group", "id": "purchasing", "label": "Purchasing"},
            "read": True,
            "rows": "own",
        },
        {"who": {"kind": "group", "id": "einkauf", "label": "Einkauf"}, "read": True},
    ]
    h = await _harness(keys, grants)
    try:
        # Alice gets her own rows only; members with all rows must not see
        # them as if they were the same answer for everybody, and the caller's
        # own rows must not reach the others.
        for member in _members(h):
            member["groups"] = ["einkauf"]
        content = (await _content(h, _headers(keys, "u-bob", "u-carol")))["structuredContent"]
        _abstracted(content)
        assert "12.50" not in str(content)
        assert content["count"] == 1
    finally:
        await h.client.aclose()


async def test_a_single_caller_without_a_read_grant_is_refused(
    keys: AssistKeys, monkeypatch: pytest.MonkeyPatch
) -> None:
    grants = [
        *TEAM_READS[:1],
        {"who": {"kind": "group", "id": "einkauf", "label": "Einkauf"}, "read": True},
    ]
    h = await _harness(keys, grants)
    try:
        store = h.gateway.rpc._store  # noqa: SLF001 - the stand-in of this test
        assert isinstance(store, _RowsStore)
        raised: list[RpcError] = []
        original = h.gateway.rpc.assistant_query

        async def spy(*args: Any, **kwargs: Any) -> dict[str, Any]:
            try:
                return await original(*args, **kwargs)
            except RpcError as exc:
                raised.append(exc)
                raise

        monkeypatch.setattr(h.gateway.rpc, "assistant_query", spy)
        response = await _ask(h, _direct(keys))
        assert response.status_code == 200, response.text
        result = response.json()["result"]
        assert result["isError"] is True
        assert result["structuredContent"] == {"error": "forbidden"}
        assert store.queries == 0
        deny = [r for r in h.sink.access() if r.get("decision") == "deny"][-1]
        assert deny["method"] == "assistant.query"
        assert deny["reason_code"] == "store_no_grant"
        envelope = raised[-1].envelope()["error"]
        assert isinstance(envelope, dict)
        assert envelope["code"] == "forbidden_or_not_found"
        assert envelope["module_code"] == "STUDIO-STORE-001"
    finally:
        await h.client.aclose()
