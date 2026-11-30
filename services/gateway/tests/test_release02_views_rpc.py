"""``data.view`` through the RPC with release 0.2 sources: the person's identity
reaches the source, refusals are ``downstream_denied`` and file views carry
their freshness (S5, M2, M7, C3)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from gateway_testkit import FakeControlPlane, Harness, build_harness, default_identity
from issuer_double import GATEWAY_CLIENT, IssuerDouble, claims_of

from papaia_studio_core.classes import DataClass
from papaia_studio_gateway.controlplane import DataSourceConfig, ViewConfig
from papaia_studio_gateway.docclass import apply_document_classes, parse_payload
from papaia_studio_gateway.secrets import SecretResolver
from papaia_studio_gateway.views import ViewExecutor, ViewPerson, ViewResult

HR_API = "https://hr.example.com/api"
TOKEN_ENDPOINT = "https://idp.example.com/token"


def _hr_source(harness: Harness, **values: Any) -> dict[str, Any]:
    sources: list[dict[str, Any]] = harness.control_plane.bundle["data_sources"]
    (source,) = [s for s in sources if s["id"] == "hr-api"]
    source.update(values)
    harness.control_plane.version += 1
    return source


async def _view(harness: Harness, name: str = "open-orders") -> dict[str, Any]:
    harness.gateway.state._bundles.clear()  # noqa: SLF001 - test hook
    await harness.gateway.state.poll_once()
    body: dict[str, Any] = (await harness.rpc("data.view", {"view": name, "params": {}})).json()
    return body


def _exchange() -> dict[str, Any]:
    return {
        "kind": "rfc8693",
        "token_endpoint": TOKEN_ENDPOINT,
        "client_id": GATEWAY_CLIENT,
        "client_secret_ref": "env:PAPAIA_STUDIO_SECRET_GW",
        "audience": "mcp-hr",
    }


def _with_secret(harness: Harness) -> None:
    harness.gateway.rpc._secrets = type(harness.gateway.rpc._secrets)(  # noqa: SLF001
        {"PAPAIA_STUDIO_SECRET_GW": "s"}
    )
    harness.gateway.rpc._views._secrets = harness.gateway.rpc._secrets  # noqa: SLF001


@respx.mock
async def test_user_token_view_sends_the_persons_exchanged_token(harness: Harness) -> None:
    _hr_source(harness, identity="user_token", token_exchange=_exchange())
    _with_secret(harness)
    respx.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
    orders = respx.get(f"{HR_API}/orders").mock(return_value=httpx.Response(200, json=[{"id": 1}]))
    await harness.login()
    body = await _view(harness)
    assert body["ok"] is True, body
    bearer = orders.calls.last.request.headers["authorization"].removeprefix("Bearer ")
    assert bearer != harness.idp_token
    assert claims_of(bearer)["aud"] == "mcp-hr" and claims_of(bearer)["sub"] == "u-alice"


@respx.mock
async def test_source_refusal_is_downstream_denied(harness: Harness) -> None:
    _hr_source(harness, identity="user_token", token_exchange=_exchange())
    _with_secret(harness)
    respx.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
    respx.get(f"{HR_API}/orders").mock(return_value=httpx.Response(403))
    await harness.login()
    body = await _view(harness)
    assert body["ok"] is False and body["error"]["code"] == "downstream_denied"
    (record,) = [r for r in harness.decisions() if r.method == "data.view"]
    assert record.decision == "allow"


async def test_user_token_source_without_exchange_is_unavailable(harness: Harness) -> None:
    _hr_source(harness, identity="user_token")
    await harness.login()
    body = await _view(harness)
    assert body["ok"] is False and body["error"]["code"] == "unavailable"


async def test_outbound_policy_covers_view_sources(control_plane: FakeControlPlane) -> None:
    harness = build_harness(control_plane, outbound_hosts=("*.corp.example",))
    try:
        await harness.gateway.state.poll_once()
        await harness.login()
        body = await _view(harness)
        assert body["ok"] is False
        assert harness.sink.events("outbound_host_refused")
    finally:
        await harness.client.aclose()
        for closer in harness.gateway.closers:
            await closer()


async def test_rejected_view_sql_raises_an_event(harness: Harness) -> None:
    harness.control_plane.bundle["views"].append(
        {
            "name": "evil",
            "data_class": "internal",
            "source": "sales-db",
            "query": "SELECT 1; DROP TABLE orders",
        }
    )
    release = harness.control_plane.releases[next(iter(harness.control_plane.releases))]
    release["manifest"]["spec"]["permissions"].append({"kind": "view", "view": "evil"})
    from gateway_testkit import all_scopes  # noqa: PLC0415

    release["approved_scopes"] = all_scopes(release["manifest"])
    await harness.login()
    body = await _view(harness, "evil")
    assert body["ok"] is False
    assert "view_query_rejected" in body["error"]["reason_codes"]
    (event,) = harness.sink.events("view_query_rejected")
    assert event["construct"] == ";"


# --------------------------------------------------- user context (stubbed)


class _Recording(ViewExecutor):
    """Executes nothing; records the person the RPC layer built."""

    def __init__(self) -> None:
        super().__init__(SecretResolver({}), httpx.AsyncClient())
        self.people: list[ViewPerson] = []

    async def execute(
        self,
        view: ViewConfig,
        source: DataSourceConfig,
        params: dict[str, Any],
        *,
        k_min: int | None,
        person: ViewPerson | None = None,
    ) -> ViewResult:
        self.people.append(person or ViewPerson())
        return ViewResult(["owner"], [{"owner": "anna"}], False)


@pytest.mark.parametrize(
    ("config", "expected_user", "expected_groups"),
    [
        (None, "u-alice", ("hr", "purchasing")),
        ({"user_claim": "preferred_username"}, "alice", ("hr", "purchasing")),
        ({"user_claim": "email", "groups": False}, "alice@acme.example", None),
        ({"user_claim": "sub"}, "u-alice", ("hr", "purchasing")),
    ],
)
async def test_user_context_carries_the_configured_claim(
    control_plane: FakeControlPlane,
    config: dict[str, Any] | None,
    expected_user: str,
    expected_groups: tuple[str, ...] | None,
) -> None:
    recorder = _Recording()
    harness = build_harness(control_plane, views=recorder)
    source = _hr_source(harness, kind="postgres", identity="user_context")
    source["dsn_ref"] = "env:PAPAIA_STUDIO_SECRET_HR"
    if config is not None:
        source["user_context"] = config
    try:
        await harness.gateway.state.poll_once()
        await harness.login(default_identity(username="alice", email="alice@acme.example"))
        body = await _view(harness)
        assert body["ok"] is True, body
        (person,) = recorder.people
        assert person.user_context is not None
        assert person.user_context.user == expected_user
        assert person.user_context.groups == expected_groups
    finally:
        await harness.client.aclose()
        for closer in harness.gateway.closers:
            await closer()


async def test_user_context_without_the_claim_is_unavailable(
    control_plane: FakeControlPlane,
) -> None:
    recorder = _Recording()
    harness = build_harness(control_plane, views=recorder)
    source = _hr_source(harness, kind="postgres", identity="user_context", dsn_ref="env:X_Y")
    source["user_context"] = {"user_claim": "preferred_username"}
    try:
        await harness.gateway.state.poll_once()
        await harness.login()  # no preferred_username in the default identity
        body = await _view(harness)
        assert body["ok"] is False and body["error"]["code"] == "unavailable"
        assert not recorder.people
    finally:
        await harness.client.aclose()
        for closer in harness.gateway.closers:
            await closer()


# ------------------------------------------------------------ file freshness


async def test_file_view_reports_as_of(control_plane: FakeControlPlane, tmp_path: Path) -> None:
    (tmp_path / "deadlines.csv").write_text("client,due\nA,2026-12-01\n", encoding="utf-8")
    executor = ViewExecutor(SecretResolver({}), httpx.AsyncClient(), file_sources_dir=tmp_path)
    harness = build_harness(control_plane, views=executor)
    control_plane.bundle["data_sources"].append(
        {"id": "drop", "kind": "file", "path": "deadlines.csv"}
    )
    (view,) = [v for v in control_plane.bundle["views"] if v["name"] == "open-orders"]
    view.update(
        {
            "source": "drop",
            "query": "",
            "file_view": {"columns": ["client", "due"]},
            "params": {},
            "stale_after_hours": 24,
        }
    )
    release = control_plane.releases[next(iter(control_plane.releases))]
    for permission in release["manifest"]["spec"]["permissions"]:
        if permission.get("view") == "open-orders":
            permission.pop("params", None)
    from gateway_testkit import all_scopes  # noqa: PLC0415

    release["approved_scopes"] = all_scopes(release["manifest"])
    try:
        await harness.gateway.state.poll_once()
        await harness.login()
        body = await _view(harness)
        assert body["ok"] is True, body
        assert body["result"]["rows"] == [{"client": "A", "due": "2026-12-01"}]
        assert body["result"]["meta"]["stale_after_hours"] == 24
        assert body["result"]["meta"]["as_of"].endswith("+00:00")
    finally:
        await harness.client.aclose()
        for closer in harness.gateway.closers:
            await closer()
        await executor.close()


# ------------------------------------------------------ document filter units


def _rules(items: Any = "results", **extra: Any) -> Any:
    from papaia_studio_core.catalog import DocumentClassification  # noqa: PLC0415

    return DocumentClassification.model_validate(
        {
            "tools": ["search", "get"],
            "items": items,
            "attribute": "tag_names",
            "rules": [{"match": "hr", "class": "employee"}],
            **extra,
        }
    )


def test_text_payloads_are_parsed_and_single_items_classified() -> None:
    text = {"content": [{"type": "text", "text": '{"id": 1, "tag_names": ["hr"]}'}]}
    assert parse_payload(text) == {"id": 1, "tag_names": ["hr"]}
    assert parse_payload({"content": [{"type": "text", "text": "not json"}]}) is None
    assert parse_payload({"content": []}) is None
    rules = _rules({"search": "results", "get": ""})
    hidden = apply_document_classes(
        rules, text, tool_class=DataClass.INTERNAL, clearance=DataClass.INTERNAL, tool="get"
    )
    assert hidden.payload is None and hidden.withheld == 1
    assert hidden.label_class is DataClass.EMPLOYEE
    shown = apply_document_classes(
        rules, text, tool_class=DataClass.INTERNAL, clearance=DataClass.EMPLOYEE, tool="get"
    )
    assert shown.payload == {"id": 1, "tag_names": ["hr"]} and shown.withheld == 0


def test_unparseable_payload_takes_the_highest_rule() -> None:
    outcome = apply_document_classes(
        _rules(),
        {"content": [{"type": "text", "text": "prose"}]},
        tool_class=DataClass.INTERNAL,
        clearance=DataClass.INTERNAL,
        tool="search",
    )
    assert outcome.unreadable and outcome.payload is None
    assert outcome.label_class is DataClass.EMPLOYEE
