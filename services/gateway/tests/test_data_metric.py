"""Dashboard figures from papaia Data with the viewing person's identity (S-16, STU-17, STU-18).

A block bound to a Data metric version is read through ``data.metric``: the
gateway exchanges the viewer's session token for ``papaia-data`` and asks
``POST /api/v1/metrics/{id}/versions/{version}/query``. Every viewer is one
query with their own subject; nothing of an answer is kept by the gateway.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import respx
from gateway_testkit import (
    FakeControlPlane,
    Harness,
    build_harness,
    default_identity,
    release_doc,
)
from issuer_double import IssuerDouble, claims_of

from papaia_studio_core.classes import DataClass
from papaia_studio_gateway.controlplane import DataMetricBinding, TokenExchangeConfig
from papaia_studio_gateway.data_client import DataMetricRequest, DataMetrics

DATA = "https://data.internal.example"
TOKEN_ENDPOINT = "https://idp.example.com/token"
QUERY = f"{DATA}/api/v1/metrics/auftragswert/versions/3/query"
#: A value only Anna's rights reach; it must never appear for Ben or in any log.
CANARY = "Nord-K-SQL-4711"
BINDING: dict[str, Any] = {
    "metric": {"id": "auftragswert", "version": 3},
    "dimensions": ["region"],
    "filters": [{"field": "jahr", "op": "eq", "value": 2026, "viewer_changeable": False}],
}
ROWS_BY_SUB: dict[str, list[list[Any]]] = {
    "u-anna": [["Nord", CANARY], ["Süd", "120.50"]],
    "u-ben": [["Süd", "120.50"]],
}


def answer(sub: str, **changes: Any) -> dict[str, Any]:
    """Data's answer for one person: only the rows of their rights."""
    document: dict[str, Any] = {
        "metric": {
            "id": "auftragswert",
            "version": 3,
            "title": "Auftragswert",
            "status": "geprueft",
        },
        "dataset": {"id": "auftraege", "version": 2},
        "data_class": "internal",
        "as_of": "2026-11-23T08:15:00.000Z",
        "columns": [
            {"name": "region", "role": "dimension"},
            {"name": "value", "role": "measure", "aggregate": "sum", "unit": "EUR"},
        ],
        "rows": ROWS_BY_SUB[sub],
        "evidence_url": "https://data.example.com/metrics/auftragswert/versions/3",
        "latest_version": 3,
        "notices": [],
    }
    document.update(changes)
    return document


#: Data's rules for a selection (``sources/sql.py``): exactly these keys and words.
DATA_FIELDS = {"region", "kanal", "jahr", "datum", "betrag"}
DATA_COMPARISONS = {"eq", "ne", "lt", "le", "gt", "ge"}


def data_accepts(body: dict[str, Any]) -> bool:
    """Whether Data takes this body; everything else is ``422 PK-INPUT-001`` there."""

    def fits(item: Any) -> bool:
        if not isinstance(item, dict) or set(item) != {"field", "op", "value"}:
            return False
        value = item["value"]
        if item["field"] not in DATA_FIELDS or item["op"] not in {*DATA_COMPARISONS, "in"}:
            return False
        if item["op"] == "in":
            return isinstance(value, list) and 1 <= len(value) <= 100
        return isinstance(value, str | int | float) and not isinstance(value, bool)

    return set(body) <= {"dimensions", "filters", "limit"} and all(map(fits, body["filters"]))


class DataDouble:
    """Data's query endpoint: answers by the subject of the token it receives."""

    def __init__(self, **changes: Any) -> None:
        self.changes = changes
        self.calls: list[tuple[dict[str, Any], dict[str, Any]]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        token = request.headers["authorization"].removeprefix("Bearer ")
        claims = claims_of(token)
        self.calls.append((claims, json.loads(request.content)))
        if not data_accepts(self.calls[-1][1]):
            return httpx.Response(422, json={"code": "PK-INPUT-001"})
        return httpx.Response(200, json=answer(claims["sub"], **self.changes))


def data_release(**changes: Any) -> dict[str, Any]:
    doc = release_doc(owners=["u-anna"], data_metrics=[BINDING])
    doc.update(changes)
    return doc


@pytest.fixture
def control_plane() -> FakeControlPlane:
    cp = FakeControlPlane()
    cp.add_release(data_release())
    return cp


def configure(h: Harness, *, export_class_max: DataClass = DataClass.INTERNAL) -> None:
    h.gateway.rpc._secrets = type(h.gateway.rpc._secrets)(  # noqa: SLF001
        {"PAPAIA_STUDIO_SECRET_DATA": "s"}
    )
    h.gateway.rpc.data = DataMetrics(
        data_url=DATA,
        exchange=TokenExchangeConfig.model_validate(
            {
                "kind": "rfc8693",
                "token_endpoint": TOKEN_ENDPOINT,
                "client_id": "papaia-studio-gateway",
                "client_secret_ref": "env:PAPAIA_STUDIO_SECRET_DATA",
                "audience": "papaia-data",
            }
        ),
        export_class_max=export_class_max,
    )


@pytest.fixture
async def harness(control_plane: FakeControlPlane) -> AsyncIterator[Harness]:
    h = build_harness(control_plane)
    configure(h)
    await h.gateway.state.poll_once()
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


async def as_person(h: Harness, sub: str) -> None:
    await h.login(default_identity(sub=sub, display_name=sub))


async def metric(h: Harness, params: dict[str, Any] | None = None) -> dict[str, Any]:
    response = await h.rpc("data.metric", BINDING if params is None else params)
    assert response.status_code in {200, 503}, response.text
    body: dict[str, Any] = response.json()
    return body


# -- ticket test ----------------------------------------------------------------------------


async def test_ben_opens_annas_dashboard_and_sees_his_own_numbers(harness: Harness) -> None:
    """Two viewers, two source calls, two subjects; Ben gets no row of Anna's region."""
    data = DataDouble()
    with respx.mock(assert_all_called=True) as router:
        issuer = IssuerDouble()
        router.post(TOKEN_ENDPOINT).mock(side_effect=issuer)
        router.post(QUERY).mock(side_effect=data)
        await as_person(harness, "u-anna")
        anna = await metric(harness)
        anna_token = harness.idp_token
        await as_person(harness, "u-ben")
        ben = await metric(harness)
        ben_token = harness.idp_token
    assert anna["ok"] is True, anna
    assert ben["ok"] is True, ben
    assert [claims["sub"] for claims, _ in data.calls] == ["u-anna", "u-ben"]
    assert [f["subject_token"] for f in issuer.forms] == [[anna_token], [ben_token]]
    assert ["Nord", CANARY] in anna["result"]["rows"]
    assert ben["result"]["rows"] == [["Süd", "120.50"]]
    assert CANARY not in json.dumps(ben)
    # Exactly the bound selection reaches Data, nothing the app added.
    for _, body in data.calls:
        assert body == {
            "dimensions": ["region"],
            "filters": [{"field": "jahr", "op": "eq", "value": 2026}],
            "limit": 2000,
        }


async def test_data_receives_the_viewers_token_for_its_own_audience(harness: Harness) -> None:
    """STU-17-A2: Ben's subject, exactly Data's audience, at most 300 seconds."""
    data = DataDouble()
    with respx.mock(assert_all_called=True) as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        router.post(QUERY).mock(side_effect=data)
        await as_person(harness, "u-ben")
        assert (await metric(harness))["ok"] is True
    ((claims, _),) = data.calls
    assert claims["sub"] == "u-ben"
    assert claims["aud"] == "papaia-data"
    assert claims["exp"] - claims["iat"] <= 300


async def test_the_answer_carries_state_class_and_review_status(harness: Harness) -> None:
    """STU-18-A1: time, data class and review status as Data sent them."""
    data = DataDouble(metric={**answer("u-ben")["metric"], "status": "ungeprueft"})
    data.changes["notices"] = ["ungeprueft"]
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        router.post(QUERY).mock(side_effect=data)
        await as_person(harness, "u-ben")
        body = await metric(harness)
    result = body["result"]
    assert result["as_of"] == "2026-11-23T08:15:00.000Z"
    assert result["data_class"] == "internal"
    assert result["metric"]["status"] == "ungeprueft"
    assert result["notices"] == ["ungeprueft"]
    assert result["evidence_url"] == "https://data.example.com/metrics/auftragswert/versions/3"
    assert result["export"] is True
    assert set(result) == {
        "metric",
        "dataset",
        "data_class",
        "as_of",
        "columns",
        "rows",
        "evidence_url",
        "latest_version",
        "notices",
        "export",
    }


async def test_each_refresh_asks_data_again(harness: Harness) -> None:
    """STU-18-A2: no cache in the gateway; a new state in Data is a new answer."""
    data = DataDouble()
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        router.post(QUERY).mock(side_effect=data)
        await as_person(harness, "u-ben")
        first = await metric(harness)
        data.changes["as_of"] = "2026-11-23T09:00:00.000Z"
        data.changes["rows"] = [["Süd", "130.00"]]
        second = await metric(harness)
    assert len(data.calls) == 2
    assert first["result"]["as_of"] != second["result"]["as_of"]
    assert second["result"]["rows"] == [["Süd", "130.00"]]


# -- version binding ------------------------------------------------------------------------


async def test_a_new_version_is_offered_to_the_owner_only(harness: Harness) -> None:
    """STU-18-A3: values stay on the bound version; only an owner learns of version 4."""
    data = DataDouble(latest_version=4, notices=["neue_version"])
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        router.post(QUERY).mock(side_effect=data)
        await as_person(harness, "u-anna")
        owner = (await metric(harness))["result"]
        await as_person(harness, "u-ben")
        viewer = (await metric(harness))["result"]
    assert owner["metric"]["version"] == viewer["metric"]["version"] == 3
    assert (owner["latest_version"], owner["notices"]) == (4, ["neue_version"])
    assert (viewer["latest_version"], viewer["notices"]) == (3, [])
    # Both queries went to the bound version 3 (the double answers only there).
    assert len(data.calls) == 2


async def test_a_withdrawn_version_shows_a_notice_instead_of_values(harness: Harness) -> None:
    """STU-18-A4: 409 ``DATA-VERSION-WITHDRAWN`` becomes ``STUDIO-DATA-002``."""
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        router.post(QUERY).mock(
            return_value=httpx.Response(409, json={"code": "DATA-VERSION-WITHDRAWN"})
        )
        await as_person(harness, "u-ben")
        body = await metric(harness)
    assert body["ok"] is False
    error = body["error"]
    assert (error["code"], error["message_key"], error["module_code"]) == (
        "conflict",
        "gateway.data_withdrawn",
        "STUDIO-DATA-002",
    )


# -- selections in Data's words -------------------------------------------------------------


def _bind(control_plane: FakeControlPlane, *filters: dict[str, Any]) -> dict[str, Any]:
    binding = {**BINDING, "filters": [{**f, "viewer_changeable": True} for f in filters]}
    ((key, doc),) = control_plane.releases.items()
    control_plane.releases[key] = {**doc, "data_metrics": [binding]}
    return binding


@pytest.mark.parametrize(
    ("bound", "sent"),
    [
        ({"op": "eq", "value": "Nord"}, [("eq", "Nord")]),
        ({"op": "in", "value": ["Nord", "Süd"]}, [("in", ["Nord", "Süd"])]),
        ({"op": "gte", "value": 5}, [("ge", 5)]),
        ({"op": "lte", "value": 9.5}, [("le", 9.5)]),
        (
            {"op": "between", "value": ["2026-01-01", "2026-12-31"]},
            [("ge", "2026-01-01"), ("le", "2026-12-31")],
        ),
    ],
)
async def test_filters_reach_data_in_its_own_words(
    harness: Harness,
    control_plane: FakeControlPlane,
    bound: dict[str, Any],
    sent: list[tuple[str, Any]],
) -> None:
    binding = _bind(control_plane, {"field": "region", **bound})
    data = DataDouble()
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        route = router.post(QUERY).mock(side_effect=data)
        await as_person(harness, "u-ben")
        body = await metric(harness, binding)
    assert body["ok"] is True, body
    ((_, query),) = data.calls
    assert query["filters"] == [{"field": "region", "op": op, "value": v} for op, v in sent]
    # The binding a release carries is compared in Studio's own words, as before.
    request = DataMetricRequest.model_validate(binding)
    assert request.key() == DataMetricBinding.model_validate(binding).key()
    assert '"viewer_changeable":true' in request.key() and f'"op":"{bound["op"]}"' in request.key()
    headers = route.calls.last.request.headers
    assert headers["x-papaia-correlation-id"]


async def test_a_viewer_changeable_filter_still_takes_only_the_bound_value(
    harness: Harness, control_plane: FakeControlPlane
) -> None:
    """No filter value chosen at run time reaches Data (security review 2026-12-30, L5)."""
    binding = _bind(control_plane, {"field": "region", "op": "eq", "value": "Nord"})
    changed = {**binding, "filters": [{**binding["filters"][0], "value": "Süd"}]}
    with respx.mock(assert_all_called=False) as router:
        data = router.post(url__startswith=DATA)
        await as_person(harness, "u-ben")
        body = await metric(harness, changed)
    assert body["error"]["message_key"] == "gateway.data_metric_unbound"
    assert not data.called


@pytest.mark.parametrize("value", [["2026-01-01"], ["a", "b", "c"], "2026-01-01", None])
async def test_a_range_needs_two_values_before_anything_is_asked(
    harness: Harness, control_plane: FakeControlPlane, value: Any
) -> None:
    binding = _bind(control_plane, {"field": "datum", "op": "between", "value": value})
    with respx.mock(assert_all_called=False) as router:
        calls = router.route()
        await as_person(harness, "u-ben")
        body = await metric(harness, binding)
    assert body["error"]["code"] == "invalid_params"
    assert not calls.called


async def test_a_selection_data_does_not_take_is_its_own_state(
    harness: Harness, control_plane: FakeControlPlane
) -> None:
    """``STUDIO-DATA-005``: no values, and no retry, since asking again changes nothing."""
    binding = _bind(control_plane, {"field": "unbekannt", "op": "eq", "value": 1})
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        router.post(QUERY).mock(side_effect=DataDouble())
        await as_person(harness, "u-ben")
        body = await metric(harness, binding)
    error = body["error"]
    assert (error["code"], error["message_key"], error["module_code"]) == (
        "invalid_params",
        "gateway.data_selection",
        "STUDIO-DATA-005",
    )
    assert "retry_after" not in error


# -- refusals and failures ------------------------------------------------------------------


@pytest.mark.parametrize("status", [403, 404])
async def test_data_refusing_the_viewer_gives_no_values(harness: Harness, status: int) -> None:
    """S-16 Nr. 6: Data decides; the block shows ``STUDIO-DATA-003``."""
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        router.post(QUERY).mock(return_value=httpx.Response(status, json={"code": "PK-ACCESS-001"}))
        await as_person(harness, "u-cem")
        body = await metric(harness)
    assert body["ok"] is False
    error = body["error"]
    assert (error["code"], error["message_key"], error["module_code"]) == (
        "downstream_denied",
        "gateway.data_refused",
        "STUDIO-DATA-003",
    )
    (record,) = [d for d in harness.decisions() if d.method == "data.metric"]
    assert record.decision == "allow"
    assert "downstream_denied" in record.reason_codes


@pytest.mark.parametrize(
    "failure",
    [
        httpx.Response(502),
        httpx.Response(401, json={"code": "PK-AUTH-001"}),
        httpx.Response(200, json={"rows": "not a list"}),
        httpx.Response(200, content=b"<html>"),
        httpx.ConnectError("refused"),
    ],
    ids=["bad-gateway", "token-refused", "malformed", "not-json", "unreachable"],
)
async def test_data_not_reachable_gives_a_retry_and_no_values(
    harness: Harness, failure: httpx.Response | Exception
) -> None:
    """STU-18-A5: ``STUDIO-DATA-001`` with retry, never values."""
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        route = router.post(QUERY)
        if isinstance(failure, Exception):
            route.mock(side_effect=failure)
        else:
            route.mock(return_value=failure)
        await as_person(harness, "u-ben")
        body = await metric(harness)
    assert body["ok"] is False, body
    error = body["error"]
    assert (error["code"], error["message_key"], error["module_code"]) == (
        "unavailable",
        "gateway.data_unavailable",
        "STUDIO-DATA-001",
    )
    assert error["retry_after"] > 0
    assert "result" not in body


async def test_answers_that_do_not_match_the_binding_are_not_shown(harness: Harness) -> None:
    """An answer for another version or with an unknown class is a failure, not values."""
    for changes in (
        {"metric": {"id": "auftragswert", "version": 4, "title": "x", "status": "geprueft"}},
        {"data_class": "geheim"},
        {"rows": [["Süd"]]},
        {"as_of": "gestern"},
    ):
        with respx.mock() as router:
            router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
            router.post(QUERY).mock(side_effect=DataDouble(**changes))
            await as_person(harness, "u-ben")
            body = await metric(harness)
        assert body["ok"] is False, changes
        assert body["error"]["module_code"] == "STUDIO-DATA-001", changes


async def test_token_exchange_failure_is_data_unavailable(harness: Harness) -> None:
    with respx.mock(assert_all_called=False) as router:
        router.post(TOKEN_ENDPOINT).mock(return_value=httpx.Response(500))
        data = router.post(QUERY)
        await as_person(harness, "u-ben")
        body = await metric(harness)
    assert body["ok"] is False
    assert body["error"]["module_code"] == "STUDIO-DATA-001"
    assert not data.called


async def test_without_data_configured_nothing_is_asked(harness: Harness) -> None:
    harness.gateway.rpc.data = None
    await as_person(harness, "u-ben")
    body = await metric(harness)
    assert body["ok"] is False
    assert body["error"]["module_code"] == "STUDIO-DATA-001"


# -- boundary -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "params",
    [
        {**BINDING, "metric": {"id": "auftragswert", "version": 4}},
        {**BINDING, "metric": {"id": "andere-kennzahl", "version": 3}},
        {**BINDING, "dimensions": ["kunde"]},
        {**BINDING, "filters": []},
        # Filter values are part of the reviewed binding: an app cannot carry what its
        # frame read to Data in a filter value (security review 2026-12-30, L5).
        {**BINDING, "filters": [{**BINDING["filters"][0], "value": "secret from the frame"}]},
    ],
    ids=["other-version", "other-metric", "other-dimension", "filter-dropped", "filter-value"],
)
async def test_only_bindings_of_the_release_are_read(
    harness: Harness, params: dict[str, Any]
) -> None:
    """The app reads what its reviewed release binds, never another metric or selection."""
    with respx.mock(assert_all_called=False) as router:
        data = router.post(url__startswith=DATA)
        await as_person(harness, "u-ben")
        body = await metric(harness, params)
    assert body["ok"] is False
    assert body["error"]["code"] == "undeclared"
    assert body["error"]["message_key"] == "gateway.data_metric_unbound"
    assert not data.called


@pytest.mark.parametrize(
    "params",
    [
        {**BINDING, "rows": []},
        {**BINDING, "metric": {"id": "auftragswert", "version": "3"}},
        {**BINDING, "metric": {"id": "", "version": 3}},
        {**BINDING, "metric": {"id": "auftragswert", "version": 0}},
        {**BINDING, "dimensions": ["x" * 201]},
        {**BINDING, "filters": [{"field": "jahr", "op": "like", "viewer_changeable": False}]},
        {"metric": {"id": "auftragswert", "version": 3}, "dimensions": "region"},
    ],
    ids=["unknown-field", "text-version", "empty-id", "version-zero", "long", "op", "type"],
)
async def test_malformed_requests_are_refused_before_data(
    harness: Harness, params: dict[str, Any]
) -> None:
    with respx.mock(assert_all_called=False) as router:
        data = router.post(url__startswith=DATA)
        await as_person(harness, "u-ben")
        body = await metric(harness, params)
    assert body["ok"] is False
    assert body["error"]["code"] == "invalid_params"
    assert not data.called


async def test_an_app_without_data_bindings_reads_nothing(
    harness: Harness, control_plane: FakeControlPlane
) -> None:
    control_plane.add_release(data_release(data_metrics=[]))
    with respx.mock(assert_all_called=False) as router:
        data = router.post(url__startswith=DATA)
        await as_person(harness, "u-ben")
        body = await metric(harness)
    assert body["error"]["code"] == "undeclared"
    assert not data.called


# -- nothing is kept, the frame knows the class ---------------------------------------------


async def test_values_reach_no_log_and_the_frame_takes_the_class(harness: Harness) -> None:
    """STU-17-A4 for the gateway: no value in logs or decisions; the label rises."""
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        router.post(QUERY).mock(side_effect=DataDouble(data_class="confidential"))
        await as_person(harness, "u-anna")
        body = await metric(harness)
    assert CANARY in json.dumps(body)
    logged = json.dumps(harness.sink.records, default=str) + json.dumps(
        [d.to_json() for d in harness.decisions()], default=str
    )
    assert CANARY not in logged
    assert (await harness.label("u-anna")).data_class is DataClass.CONFIDENTIAL
    (record,) = [d for d in harness.decisions() if d.method == "data.metric"]
    assert record.details["rows"] == 2


# -- export follows Data's limit ------------------------------------------------------------


async def test_export_of_data_above_datas_limit_is_refused(harness: Harness) -> None:
    """STU-17-A5: the same class limit as Data's export, ``STUDIO-DATA-004``."""
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        router.post(QUERY).mock(side_effect=DataDouble(data_class="confidential"))
        await as_person(harness, "u-ben")
        shown = (await metric(harness))["result"]
    assert shown["export"] is False
    response = await harness.rpc(
        "export.create", {"format": "csv", "rows": [{"region": "Süd", "value": "120.50"}]}
    )
    body = response.json()
    assert body["ok"] is False, body
    error = body["error"]
    assert (error["code"], error["message_key"], error["module_code"]) == (
        "forbidden_or_not_found",
        "gateway.data_export_refused",
        "STUDIO-DATA-004",
    )


async def test_export_within_datas_limit_is_allowed(harness: Harness) -> None:
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        router.post(QUERY).mock(side_effect=DataDouble())
        await as_person(harness, "u-ben")
        assert (await metric(harness))["result"]["export"] is True
    response = await harness.rpc(
        "export.create", {"format": "csv", "rows": [{"region": "Süd", "value": "120.50"}]}
    )
    assert response.json()["ok"] is True, response.text


async def test_release_document_without_bindings_stays_valid(
    control_plane: FakeControlPlane,
) -> None:
    """Older control planes send no ``data_metrics``: the release binds nothing."""
    doc = release_doc()
    assert "data_metrics" not in doc
    control_plane.add_release(doc)
    h = build_harness(control_plane)
    configure(h)
    await h.gateway.state.poll_once()
    try:
        await as_person(h, "u-ben")
        body = (await h.rpc("data.metric", BINDING)).json()
        assert body["error"]["code"] == "undeclared"
    finally:
        await h.client.aclose()
        for closer in h.gateway.closers:
            await closer()


# -- settings -------------------------------------------------------------------------------


def test_settings_turn_the_query_on_with_datas_address_and_exchange() -> None:
    from test_components import _env  # noqa: PLC0415

    from papaia_studio_gateway.bootstrap import data_metrics  # noqa: PLC0415
    from papaia_studio_gateway.config import ConfigError, load_settings  # noqa: PLC0415

    assert data_metrics(load_settings(_env())) is None
    full = {
        "PAPAIA_STUDIO_DATA_URL": "https://data.internal.example",
        "PAPAIA_STUDIO_DATA_TOKEN_ENDPOINT": "https://idp.example.com/token",
        "PAPAIA_STUDIO_DATA_CLIENT_ID": "papaia-studio-gateway",
        "PAPAIA_STUDIO_DATA_CLIENT_SECRET_REF": "env:PAPAIA_STUDIO_SECRET_DATA",
    }
    built = data_metrics(load_settings(_env(**full)))
    assert built is not None
    assert built.exchange.audience == "papaia-data"
    assert built.export_class_max is DataClass.INTERNAL
    confidential = data_metrics(
        load_settings(_env(**full | {"PAPAIA_STUDIO_DATA_EXPORT_CLASS_MAX": "confidential"}))
    )
    assert confidential is not None
    assert confidential.exportable(DataClass.CONFIDENTIAL)
    assert not confidential.exportable(DataClass.SPECIAL)
    with pytest.raises(ConfigError):
        load_settings(_env(**full | {"PAPAIA_STUDIO_DATA_EXPORT_CLASS_MAX": "geheim"}))
